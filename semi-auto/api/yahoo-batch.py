"""Manual, bounded Yahoo data requests. Never scheduled."""
from http.server import BaseHTTPRequestHandler
from datetime import date, datetime, timedelta
import json, os, sys, math, time, re
from pathlib import Path
import importlib.util
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("collector",ROOT/"collect-yahoo.py")
collector=importlib.util.module_from_spec(spec);spec.loader.exec_module(collector)
BATCH_LIMIT=8
def quote_from_info(symbol, info, now):
    """Use explicit regular-session quote fields only; never substitute a candle close."""
    try:
        price=float(info["regularMarketPrice"])
        prev=float(info["regularMarketPreviousClose"])
        timestamp=float(info["regularMarketTime"])
        if info.get("currency")!="JPY" or not all(math.isfinite(x) and x>0 for x in (price,prev,timestamp)):
            raise ValueError("QUOTE_INVALID")
        trade=datetime.fromtimestamp(timestamp,collector.JST)
        if trade>now or trade<now-timedelta(days=10):
            raise ValueError("QUOTE_TIME_INVALID")
        return {"symbol":symbol,"price":price,"previousClose":prev,"changePct":100*(price/prev-1),"marketTime":trade.isoformat(),"currency":"JPY"}
    except (ValueError,TypeError,KeyError,OverflowError,OSError):
        return {"symbol":symbol,"status":"UNAVAILABLE"}

def collect_quotes(yf,seed,symbols):
    if not isinstance(symbols,list) or not 1<=len(symbols)<=BATCH_LIMIT or not all(isinstance(s,str) and re.fullmatch(r"[0-9A-Z]{4}\\.T",s) and s in seed["weekly"] for s in symbols) or len(set(symbols))!=len(symbols):
        raise ValueError("QUOTE_SCOPE")
    out=[]
    for i,s in enumerate(symbols):
        info=yf.Ticker(s).get_info()
        out.append(quote_from_info(s,info,datetime.now(collector.JST)))
        if i+1<len(symbols): time.sleep(1)
    return out

class handler(BaseHTTPRequestHandler):
    def send(self,status,body):
        data=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(status);self.send_header("Content-Type","application/json");self.send_header("Cache-Control","no-store");self.end_headers();self.wfile.write(data)
    def do_POST(self):
        if os.environ.get("VERCEL_ENV")!="preview":
            return self.send(403,{"error":"PREVIEW_ONLY"})
        if os.environ.get("ARK_YAHOO_ACCESS_CONFIRMED")!="true":
            return self.send(503,{"error":"YAHOO_ACCESS_NOT_CONFIRMED"})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=4096: raise ValueError("INPUT_SIZE")
            req=json.loads(self.rfile.read(length))
            seed=json.loads((ROOT/"week-seed.json").read_text("utf-8"))
            if req.get("action")=="quotes":
                import yfinance as yf
                if yf.__version__!=collector.VERSION: raise ValueError("YFINANCE_VERSION_MISMATCH")
                return self.send(200,{"quotes":collect_quotes(yf,seed,req["symbols"]),"source":"YFINANCE_UNOFFICIAL_QUOTE","realTimeCertified":False})
            asof,session=date.fromisoformat(req["asOf"]),date.fromisoformat(req["session"])
            syms=collector.validate_seed(seed,asof,session)
            offset=req["offset"]
            if type(offset) is not int or offset<0 or offset>=len(syms): raise ValueError("OFFSET")
            now=datetime.now(collector.JST)
            if now<datetime(asof.year,asof.month,asof.day,19,tzinfo=collector.JST): raise ValueError("SOURCE_NOT_FINAL_WINDOW")
            import yfinance as yf
            if yf.__version__!=collector.VERSION: raise ValueError("YFINANCE_VERSION_MISMATCH")
            subset={**seed,"weekly":syms[offset:offset+BATCH_LIMIT]}
            result=collector.collect(yf,subset,asof,session,max_seconds=235)
            return self.send(200,{"observations":result["observations"],"nextOffset":offset+len(result["observations"])})
        except Exception:
            return self.send(502,{"error":"YAHOO_BATCH_FAILED_STOP_NO_RETRY"})
