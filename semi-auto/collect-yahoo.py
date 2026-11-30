"""Read-only Yahoo daily source adapter; requires explicit data-use permission.
No credentials, broker, trading, or publication. Original provider helper reused.
"""
import argparse, importlib.util, json, re, subprocess, time
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
PIN="8d7f610d31815ac237724a99c5d504e02f9bc9a9"
BASE="research/no12-prebuy-causal-runtime-20261011"
def need(v, code):
    if not v: raise ValueError(code)
def load_original(root):
    def git(*args):
        return subprocess.check_output(["git","-C",str(root),*args],text=True).strip()
    need(git("rev-parse","HEAD")==PIN,"ORIGINAL_COMMIT_MISMATCH")
    need(not git("status","--porcelain","--untracked-files=all","--",BASE),"ORIGINAL_SOURCE_CHANGED")
    spec=importlib.util.spec_from_file_location("original_yahoo",root/BASE/"tools/no11_yahoo_weekly_history.py")
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--original",type=Path,required=True);ap.add_argument("--seed",type=Path,required=True)
    ap.add_argument("--asof",required=True);ap.add_argument("--session",required=True);ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--personal-research-terms-acknowledged",action="store_true")
    ap.add_argument("--yahoo-automated-access-permission-confirmed",action="store_true")
    a=ap.parse_args()
    need(a.personal_research_terms_acknowledged and a.yahoo_automated_access_permission_confirmed,"YAHOO_PERMISSION_REQUIRED")
    root=a.original.resolve(); seed_path=a.seed.resolve();out=a.out.resolve(); own=Path(__file__).resolve().parents[1]
    need(all(root not in p.parents and own not in p.parents for p in (seed_path,out)),"PRIVATE_PATH_REQUIRED")
    need(not out.exists(),"NEW_OUTPUT_REQUIRED")
    seed=json.loads(seed_path.read_text("utf-8"))
    syms=seed.get("weekly")
    need(seed.get("schema")=="ARK_SEMI_AUTO_WEEK_SEED_V1" and seed.get("orderTransmission") is False and isinstance(syms,list) and 1<=len(syms)<=500 and len(set(syms))==len(syms) and all(isinstance(s,str) and re.fullmatch(r"[0-9A-Z]{4}\.T",s) for s in syms),"SEED_INVALID")
    asof=date.fromisoformat(a.asof); session=date.fromisoformat(a.session)
    need(date.fromisoformat(seed["weekStart"])<=session<=date.fromisoformat(seed["weekEnd"]) and date.fromisoformat(seed["asOf"])<=asof<session,"SESSION_INVALID")
    need(datetime.now(timezone(timedelta(hours=9)))>=datetime(asof.year,asof.month,asof.day,19,tzinfo=timezone(timedelta(hours=9))),"SOURCE_NOT_FINAL_WINDOW")
    original=load_original(root)
    import yfinance as yf
    start=(asof-timedelta(days=175)).isoformat(); end=(asof+timedelta(days=1)).isoformat()
    observations=[]
    for i in range(0,len(syms),16):
        batch=syms[i:i+16]; started=original.stamp()
        frame=original.fetch_batch(yf,batch,start,end)
        finished=original.stamp(); available={}
        for s in batch:
            try: available[s]=original.ticker_rows(frame[s])
            except (KeyError,TypeError,ValueError): available[s]=[]
        need(any(available.values()),"VENDOR_ALL_EMPTY_STOP")
        for s,rows in available.items():
            observations.append(original.observation(s,a.asof,rows,"OBSERVED" if rows else "UNAVAILABLE",started,finished))
        if i+16<len(syms): time.sleep(5)
    with out.open("x",encoding="utf-8") as fh:
        json.dump({"seed":seed,"asOf":a.asof,"session":a.session,"observations":observations},fh,ensure_ascii=False,allow_nan=False)
if __name__=="__main__": main()
