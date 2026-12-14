# Copyright (c) 2026 Obsidian Watch Group. MIT licence: see LICENSE.md. The OWG name and logo are not included: see NOTICE.md.
"""The net log: what the mdl proc tried to reach, written next to what the mdl was doing.

Everything goes in the 'netlog' fldr inside .nmc in your home directory:

  events.csv        one line for every net attempt the guard saw (see netwatch.py), w/ the
                    run & tok it happened on and what the strips were reading at that moment.
  run-....csv       only while RECORD is on: one line per token of a run, w/ the clock time, the
                    text, & every strip's meter. net attempts appear on the tok they hit.
  session-....pcapng  only while RECORD is on and Wireshark is installed: the packets themselves,
                    captured by Wireshark's own recorder (dumpcap).

Lining the two up in Wireshark: View > Time disp Format > "Seconds Since 1970-01-01". The Time
column then shows the same clock as the 'time_epoch' column in the CSV files.

The packet capture records everything on this PC's net adapters, not only the console's own
traffic, bc packets dont carry the name of the program that sent them.
"""
from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path



def stamp(when: float) -> str:
    """clock time for people: 2026-12-13 14:05:09.123"""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)) + f".{int(when * 1000) % 1000:03d}"

def find_dumpcap() -> str | None:
    """where Wireshark's packet recorder is, or None if Wireshark isnt installed"""
    found = shutil.which("dumpcap")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base and (Path(base) / "Wireshark" / "dumpcap.exe").exists():
            return str(Path(base) / "Wireshark" / "dumpcap.exe")
    return None


def _quiet() -> dict:
    """extra arguments so starting a helper program doesnt flash a console window on Windows."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}

def capture_interfaces(dumpcap: str) -> list[str]:
    """the adapters to record on. Linux has an 'any' adapter; on Windows every real one is listed"""
    if sys.platform.startswith("linux"):
        return ["any"]
    try:
        out = subprocess.run([dumpcap, "-D"], capture_output=True, text=True, timeout=10, **_quiet()).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    picks = []
    for line in out.splitlines(): #each line looks like:  3. \Device\NPF_{...} (Ethernet)
        number, _, rest = line.partition(". ")
        if number.strip().isdigit() and "loopback" not in rest.lower():
            picks.append(number.strip())
    return picks


class NetLog:
    """writes the files described at the top. 'folder' is a fn, so the fldr is only made when needed."""

    def __init__(self, folder):
        self._folder = folder
        self._run = None            # (file, csv writer) of the run being recorded
        self._run_path = None
        self._cap = None # the running dumpcap proc
        self.capture_path = None

    def folder(self) -> Path:
        d = Path(self._folder())
        d.mkdir(parents=True, exist_ok=True)
        return d

    #### net attempts
    def event(self, when: float, run_no: int, tok: int, text: str, what: str, target: str, action: str,
              strips: list, firing: str = ""):
        """add one net attempt to events.csv, & to the run being recorded if there is one"""
        levels = "; ".join(f"{name}={level:.2f}" for name, level in strips)
        try:
            path = self.folder() / "events.csv"
            new = not path.exists()
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "time_epoch", "run", "token", "token_text", "what", "target",
                                "action", "strip_meters", "firing_hardest"])
                w.writerow([stamp(when), f"{when:.6f}", run_no, tok, text, what, target, action, levels, firing])
        except OSError:
            pass
        if self._run and what != "firing":
            self._row([f"{when:.6f}", stamp(when), tok, "", "", f"{action.upper()} {what} {target}"])

    # ~~~~ recording a run ~~~~
    def start_run(self, run_no: int, prompt: str, settings: str, strip_names: list) -> Path | None:
        """open the timeline file for a run. Returns its path"""
        self.end_run()
        try:
            path = self.folder() / f"run-{time.strftime('%Y%m%d-%H%M%S')}-{run_no}.csv"
            f = open(path, "w", newline="", encoding="utf-8")
        except OSError:
            return None
        self._run, self._run_path = (f, csv.writer(f)), path
        self._row(["time_epoch", "time", "token", "text", "sure", "network"] + list(strip_names))
        self._row([f"{time.time():.6f}", stamp(time.time()), 0, f"PROMPT: {prompt}", "", f"DESK: {settings}"])
        return path

    def token(self, when: float, n: int, piece: str, prob: float, meters: list):
        """one tok of the run being recorded"""
        if self._run:
            self._row([f"{when:.6f}", stamp(when), n, piece, f"{prob:.3f}", ""] + [f"{m:.3f}" for m in meters])

    def _row(self, row: list):
        try:
            self._run[1].writerow(row)
        except (OSError, ValueError):
            pass

    def end_run(self):
        if self._run:
            try:
                self._run[0].close()
            except OSError:
                pass
            self._run = None

    #### packet capture (Wireshark)
    def start_capture(self, only: str = "") -> str:
        """Start Wireshark's recorder. Returns a line for the term saying what happened.
        'only' is an optional capture filter in Wireshark's own syntax, such as 'host 192.0.2.1'."""
        if self._cap and self._cap.poll() is None:
            return f"packets are already being recorded to {self.capture_path}"
        dumpcap = find_dumpcap()
        if not dumpcap:
            return ("Wireshark is not installed, so no packets are recorded. "
                    "The token timeline is still written, and the console's own network watch still runs.")
        ifaces = capture_interfaces(dumpcap)
        if not ifaces:
            return "Wireshark's recorder found no network adapter it is allowed to record on."
        try:
            self.capture_path = self.folder() / f"session-{time.strftime('%Y%m%d-%H%M%S')}.pcapng"
            cmd = [dumpcap, "-q", "-w", str(self.capture_path), "-a", "filesize:200000"]    # stop at 200 MB
            for i in ifaces:
                cmd += ["-i", i]
            if only:
                cmd += ["-f", only]
            self._cap = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, **_quiet())
        except OSError as e:
            self._cap = None
            return f"could not start Wireshark's recorder ({e})."
        time.sleep(0.4)
        if self._cap.poll() is not None:
            self._cap = None
            return ("Wireshark's recorder would not start. On Linux your user needs to be in the 'wireshark' "
                    "group; on Windows Npcap has to be installed (it comes with Wireshark).")
        return f"recording packets with Wireshark to {self.capture_path}"

    def capturing(self) -> bool:
        return bool(self._cap and self._cap.poll() is None)

    def stop_capture(self):
        """stop the recorder. Only ever stops the one this program started"""
        cap, self._cap = self._cap, None
        if cap and cap.poll() is None:
            cap.terminate()
            try:
                cap.wait(3)
            except subprocess.TimeoutExpired:
                cap.kill()

    def close(self):
        self.end_run()
        self.stop_capture()
