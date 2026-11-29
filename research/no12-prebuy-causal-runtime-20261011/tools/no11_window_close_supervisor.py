"""Detached operator lifetime supervisor; only delegates an already approved invocation.

The stop latch is permanent for the current JST day. It never deletes claims,
cancels orders, kills Excel, or replays a request. Offline staging only.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

JST = timezone(timedelta(hours=9))

def today():
    return datetime.now(JST).date().isoformat()

def latch_path(day, store=None):
    if not isinstance(day, str) or not re.fullmatch(r"20\d\d-\d\d-\d\d", day):
        raise ValueError("INVALID_SESSION")
    root = Path(store) if store is not None else Path(os.environ["LOCALAPPDATA"]) / "ArkTerminal/No12/unified-launcher"
    if not root.is_absolute() or not root.is_dir() or root.is_symlink():
        raise ValueError("STOP_STORE_INVALID")
    return root / ("WINDOW-CLOSE-" + day + ".stop")

def stop_requested(day, store=None):
    p = latch_path(day, store)
    return p.exists() or p.is_symlink()

def request_stop(day, store=None):
    p = latch_path(day, store)
    if p.is_symlink():
        raise ValueError("STOP_SYMLINK")
    try:
        with p.open("xb") as out:
            out.write(b"STOP\n")
            out.flush()
            os.fsync(out.fileno())
    except FileExistsError:
        if p.is_symlink() or not p.is_file():
            raise
    return p

class WindowCloseRequested(KeyboardInterrupt):
    """Unwind through original cleanup, distinct from an unexpected interrupt."""

class Owner:
    def __init__(self, pid):
        import ctypes
        from ctypes import wintypes
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.api.OpenProcess.restype = wintypes.HANDLE
        self.api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.api.WaitForSingleObject.restype = wintypes.DWORD
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.api.CloseHandle.restype = wintypes.BOOL
        self.handle = self.api.OpenProcess(0x00100000, False, pid)
        if not self.handle:
            raise OSError("OWNER_HANDLE_UNAVAILABLE")
    def alive(self):
        result = self.api.WaitForSingleObject(self.handle, 0)
        if result not in (0, 258):
            raise OSError("OWNER_WAIT_FAILED")
        return result == 258
    def close(self):
        self.api.CloseHandle(self.handle)

def supervise(owner, launch, stopped, signal, sleep=time.sleep):
    if stopped() or not owner.alive():
        signal()
        return 0
    child = launch()
    sent = False
    while child.poll() is None:
        if not sent:
            try:
                dead = not owner.alive()
            except OSError:
                dead = True
            if dead or stopped():
                signal()
                sent = True
        sleep(.2)
    # Only the child's actual exit status establishes success.
    return child.returncode

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--owner", type=int, required=True)
    p.add_argument("--script", type=Path, required=True)
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--account", type=Path, required=True)
    p.add_argument("--order-ids", type=Path, required=True)
    p.add_argument("--python", type=Path, required=True)
    p.add_argument("--resume", type=Path)
    p.add_argument("--operator-approved", action="store_true", required=True)
    a = p.parse_args()
    if os.name != "nt" or a.owner != os.getppid() or not a.operator_approved:
        raise ValueError("OWNER_IDENTITY")
    expected = Path(__file__).resolve().parent.parent / "windows/Run-No11ReceivedSessionOperatorLive.ps1"
    if a.script.resolve() != expected or a.script.is_symlink():
        raise ValueError("OPERATOR_IDENTITY")
    day = today()
    cfg = json.loads(a.config.read_text(encoding="utf-8-sig"))
    if cfg.get("sessionDate") != day or cfg.get("schemaId") != "ARK_NO11_READONLY_BOOTSTRAP_CONFIG_V1":
        raise ValueError("SESSION_IDENTITY")
    # Preserve original parameters, original approval and the original checks.
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
           "-File", str(a.script), "-ConfigFile", str(a.config),
           "-AccountWorkbookPath", str(a.account), "-OrderIdWorkbookPath", str(a.order_ids),
           "-PythonExecutable", str(a.python), "-IApproveFullArkLiveOrdersForThisSession"]
    if a.resume:
        cmd += ["-ResumeRun", str(a.resume)]
    store = latch_path(day).parent
    logs = store / "logs"
    logs.mkdir(exist_ok=True)
    if logs.is_symlink():
        raise ValueError("LOG_PATH")
    token = uuid.uuid4().hex
    log = logs / ("DetachedOperator-" + day + "-" + token + ".log")
    env = dict(os.environ, ARK_NO11_DETACHED_OPERATOR="1")
    owner = Owner(a.owner)
    try:
        with log.open("xb") as out:
            def launch():
                return subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL,
                                        stdout=out, stderr=subprocess.STDOUT,
                                        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                                        close_fds=True)
            return supervise(owner, launch, lambda: stop_requested(day), lambda: request_stop(day))
    finally:
        owner.close()

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("NO11_WINDOW_CLOSE=STOP_OR_CLEANUP_UNVERIFIED", file=sys.stderr)
        raise SystemExit(2)
