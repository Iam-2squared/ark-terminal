"""Read-only browser open after successful OneClick reservation; no trade launch."""
from __future__ import annotations
import argparse
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

JST = timezone(timedelta(hours=9))
UI = "Start-No11OneClick.ps1"
WORKER = "Start-No11PreopenStandby.ps1"
HELPER = "ark_browser_preopen.py"
OLD = "oneclick-anytime-standby-v1-install.json"
NEW = "oneclick-preopen-browser-v1-install.json"
UI_BLOB = "6b593877b812ff7df11ea4edfb06231cc5ac16e2"
WORKER_BLOB = "3ab4adb720a6a9f7ffea68f0fafd2621fba66435"
BACKEND_BLOB = "5924df7b917fc50eedffacadf1641e8fadf9ab82"
HTML_BLOB = "b2f77f7b57a22e0593f7a7225a594e690e50d0f3"
NATIVE_UI_BLOB = "8d5bc4b120c4c8866766a43f936738d0d32d589c"
STAGER_BLOB = "d267744df7be6da21c9c9634f368a0b9f056b027"
ANCHOR = "   Need ($LASTEXITCODE -eq 0 -and ($result -contains 'NO11_PREOPEN_STANDBY=ARMED')) 'PREOPEN_RESERVATION_FAILED'"
HOOK = r"""
   # ARK_PREOPEN_BROWSER_V1: launch a separate read-only viewer after successful Arm.
   try{
    $viewer=Join-Path $PSScriptRoot 'ark_browser_preopen.py'
    if(Test-Path -LiteralPath $viewer -PathType Leaf){
     $viewerLogs=LogFiles 'PreopenBrowser'
     $viewerArgs=@('-B','-X','utf8',('"'+$viewer+'"'),'--open')
     [void](Start-Process -FilePath $python -ArgumentList ($viewerArgs -join ' ') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput $viewerLogs[0] -RedirectStandardError $viewerLogs[1] -PassThru)
    }
   }catch{
    # A viewer failure must not invalidate a successful reservation.
   }
"""

def need(ok, code):
    if not ok:
        raise ValueError("ARK_PREOPEN_BROWSER_" + code)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\0" + raw).hexdigest()

def safe(p, directory=False):
    p = Path(p)
    need(p.is_absolute(), "ABSOLUTE_PATH")
    for item in (p, *p.parents):
        need(not item.is_symlink() and not (getattr(item.lstat(), "st_file_attributes", 0) & 1024), "UNSAFE_PATH")
    need(p.is_dir() if directory else p.is_file(), "PATH_MISSING")
    return p

def read(p):
    p = safe(p)
    need(p.stat().st_size <= 5_000_000, "SIZE")
    obj = json.loads(p.read_text(encoding="utf-8-sig"))
    need(isinstance(obj, dict), "JSON_OBJECT")
    return obj

def patch(raw):
    bom = b"\xef\xbb\xbf" if raw.startswith(b"\xef\xbb\xbf") else b""
    source = raw.decode("utf-8-sig")
    lines = source.replace("\r\n", "\n")
    need("\r" not in lines and lines.count(ANCHOR) == 1 and "ARK_PREOPEN_BROWSER_V1" not in lines, "ANCHOR")
    sep = "\r\n" if "\r\n" in source else "\n"
    addition = HOOK.replace("\n", sep).rstrip("\r\n")
    result = source.replace(ANCHOR, ANCHOR + addition, 1)
    need(result.replace(addition, "", 1) == source, "NONREVERSIBLE")
    return bom + result.encode("utf-8")

def settings(store):
    b = read(store / "automatic-inputs.json")
    s = read(store / "settings.json")
    need(b.get("schemaId") == "ARK_NO11_AUTOMATIC_LAUNCHER_BINDING_V1" and b.get("orderTransmission") is False, "BINDING")
    need(s.get("schemaId") == "ARK_NO11_UNIFIED_LAUNCHER_SETTINGS_V1" and s.get("orderTransmission") is False and s.get("automaticOrderAuthorization") is False, "SETTINGS")
    engine = safe(b["engine"], True)
    backend = safe(engine / "tools/no11_live_ui2_readonly.py")
    page = safe(engine / "ui/no11_live_operations.html")
    native = safe(engine / "windows/Start-No11LiveUiReadOnly.ps1")
    need(blob(backend.read_bytes()) == BACKEND_BLOB and blob(page.read_bytes()) == HTML_BLOB and blob(native.read_bytes()) == NATIVE_UI_BLOB, "WEB_SOURCE_CHANGED")
    source = backend.read_text(encoding="utf-8-sig")
    need(all(x in source for x in ("--session", "--private-root", "--document", "--ready-file", "--token", "127.0.0.1", "WAITING_FOR_ACTIVE_REAL_RUN", "realOrderPermissionNotGrantedByUI")), "BACKEND_CONTRACT")
    return b, s, backend, page

