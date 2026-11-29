"""Read-only shutdown display. Never grants same-day resume."""
from datetime import datetime, timedelta, timezone
import argparse
import json
from pathlib import Path
import re

def inspect(store, day):
    store = Path(store)
    prefix = "WINDOW-CLOSE-" + day
    stop = store / (prefix + ".stop")
    if not stop.exists() and not stop.is_symlink():
        return "NONE"
    if stop.is_symlink() or not stop.is_file() or stop.read_bytes() != b"STOP\n":
        return "STOP UNVERIFIED"
    receipts = sorted(store.glob(prefix + "-*.result.json"))
    if receipts:
        if len(receipts) != 1:
            return "STOP UNVERIFIED"
        f = receipts[0]
        if f.is_symlink() or f.stat().st_size > 10000:
            return "STOP UNVERIFIED"
        r = json.loads(f.read_text(encoding="utf-8"))
        token = r.get("token", "")
        if (r.get("schemaId") != "ARK_WINDOW_CLOSE_COMPLETION_V1"
                or r.get("sessionDate") != day
                or not re.fullmatch("[a-f0-9]{32}", token)
                or f.name != prefix + "-" + token + ".result.json"
                or type(r.get("operatorPid")) is not int or r["operatorPid"] <= 0
                or r.get("brokerOrdersCancelled") is not False
                or r.get("resumeAuthorized") is not False):
            return "STOP UNVERIFIED"
        if r.get("stopConfirmed") is True and type(r.get("exitCode")) is int and r["exitCode"] == 0:
            return "STOPPED / RESUME CHECK REQUIRED"
        return "STOP UNVERIFIED"
    ack = store / (prefix + ".standby-stopped")
    if ack.exists() or ack.is_symlink():
        if (not ack.is_symlink() and ack.is_file()
                and ack.read_bytes() == b"STOPPED_BEFORE_CLAIM\n"
                and not (store / ("PREOPEN-" + day + ".execution-claimed")).exists()
                and not (store / ("TRADE-" + day + ".launch.json")).exists()):
            return "STANDBY STOPPED / RESUME CHECK REQUIRED"
        return "STOP UNVERIFIED"
    return "STOPPING / AWAITING CONFIRMATION"

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--store", type=Path, required=True)
    a = p.parse_args()
    day = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
    try:
        print(inspect(a.store, day))
    except (OSError, ValueError, TypeError, KeyError):
        print("STOP UNVERIFIED")

if __name__ == "__main__":
    main()
