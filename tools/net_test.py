# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""Test of the net guard and the net log. Needs no mdl; runs in a few seconds.

    python tools/net_test.py

It tries to reach 192.0.2.1, an address reserved for examples that leads nowhere, & checks the
guard refuses it (NET LOCK on) or reports it (NET LOCK off). If Wireshark is installed it also
records a few secs of packets, limited to that one address, to check the capture link works.
Everything it writes goes to a throwaway fldr.
"""
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nmc.netlog import NetLog, find_dumpcap  # noqa: E402
from nmc.netwatch import NetGuard, is_local  # noqa: E402

fails = []
NOWHERE = ("192.0.2.1", 9)


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)
    if not ok:
        fails.append(name)

def attempt(addr=NOWHERE, udp=False):
    """try to reach an address. Returns 'refused' if the guard stopped it, else 'let out'"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM)
    s.settimeout(0.3)
    try:
        s.sendto(b"nmc test", addr) if udp else s.connect(addr)
    except PermissionError:
        return "refused"
    except OSError:
        pass
    finally:
        s.close()
    return "let out"


def main():
    seen = []
    guard = NetGuard(lambda what, target, blocked: seen.append((what, target, blocked)))
    can_poll = guard.install()

    check("this machine itself does not count as the network",
          all(is_local(h) for h in ("localhost", "127.0.0.1", "::1", "127.8.8.8", None))
          and not any(is_local(h) for h in ("192.0.2.1", "example.com", "10.0.0.5", "0.0.0.0")))

    check("before the model has loaded, nothing is refused or reported", attempt() == "let out" and not seen)

    guard.arm()
    check("NET LOCK on: a connection is refused", attempt() == "refused" and seen[-1] == ("connect", "192.0.2.1:9", True),
          str(seen[-1:]))
    check("NET LOCK on: a UDP send is refused", attempt(udp=True) == "refused" and seen[-1][0] == "sendto", str(seen[-1:]))
    n = len(seen)
    try:
        socket.getaddrinfo("example.invalid", 80)
        looked = "let out"
    except PermissionError:
        looked = "refused"
    except OSError:
        looked = "let out"
    check("NET LOCK on: a name lookup is refused", looked == "refused" and seen[-1][0] == "DNS lookup", str(seen[n:]))

    n = len(seen)
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    check("talking to this machine itself is left alone",
          attempt(server.getsockname()) == "let out" and len(seen) == n)
    server.close()

    guard.locked = False
    check("NET LOCK off: the attempt is let out but still reported",
          attempt() == "let out" and seen[-1] == ("connect", "192.0.2.1:9", False), str(seen[-1:]))
    guard.locked = True

    # ---- the log files
    tmp = Path(tempfile.mkdtemp(prefix="nmc-net-"))
    log = NetLog(lambda: tmp)
    log.start_run(3, "hello", "PIRATE +6.0", ["PIRATE", "LAYER 16"])
    log.token(time.time(), 1, "Ahoy", 0.91, [0.4, 0.2])
    log.event(time.time(), 3, 1, "Ahoy", "connect", "192.0.2.1:9", "blocked", [("PIRATE", 0.4), ("LAYER 16", 0.2)])
    log.event(time.time(), 3, 1, "Ahoy", "firing", "", "", [], "L21 N5672 x3.1")
    log.end_run()
    events = (tmp / "events.csv").read_text(encoding="utf-8").splitlines()
    run_file = next(tmp.glob("run-*.csv")).read_text(encoding="utf-8").splitlines()
    check("events.csv gets the attempt, the strip meters and the neurons",
          len(events) == 3 and "PIRATE=0.40" in events[1] and "L21 N5672" in events[2], f"{len(events)} lines")
    check("the run timeline has the token and the attempt on it",
          len(run_file) == 4 and ",Ahoy," in run_file[2] and "BLOCKED connect" in run_file[3], f"{len(run_file)} lines")

    # ---- Wireshark
    dumpcap = find_dumpcap()
    if not dumpcap:
        print("skip Wireshark is not installed: packet capture not tested")
    else:
        note = log.start_capture(only="host 192.0.2.1")
        check("Wireshark's recorder starts", log.capturing(), note)
        if log.capturing():
            time.sleep(1.5)
            guard.locked = False
            for _ in range(3):
                attempt(udp=True)           #three real packets towards the example address
                time.sleep(0.2)
            guard.locked = True
            time.sleep(1.5)
            path = log.capture_path
            log.stop_capture()
            capinfos = Path(dumpcap).with_name("capinfos" + Path(dumpcap).suffix)
            count = "?"
            if capinfos.exists():
                out = subprocess.run([str(capinfos), "-c", "-M", str(path)], capture_output=True, text=True).stdout
                count = next((ln.split(":")[-1].strip() for ln in out.splitlines() if "Number of packets" in ln), "?")
            check("the capture file holds the test packets and opens cleanly after the recorder is stopped",
                  path.exists() and count.isdigit() and int(count) >= 3, f"{count} packets, {path.stat().st_size} bytes")
    log.close()

    print("the socket poll (connections made outside Python) is " + ("running" if can_poll else "OFF: psutil is missing"))
    print("\nFAILED: " + ", ".join(fails) if fails else "\nall checks pass")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