def reservation(store, clock, home):
    day = clock.date().isoformat()
    r = read(store / ("PREOPEN-" + day + ".request.json"))
    at = datetime.fromisoformat(r["requestedAtJst"])
    need(r.get("schemaId") == "ARK_NO11_PREOPEN_STANDBY_REQUEST_V1" and r.get("sessionDate") == day and at.date() == clock.date() and at.utcoffset() == timedelta(hours=9) and at <= clock and "06:00:00" <= at.strftime("%H:%M:%S") < "09:00:00" and r.get("sameDayExplicitOrderApproval") is True and r.get("tradeLaunchedAtArm") is False and r.get("orderTransmissionAtArm") is False and r.get("earliestTradeStartJst") == day + "T09:00:00+09:00" and r.get("expiresAtJst") == day + "T09:02:00+09:00" and re.fullmatch("[a-f0-9]{32}", r.get("nonce", "")), "RESERVATION")
    need(r.get("standbyRunnerSha256") == sha(safe(home / WORKER).read_bytes()), "WORKER_CHANGED")
    return day, r

def viewer_window(clock):
    # Read-only viewer startup may finish during the existing reservation grace period.
    # This does not extend Arm, Trade, order approval or any other execution window.
    return clock.utcoffset() == timedelta(hours=9) and clock.weekday() < 5 and "06:00:00" <= clock.strftime("%H:%M:%S") < "09:02:00"

