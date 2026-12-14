# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Network guard for the mdl proc: see, & optionally refuse, every attempt to reach the net.

Why it exists: when you are picking a mdl apart you treat it as hostile. A
model's wts are only nums and cant open a connection themselves; what
can is the software around them (a lib phoning home, or code smuggled into
a mdl repo). So the guard watches the one place that matters, the process
the mdl runs in, & stamps anything it sees w/ the tok being written at
that moment. Line that up w/ the strip meters, or w/ a Wireshark capture,
& you can see whether anything inside the mdl coincides w/ it.

Two lyrs:

  1. An audit hook. Python tells the hook abt every socket operation made
     thru Python (connect, DNS lookup, bind, sendto) b4 it happens. The
     hook reports it &, when NET LOCK is on, refuses it by raising an error.
  2. A poll of the process's open sockets (needs the psutil package). This
     catches connections made by compiled code that never goes thru Python.
     Those can be seen but not refused from in here.

For a hard guarantee use the operating system: a firewall rule for python.exe,
or Docker w/ --network none (see the README). This guard is the instrument;
that is the wall.
"""
from __future__ import annotations

import ipaddress
import sys
import threading
import time



def is_local(host) -> bool:
    """True for this machine itself (localhost, 127.x.x.x, ::1). Talking to yourself isnt 'the network'"""
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    host = str(host).strip("[]").split("%")[0].lower()
    if host in ("", "localhost", "localhost.localdomain"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  #a host name: somewhere else

class NetGuard:
    """report(what, target, blocked) is called for every attempt seen once the guard is armed"""

    def __init__(self, report):
        self.report = report
        self.locked = True      # True = refuse (NET LOCK lit)
        self.armed = False      # False while the mdl is being DLed & loaded: allowed, not reported
        self._seen = set()      # sockets already reported, so each is reported once
        self._inside = threading.local()

    def install(self):
        """start watching. An audit hook cant be removed again; 'armed' & 'locked' are its switches"""
        sys.addaudithook(self._audit)
        try:
            import psutil
        except ImportError:
            return False
        threading.Thread(target=self._poll, args=(psutil,), daemon=True, name="nmc-netwatch").start()
        return True

    def arm(self):
        """the mdl is loaded: from now on everything is reported (and refused if locked)"""
        self.armed = True

    # ---- lyr 1: Python-level sockets ----
    def _audit(self, event: str, args):
        if not self.armed or not event.startswith("socket."):
            return
        what = event[7:]
        try:
            if what in ("connect", "sendto", "bind"):
                addr = args[1]
                if not isinstance(addr, tuple):         # a local (unix) socket, not the net
                    return
                host, target = addr[0], f"{addr[0]}:{addr[1]}"
                if what == "bind" and addr[1] == 0:
                    return                              # a socket picking any free port, not listening for anyone
            elif what == "getaddrinfo":
                host, target = args[0], f"{args[0]}" + (f":{args[1]}" if args[1] else "")
                what = "DNS lookup"
            elif what in ("gethostbyname", "gethostbyaddr"):
                host, target, what = args[0], str(args[0]), "DNS lookup"
            else:
                return
        except (IndexError, TypeError):
            return
        if is_local(host) or getattr(self._inside, "on", False):
            return
        self._inside.on = True                          # reporting must not report itself
        try:
            self._seen.add(target)
            self.report(what, target, self.locked)
        finally:
            self._inside.on = False
        if self.locked:
            raise PermissionError(f"NET LOCK is on: the console refused {what} to {target}")

    # ---- lyr 2: sockets opened by compiled code ----
    def _poll(self, psutil):
        me = psutil.Process()
        list_sockets = getattr(me, "net_connections", None) or me.connections
        was_armed = False
        while True:
            time.sleep(0.2)
            try:
                remote = {f"{c.raddr.ip}:{c.raddr.port}" for c in list_sockets(kind="inet")
                          if c.raddr and not is_local(c.raddr.ip)}
            except Exception:
                continue
            if not self.armed:
                continue
            if not was_armed:
                #connections left open by the DL are old news; only report what opens from here on
                self._seen |= remote
                was_armed = True
                continue
            for target in remote - self._seen:
                self._seen.add(target)
                self.report("open socket", target, False)
