"""Fresh Yahoo Finance daily adapter, independent of the historical PC collector.
Outputs only the existing Yahoo observation contract; never edits G1/Chart50.
"""
import argparse
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import time

JST = timezone(timedelta(hours=9))
SOURCE = "YFINANCE_UNOFFICIAL_PERSONAL_RESEARCH_DAILY"
VERSION = "1.8.0"

def need(ok, code):
    if not ok:
        raise ValueError(code)

def stamp():
    return datetime.now(JST).isoformat(timespec="milliseconds")

def normalize_close(value):
    try:
        d = Decimal(str(value))
    except (ValueError, TypeError, InvalidOperation):
        raise ValueError("INVALID_CLOSE") from None
    need(d.is_finite() and d > 0, "INVALID_CLOSE")
    s = format(d, "f")
    need(len(s) <= 96 and re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", s), "INVALID_CLOSE")
    return s

def validate_seed(seed, asof, session):
    syms = seed.get("weekly")
    need(seed.get("schema") == "ARK_SEMI_AUTO_WEEK_SEED_V1" and seed.get("orderTransmission") is False and isinstance(syms,list) and 1<=len(syms)<=500 and all(isinstance(s,str) and re.fullmatch(r"[0-9A-Z]{4}\.T",s) for s in syms) and len(set(syms))==len(syms),"SEED_INVALID")
    first,last,anchor = (date.fromisoformat(seed[k]) for k in ("weekStart","weekEnd","asOf"))
    need(first.weekday()==0 and last-first==timedelta(days=4) and anchor<first and first<=session<=last and anchor<=asof<session,"SESSION_INVALID")
    return syms

def normalize(frame, symbol, asof, started, finished):
    rows, seen = [], set()
    if frame is not None:
        for index, row in frame.iterrows():
            day = index.date()
            if day > asof:
                continue
            need(day not in seen, "DUPLICATE_SESSION")
            seen.add(day)
            # Missing close is an explicit missing session, never interpolated.
            try:
                close = normalize_close(row.get("Close"))
            except ValueError:
                continue
            rows.append({"session":day.isoformat(),"close":close})
    rows.sort(key=lambda r:r["session"])
    return {"schemaId":"ARK_NO11_YAHOO_WEEKLY_HISTORY_OBSERVATION_V1",
            "symbol":symbol,"asOfSession":asof.isoformat(),"sourceProvider":SOURCE,
            "sourceInterval":"1d","autoAdjustRequested":False,"usesYahooCloseNotAdjClose":True,
            "corporateActionPriceBasisCertified":False,"splitAdjustmentCertified":False,
            "originalVendorDecimalCertified":False,"requestedAtJst":started,"receivedAtJst":finished,
            "status":"OBSERVED" if rows else "UNAVAILABLE","rows":rows,
            "productionReady":False,"orderTransmission":False}

def collect(yf,seed,asof,session,clock=stamp,pause=time.sleep,max_seconds=None,monotonic=time.monotonic):
    syms=validate_seed(seed,asof,session)
    start=(asof-timedelta(days=175)).isoformat()
    end=(asof+timedelta(days=1)).isoformat()
    observations=[]
    began=monotonic()
    for i,s in enumerate(syms):
        if observations and max_seconds is not None and monotonic()-began>=max_seconds:
            break
        started=clock()
        # Sequential requests; failures (including throttling) stop the run.
        # No retries, proxy rotation, price repair or adjusted-close substitution.
        frame=yf.Ticker(s).history(start=start,end=end,interval="1d",auto_adjust=False,
              back_adjust=False,repair=False,actions=True,rounding=False,
              raise_errors=True,timeout=20)
        observations.append(normalize(frame,s,asof,started,clock()))
        if i+1<len(syms): pause(1.0)
    need(any(r["rows"] for r in observations),"ALL_EMPTY")
    return {"seed":seed,"asOf":asof.isoformat(),"session":session.isoformat(),"observations":observations}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--seed",type=Path,required=True)
    ap.add_argument("--asof",required=True)
    ap.add_argument("--session",required=True)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--personal-research-terms-acknowledged",action="store_true")
    ap.add_argument("--yahoo-automated-access-permission-confirmed",action="store_true")
    a=ap.parse_args()
    need(a.personal_research_terms_acknowledged and a.yahoo_automated_access_permission_confirmed,"YAHOO_PERMISSION_REQUIRED")
    repo=Path(__file__).resolve().parents[1]
    seed_path,out=a.seed.resolve(),a.out.resolve()
    need(all(repo not in p.parents and p!=repo for p in (seed_path,out)),"PRIVATE_PATH_REQUIRED")
    need(not out.exists(),"NEW_OUTPUT_REQUIRED")
    seed=json.loads(seed_path.read_text("utf-8"))
    asof,session=date.fromisoformat(a.asof),date.fromisoformat(a.session)
    validate_seed(seed,asof,session)
    need(datetime.now(JST)>=datetime(asof.year,asof.month,asof.day,19,tzinfo=JST),"SOURCE_NOT_FINAL_WINDOW")
    import yfinance as yf
    need(yf.__version__==VERSION,"YFINANCE_VERSION_MISMATCH")
    result=collect(yf,seed,asof,session)
    with out.open("x",encoding="utf-8") as fh:
        json.dump(result,fh,ensure_ascii=False,allow_nan=False)
    print("OBSERVATIONS="+str(len(result["observations"])))
if __name__=="__main__":
    main()
