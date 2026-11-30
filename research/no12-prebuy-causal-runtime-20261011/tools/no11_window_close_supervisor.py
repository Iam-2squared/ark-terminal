"""Detached operator lifetime supervisor; only delegates an already approved invocation.

The stop latch is permanent for the current JST day. It never deletes claims,
cancels orders, kills Excel, or replays a request. Offline staging only.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta, timezone
import json
import hashlib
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


def resume_generation(day, root):
    token = os.environ.get("ARK_NO11_WINDOW_RESUME_TOKEN", "")
    if not token:
        return ""
    if not re.fullmatch("[a-f0-9]{32}", token):
        raise ValueError("RESUME_TOKEN")
    permit = root / ("WINDOW-CLOSE-" + day + ".resume.json")
    if permit.is_symlink() or not permit.is_file() or permit.stat().st_size > 100000:
        raise ValueError("RESUME_PERMIT")
    body = json.loads(permit.read_text(encoding="utf-8-sig"))
    if (body.get("schemaId") != "ARK_WINDOW_CLOSE_RESUME_PERMIT_V1"
            or body.get("sessionDate") != day or body.get("token") != token
            or body.get("orderResendAllowed") is not False
            or not re.fullmatch(r"attempt-\d{4}", body.get("attempt", ""))
            or not re.fullmatch(r"[a-f0-9]{64}", body.get("originalStopSha256", ""))):
        raise ValueError("RESUME_PERMIT")
    old = root / ("WINDOW-CLOSE-" + day + ".stop")
    receipts = [f for f in root.glob("WINDOW-CLOSE-" + day + "-*.result.json")
                if re.fullmatch(r"WINDOW-CLOSE-" + re.escape(day) + r"-[a-f0-9]{32}\.result\.json", f.name)]
    if (old.is_symlink() or old.read_bytes() != b"STOP\n" or len(receipts) != 1
            or receipts[0].is_symlink()
            or hashlib.sha256(receipts[0].read_bytes()).hexdigest() != body["originalStopSha256"]):
        raise ValueError("ORIGINAL_STOP_CHANGED")
    marker = root / ("RESUME-" + day + "-" + body["attempt"] + ".launch.json")
    if marker.is_symlink() or not marker.is_file():
        raise ValueError("ORIGINAL_RESUME_MARKER")
    launch = json.loads(marker.read_text(encoding="utf-8-sig"))
    if (launch.get("schemaId") != "ARK_NO11_SAME_RUN_NATIVE_RESUME_LAUNCH_V1"
            or launch.get("sessionDate") != day or launch.get("runRoot") != body.get("runRoot")
            or launch.get("operatorConfirmed") is not True or launch.get("sameRunOnly") is not True
            or launch.get("orderResendAllowed") is not False):
        raise ValueError("ORIGINAL_RESUME_MARKER")
    return ".resume"


def claim_resume(day, root, run):
    generation = resume_generation(day, root)
    if not generation:
        return
    permit = root / ("WINDOW-CLOSE-" + day + ".resume.json")
    body = json.loads(permit.read_text(encoding="utf-8-sig"))
    expected = Path(body.get("runRoot", ""))
    if (run is None or not run.is_absolute() or not expected.is_absolute()
            or run.is_symlink() or expected.is_symlink()
            or run.resolve(strict=True) != expected.resolve(strict=True)):
        raise ValueError("RESUME_RUN_MISMATCH")
    if stop_requested(day, root):
        raise ValueError("RESUME_STOP_ALREADY_REQUESTED")
    # The fresh generation may launch just once. Historical latch stays.
    with (root / ("WINDOW-CLOSE-" + day + ".resume.used")).open("xb") as f:
        f.write((body["token"] + "\n").encode("ascii"))
        f.flush()
        os.fsync(f.fileno())


def latch_path(day, store=None):
    if not isinstance(day, str) or not re.fullmatch(r"20\d\d-\d\d-\d\d", day):
        raise ValueError("INVALID_SESSION")
    root = Path(store) if store is not None else Path(os.environ["LOCALAPPDATA"]) / "ArkTerminal/No12/unified-launcher"
    if not root.is_absolute() or not root.is_dir() or root.is_symlink():
        raise ValueError("STOP_STORE_INVALID")
    return root / ("WINDOW-CLOSE-" + day + resume_generation(day, root) + ".stop")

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

def confirm_close(confirm, signal):
    """No means no side effect; yes only requests cooperative stop."""
    if not confirm():
        return False
    signal()
    return True



def closed_attempt_binding(config, day):
    # A completion record is not by itself a certificate of collector closure.
    # Bind the exact current run and latest original signed attempt by raw hash.
    try:
        root = Path(config["privateRoot"])
        pointer = root / ("received-session-" + day + ".active.json")
        if not root.is_absolute() or root.is_symlink() or pointer.is_symlink():
            return {}
        p = json.loads(pointer.read_text(encoding="utf-8-sig"))
        run = Path(p["runRoot"])
        if (p.get("schemaId") != "ARK_NO11_RECEIVED_ACTIVE_RUN_V1"
                or p.get("sessionDate") != day or run.parent != root or run.is_symlink()
                or not re.fullmatch("session-"+re.escape(day)+"-[a-f0-9]{32}", run.name)):
            return {}
        attempt = sorted(run.glob("attempt-*"))[-1]
        file = attempt / "attempt.json"
        if attempt.is_symlink() or file.is_symlink():
            return {}
        raw = file.read_bytes()
        body = json.loads(raw.decode("utf-8-sig"))
        if (body.get("status") != "CLOSED" or body.get("sessionDate") != day
                or body.get("runRoot") != str(run) or body.get("exitCode") != 0):
            return {}
        return {"runRoot": str(run), "attempt": attempt.name,
                "attemptSha256": hashlib.sha256(raw).hexdigest()}
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {}

def completion(day, token, pid, code, store, config=None):
    """Publish only after the original operator child has actually exited."""
    if not stop_requested(day, store):
        return
    body = {"schemaId": "ARK_WINDOW_CLOSE_COMPLETION_V1", "sessionDate": day,
            "token": token, "operatorPid": pid, "exitCode": code,
            "stopConfirmed": code == 0, "brokerOrdersCancelled": False,
            "resumeAuthorized": False}
    if code == 0:
        binding = closed_attempt_binding(config, day) if config is not None else {}
        body.update(binding)
        # Process exit is not proof of collector closure. No positive stop
        # confirmation without the bound CLOSED attempt.
        body["stopConfirmed"] = bool(binding)
    path = Path(store) / ("WINDOW-CLOSE-" + day + resume_generation(day, Path(store)) + "-" + token + ".result.json")
    with path.open("x", encoding="utf-8") as out:
        json.dump(body, out, separators=(",", ":"))
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())


def managed_window(owner, launch, day, store, log, token, config):
    # A real managed window can cancel WM_CLOSE; a native console cannot
    # reliably veto CTRL_CLOSE_EVENT. No LIVE child before Tk is available.
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.title("ARK Terminal - LIVE console")
    root.geometry("900x510")
    root.configure(bg="#101214")
    state = tk.StringVar(value="STARTING")
    tk.Label(root, textvariable=state, fg="#d2e7ef", bg="#101214",
             font=("Segoe UI", 12), anchor="w").pack(fill="x", padx=12, pady=8)
    pane = tk.Text(root, bg="#101214", fg="#e4e4e4", font=("Consolas", 10),
                   state="disabled", wrap="none")
    pane.pack(fill="both", expand=True, padx=8, pady=8)
    finished = False
    child = None
    sent = False
    result = 2

    def signal():
        nonlocal sent
        request_stop(day, store)
        sent = True
        state.set("STOPPING - waiting for cleanup")

    def close():
        if finished:
            root.destroy()
            return
        if sent:
            messagebox.showinfo("ARK", "停止処理中です。終了確認までお待ちください。", parent=root)
            return
        try:
            confirm_close(lambda: messagebox.askyesno(
                "ARK - 停止確認", "ARKを停止しますか？\n発注済みの注文・保有株は自動で取り消し・売却しません。",
                parent=root, default="no"), signal)
        except OSError:
            state.set("STOP REQUEST FAILED - check engine manually")

    root.protocol("WM_DELETE_WINDOW", close)

    def tick():
        nonlocal finished, result
        try:
            if not sent and (not owner.alive() or stop_requested(day, store)):
                signal()
            if log.exists():
                with log.open("rb") as f:
                    f.seek(max(0, log.stat().st_size - 32768))
                    tail = f.read().decode("utf-8", errors="replace")
                pane.configure(state="normal")
                pane.delete("1.0", "end")
                pane.insert("end", tail)
                pane.see("end")
                pane.configure(state="disabled")
            code = child.poll()
            if code is not None:
                completion(day, token, child.pid, code, store, config)
                result = code
                finished = True
                state.set("STOPPED - review before resume" if sent and code == 0 else
                          ("OPERATOR EXITED" if code == 0 else "STOP UNVERIFIED - review required"))
                if sent:
                    root.after(1000, root.destroy)
                return
            root.after(300, tick)
        except Exception:
            # UI failures must not silently leave a running engine.
            try:
                signal()
            finally:
                root.quit()

    try:
        if stop_requested(day, store) or not owner.alive():
            request_stop(day, store)
            root.destroy()
            return 0
        child = launch()
        state.set("RUNNING - close to request stop")
        root.after(100, tick)
        root.mainloop()
        if not finished:
            request_stop(day, store)
            result = child.wait()
            completion(day, token, child.pid, result, store, config)
        return result
    finally:
        if child is not None and child.poll() is None:
            request_stop(day, store)
            child.wait()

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
    claim_resume(day, store, a.resume)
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
            return managed_window(owner, launch, day, store, log, token, cfg)
    finally:
        owner.close()

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("NO11_WINDOW_CLOSE=STOP_OR_CLEANUP_UNVERIFIED", file=sys.stderr)
        raise SystemExit(2)