def open_view(store):
    need(os.name == "nt", "WINDOWS_ONLY")
    clock = datetime.now(JST)
    need(viewer_window(clock), "PREOPEN_ONLY")
    home = Path(__file__).resolve().parent
    day, req = reservation(store, clock, home)
    b, s, backend, page = settings(store)
    # V4 native preparation preserves privateRoot from the previous bootstrap.
    # Reading that location is not permission to start or redate the bootstrap.
    boot = read(safe(s["bootstrapConfigFile"]))
    need(boot.get("schemaId") == "ARK_NO11_READONLY_BOOTSTRAP_CONFIG_V1" and boot.get("orderTransmission") is False and boot.get("productionReady") is False, "BOOTSTRAP")
    private = safe(boot["privateRoot"], True)
    python = safe(b["python"])
    need(python.name.lower() == "python.exe", "PYTHON")
    ui = store.parent / "ui2-live-only"
    ui.mkdir(exist_ok=True)
    safe(ui, True)
    token = uuid.uuid4().hex
    stem = "preopen-ui-" + day + "-" + token
    ready = ui / (stem + ".ready.json")
    # Exclusive UI-only attempt record; never touch Trade claims or orders.
    with (ui / ("preopen-browser-" + day + "-" + req["nonce"] + ".once")).open("x"):
        pass
    with (ui / (stem + ".log")).open("xb") as out, (ui / (stem + ".err")).open("xb") as err:
        p = subprocess.Popen([str(python), "-B", str(backend), "--session", day, "--private-root", str(private), "--document", str(page), "--ready-file", str(ready), "--token", token], stdout=out, stderr=err, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for _ in range(100):
            if p.poll() is not None:
                break
            if ready.is_file():
                try:
                    r = read(ready)
                    break
                except (OSError, ValueError):
                    pass
            time.sleep(.1)
        else:
            r = {}
        need(p.poll() is None and ready.is_file(), "SERVER_NOT_READY")
        r = read(ready)
        need(r.get("schemaId") == "ARK_NO11_UI2_LIVE_ONLY_READY_V1" and r.get("sessionDate") == day and r.get("token") == token and r.get("pid") == p.pid and r.get("readOnly") is True and r.get("realOrderPermissionNotGrantedByUI") is True and re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]{1,5}/", r.get("url", "")), "READY_RECEIPT")
        os.startfile(r["url"])
    except Exception:
        # Only terminate the new UI-only child we own on failed startup.
        if p.poll() is None:
            p.terminate()
        raise
    print("ARK_PREOPEN_BROWSER=OPEN_REQUESTED_READONLY")

def install(store, stage, apply):
    need(os.name == "nt", "WINDOWS_ONLY")
    stage = safe(stage, True)
    stager = safe(stage / "stage_no11_anytime_cmd.py")
    need(blob(stager.read_bytes()) == STAGER_BLOB, "STAGER_PIN")
    b, s, backend, page = settings(store)
    py = safe(b["python"])
    subprocess.run([str(py), "-B", str(stager), "--verify", str(stage)], check=True, timeout=30)
    sys.path.insert(0, str(stage))
    import install_no11_anytime_preopen as old
    import install_no11_oneclick_display_v2 as original
    import no11_nightly_resume as n
    oldpath = safe(store / OLD)
    oldraw = oldpath.read_bytes()
    oldrecord = n.checkpoint(oldpath)
    need(oldrecord.get("phase") == "COMPLETE" and oldrecord.get("orderTransmission") is False, "OLD_INSTALL")
    home = safe(oldrecord["home"], True)
    launcher = safe(home / UI)
    worker = safe(home / WORKER)
    before = base64.b64decode(oldrecord["after"][UI], validate=True)
    need(blob(before) == UI_BLOB and blob(worker.read_bytes()) == WORKER_BLOB and oldrecord["fileSha256"][UI] == sha(before) and oldrecord["fileSha256"][WORKER] == sha(worker.read_bytes()), "PC_SOURCE_PIN")
    after = patch(before)
    helper = Path(__file__).resolve().read_bytes()
    target = home / HELPER
    journal = store / NEW
    record = {"schemaId": n.SCHEMA, "kind": "ARK_PREOPEN_BROWSER_INSTALL_V1", "oldJournalSha256": sha(oldraw), "before": base64.b64encode(before).decode("ascii"), "after": base64.b64encode(after).decode("ascii"), "helperSha256": sha(helper), "orderTransmission": False, "phase": "PREPARED"}
    def state():
        need(oldpath.read_bytes() == oldraw and worker.read_bytes() == base64.b64decode(oldrecord["after"][WORKER]), "OLD_SOURCE_CHANGED")
        current = safe(launcher).read_bytes()
        side = safe(target).read_bytes() if target.exists() or target.is_symlink() else None
        if not journal.exists():
            need(current == before and side is None, "UNEXPECTED_FILES")
            need(old.audit(store)[0] == "ALREADY_APPLIED", "PR620_CHAIN")
            return "READY_NOT_APPLIED"
        saved = n.checkpoint(safe(journal))
        phase = saved.pop("phase")
        need(saved == {k:v for k,v in record.items() if k != "phase"} and phase in ("PREPARED", "COMPLETE"), "JOURNAL_CHANGED")
        need(current in (before, after) and side in (None, helper) and (current != after or side == helper), "SOURCE_CHANGED")
        if phase == "COMPLETE":
            need(current == after and side == helper, "INSTALL_INCOMPLETE")
            return "ALREADY_APPLIED"
        return "INTERRUPTED_REQUIRES_APPLY"
    if not apply:
        return state()
    original.gate()
    with n.exclusive(store / "unified-refresh-install.lock"):
        original.gate()
        status = state()
        if status == "ALREADY_APPLIED":
            return status
        original.parse_launcher(after)
        subprocess.run([str(py), "-B", str(backend), "--offline-selftest"], check=True, timeout=20)
        if not journal.exists():
            n.atomic(journal, record)
        original.gate()
        state()
        if not target.exists():
            old.create_once(target, helper)
        original.gate()
        state()
        if launcher.read_bytes() == before:
            original.replace_exact(launcher, before, after)
        state()
        n.atomic(journal, dict(record, phase="COMPLETE"))
        need(state() == "ALREADY_APPLIED", "READBACK")
        return "APPLIED_NO_TRADE"

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--open", action="store_true")
    p.add_argument("--stage", type=Path)
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    try:
        store = safe(Path(os.environ["LOCALAPPDATA"]) / "ArkTerminal/No12/unified-launcher", True)
        if a.open:
            need(not a.apply and a.stage is None, "ARGUMENTS")
            open_view(store)
        else:
            need(a.stage is not None, "STAGE_REQUIRED")
            print("ARK_PREOPEN_BROWSER_INSTALL=" + install(store, a.stage, a.apply))
            print("NATIVE_TRADE_AND_BROKER_SOURCES_UNCHANGED=True")
            print("STANDBY_WORKER_UNCHANGED=True")
        print("ORDER_TRANSMISSION=False")
    except Exception as e:
        code = str(e)
        if not re.fullmatch("ARK_PREOPEN_BROWSER_[A-Z0-9_]+", code):
            code = "ARK_PREOPEN_BROWSER_UNVERIFIED_SOURCE_OR_RUNTIME"
        print("ARK_PREOPEN_BROWSER=BLOCKED|" + code)
        print("ORDER_TRANSMISSION=False")
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
