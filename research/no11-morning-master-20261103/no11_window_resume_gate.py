"""One explicitly reviewed voluntary-stop continuation; no deletion or replay.

Readiness is a short-lived result of the existing reconciliation preview.
The actual resume always revalidates the broker and the original run.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re

JST = timezone(timedelta(hours=9))
SCHEMA = "ARK_WINDOW_CLOSE_RESUME_V1"

def need(ok, code):
    if not ok:
        raise ValueError("NO11_WINDOW_RESUME_" + code)

def load(path):
    p = Path(path)
    need(p.is_file() and not p.is_symlink() and p.stat().st_size <= 100000, "FILE")
    raw = p.read_bytes()
    return json.loads(raw.decode("utf-8-sig")), hashlib.sha256(raw).hexdigest()

def prefix(store, day):
    need(re.fullmatch(r"20\d\d-\d\d-\d\d", day) is not None, "DAY")
    return Path(store) / ("WINDOW-CLOSE-" + day)

def suffix(base, extra):
    return base.with_name(base.name + extra)

def original_stop(store, day):
    base = prefix(store, day)
    p = suffix(base, ".stop")
    need(p.is_file() and not p.is_symlink() and p.read_bytes() == b"STOP\n", "STOP_LATCH")
    receipts = [f for f in Path(store).glob(base.name + "-*.result.json")
                if re.fullmatch(re.escape(base.name) + r"-[a-f0-9]{32}\.result\.json", f.name)]
    need(len(receipts) == 1, "STOP_RECEIPT")
    f = receipts[0]
    r, digest = load(f)
    need(r.get("schemaId") == "ARK_WINDOW_CLOSE_COMPLETION_V1"
         and r.get("sessionDate") == day and r.get("stopConfirmed") is True
         and type(r.get("exitCode")) is int and r["exitCode"] == 0
         and type(r.get("operatorPid")) is int and r["operatorPid"] > 0
         and f.name == base.name + "-" + r.get("token", "") + ".result.json"
         and r.get("resumeAuthorized") is False and r.get("brokerOrdersCancelled") is False,
         "STOP_UNVERIFIED")
    need(not suffix(base, ".resume.json").exists()
         and not suffix(base, ".resume.stop").exists(), "RESUME_ALREADY_USED_OR_STOPPED")
    return digest

def closed_binding(store, day, run, attempt_name):
    base = prefix(store, day)
    candidates = [f for f in Path(store).glob(base.name+'-*.result.json') if re.fullmatch(re.escape(base.name)+r'-[a-f0-9]{32}\.result\.json', f.name)]
    need(len(candidates)==1, 'STOP_RECEIPT')
    record, _ = load(candidates[0])
    attempt_file = Path(run)/attempt_name/'attempt.json'
    attempt, pin = load(attempt_file)
    need(record.get('runRoot')==str(run) and record.get('attempt')==attempt_name and record.get('attemptSha256')==pin and attempt.get('status')=='CLOSED' and type(attempt.get('exitCode')) is int and attempt['exitCode']==0, 'STOP_ATTEMPT_BINDING')
    return pin

def verified_stop(store, day, run, attempt):
    stop_sha = original_stop(store, day)
    need(attempt.get("status") == "CLOSED" and type(attempt.get("exitCode")) is int
         and attempt["exitCode"] == 0 and attempt.get("sessionDate") == day
         and attempt.get("runRoot") == str(run), "COLLECTOR_CLOSURE")
    last = sorted(Path(run).glob("attempt-*"))[-1]
    closed_binding(store, day, run, last.name)
    return stop_sha

def preview_receipt(store, day, *, stop_sha, run, attempt, observation_sha, at):
    base = prefix(store, day)
    need(original_stop(store, day) == stop_sha, "STOP_CHANGED")
    need(at.utcoffset() == timedelta(hours=9) and at.date().isoformat() == day
         and "09:00" <= at.strftime("%H:%M") < "15:20", "WINDOW")
    pin = closed_binding(store, day, run, attempt)
    return {"schemaId": SCHEMA, "sessionDate": day, "stopSha256": stop_sha, "attemptSha256": pin,
            "runRoot": str(run), "attempt": attempt, "observationSha256": observation_sha,
            "reviewedAtJst": at.isoformat(), "resumeAuthorized": False,
            "orderTransmission": False}

def eligible(store, day, at):
    base = prefix(store, day)
    stop_sha = original_stop(store, day)
    need(at.date().isoformat() == day and at.weekday() < 5
         and "09:00" <= at.strftime("%H:%M") < "15:20", "WINDOW")
    files = sorted(Path(store).glob(base.name + "-*.review.json"), key=lambda x:x.stat().st_mtime_ns, reverse=True)
    need(files, "REVIEW_REQUIRED")
    r, digest = load(files[0])
    reviewed = datetime.fromisoformat(r["reviewedAtJst"])
    need(r.get("schemaId") == SCHEMA and r.get("sessionDate") == day
         and r.get("stopSha256") == stop_sha and r.get("resumeAuthorized") is False
         and r.get("orderTransmission") is False and reviewed.utcoffset() == timedelta(hours=9)
         and 0 <= (at-reviewed).total_seconds() <= 60, "REVIEW_EXPIRED_OR_CHANGED")
    need(isinstance(r.get("attempt"), str) and re.fullmatch(r"attempt-\d{4}", r["attempt"])
         and isinstance(r.get("observationSha256"), str) and re.fullmatch("[a-f0-9]{64}", r["observationSha256"]), "REVIEW_IDENTITY")
    run = Path(r["runRoot"])
    need(run.is_absolute() and run.is_dir() and not run.is_symlink()
         and re.fullmatch(r"session-"+re.escape(day)+r"-[a-f0-9]{32}",run.name)
         and sorted(run.glob("attempt-*"))[-1].name == r["attempt"], "ATTEMPT_CHANGED")
    need(closed_binding(store, day, run, r["attempt"]) == r.get("attemptSha256"), "ATTEMPT_CHANGED")
    need(not (Path(store)/("RESUME-"+day+"-"+r["attempt"]+".launch.json")).exists(), "RESUME_ALREADY_REQUESTED")
    return r, digest
