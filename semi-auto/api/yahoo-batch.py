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

def previous_close_quote(ticker,symbol,asof,comparison):
    frame=ticker.history(start=comparison.isoformat(),end=(asof+timedelta(days=1)).isoformat(),interval="1d",auto_adjust=False,back_adjust=False,repair=False,actions=True,rounding=False,raise_errors=True,timeout=20)
    rows={idx.date():row for idx,row in frame.iterrows()}
    try:
        price=float(rows[asof]["Close"]); prev=float(rows[comparison]["Close"])
        if not all(math.isfinite(v) and v>0 for v in (price,prev)): raise ValueError("CLOSE_INVALID")
        q={"symbol":symbol,"price":price,"previousClose":prev,"changePct":100*(price/prev-1),"marketTime":asof.isoformat()+"T15:30:00+09:00","currency":"JPY","kind":"PREVIOUS_CLOSE","comparisonDate":comparison.isoformat()}
        try:
            high,low=map(float,(rows[asof]["High"],rows[asof]["Low"]))
            if all(math.isfinite(v) and v>0 for v in (high,low)) and low<=price<=high:
                q["priorRange"]={"date":asof.isoformat(),"close":price,"high":high,"low":low}
        except (KeyError,TypeError,ValueError): pass
        return q
    except (ValueError,KeyError,TypeError):
        return {"symbol":symbol,"status":"UNAVAILABLE"}

def opening_gap(op, high, low):
    try:
        op,high,low=map(float,(op,high,low))
        if not all(math.isfinite(v) and v>0 for v in (op,high,low)) or high<low: return None
        return "UP" if op>high else "DOWN" if op<low else "NONE"
    except (TypeError,ValueError): return None

def apply_range(q, op, asof, prior):
    if not isinstance(prior,dict) or prior.get("date")!=asof.isoformat(): return False
    try:
        close,high,low=map(float,(prior["close"],prior["high"],prior["low"]))
        if not all(math.isfinite(v) and v>0 for v in (close,high,low)) or abs(close/q["previousClose"]-1)>0.0001 or not low<=close<=high: return False
        gap=opening_gap(op,high,low)
        if gap is None: return False
        q.update({"gap":gap,"openPrice":op,"previousHigh":high,"previousLow":low,"rangeDate":asof.isoformat()})
        return True
    except (KeyError,TypeError,ValueError,ZeroDivisionError): return False

def attach_gap(ticker, q, info, asof, prior=None):
    q["gap"]=None
    if not q.get("marketTime"): return q
    try:
        op=float(info["regularMarketOpen"])
        if not math.isfinite(op) or op<=0: return q
    except (KeyError,TypeError,ValueError): return q
    q["openPrice"]=op
    if apply_range(q,op,asof,prior): return q
    try:
        frame=ticker.history(start=asof.isoformat(),end=(asof+timedelta(days=1)).isoformat(),interval="1d",auto_adjust=False,back_adjust=False,repair=False,actions=True,rounding=False,raise_errors=True,timeout=20)
        rows=[row for idx,row in frame.iterrows() if idx.date()==asof]
        if len(rows)==1:
            row=rows[0]
            apply_range(q,op,asof,{"date":asof.isoformat(),"close":row["Close"],"high":row["High"],"low":row["Low"]})
    except Exception:
        # A failed range lookup must not discard an otherwise valid current quote.
        q["gapStatus"]="RANGE_UNAVAILABLE"

    return q

def collect_quotes(yf,seed,symbols,req):
    if not isinstance(symbols,list) or not 1<=len(symbols)<=BATCH_LIMIT or not all(isinstance(s,str) and re.fullmatch(r"[0-9A-Z]{4}\.T",s) and s in seed["weekly"] for s in symbols) or len(set(symbols))!=len(symbols):
        raise ValueError("QUOTE_SCOPE")
    now=datetime.now(collector.JST)
    preopen=now.hour<9
    asof=date.fromisoformat(req["asOf"])
    if not asof<now.date() or (now.date()-asof).days>14: raise ValueError("CLOSE_DATES")
    if preopen:
        comparison=date.fromisoformat(req["comparisonDate"])
        if not comparison<asof or (now.date()-comparison).days>14: raise ValueError("CLOSE_DATES")
    out=[]
    for i,s in enumerate(symbols):
        ticker=yf.Ticker(s)
        if preopen:
            out.append(previous_close_quote(ticker,s,asof,comparison))
        else:
            info=ticker.get_info()
            q=quote_from_info(s,info,datetime.now(collector.JST))
            if q.get("marketTime","")[:10]==now.date().isoformat():
                q["kind"]="CURRENT"
                q=attach_gap(ticker,q,info,asof,(req.get("priorRanges") or {}).get(s))
            elif q.get("marketTime"): q={"symbol":s,"status":"UNAVAILABLE"}
            out.append(q)
        if i+1<len(symbols): time.sleep(1)
    return out

def metrics_for(ticker, asof, session, morning):
    def num(x, positive=False):
        try:
            v=float(x)
            return v if math.isfinite(v) and (v>0 if positive else v>=0) else None
        except (ValueError,TypeError): return None
    frame=ticker.history(start=(asof-timedelta(days=175)).isoformat(),end=(asof+timedelta(days=1)).isoformat(),interval="1d",auto_adjust=False,back_adjust=False,repair=False,actions=True,rounding=False,raise_errors=True,timeout=20)
    bars=[(idx.date(),row) for idx,row in frame.iterrows() if idx.date()<=asof]
    bars.sort(key=lambda x:x[0])
    m={}
    if bars and bars[-1][0]==asof:
        row=bars[-1][1]
        for field,key in [("Close","previousClose"),("High","previousHigh"),("Low","previousLow")]:
            v=num(row.get(field),True)
            if v is not None: m[key]=v
        close=m.get("previousClose")
        if close:
            for n,key in [(5,"shortReturnPct"),(25,"mediumReturnPct"),(75,"longReturnPct")]:
                if len(bars)>n:
                    prev=num(bars[-1-n][1].get("Close"),True)
                    if prev: m[key]=100*(close/prev-1)
        if len(bars)>=21:
            vols=[num(r.get("Volume")) for _,r in bars[-21:-1]]
            last=num(row.get("Volume"))
            if last is not None and all(v is not None for v in vols) and sum(vols)>0: m["volumeRatio"]=last/(sum(vols)/20)
    if not morning:
        info=ticker.get_info()
        q=quote_from_info("unused",info,datetime.now(collector.JST))
        if q.get("marketTime") and q["marketTime"][:10]==session.isoformat():
            m["currentPrice"]=q["price"]
            m["intradayReturnPct"]=q["changePct"]
            op=num(info.get("regularMarketOpen"),True)
            if op is not None: m["openPrice"]=op
            # If price basis disagrees, do not compare an open to prior high/low.
            if m.get("previousClose") is not None and abs(m["previousClose"]/q["previousClose"]-1)>0.0001:
                for k in ("previousHigh","previousLow","previousClose"): m.pop(k,None)
    return m or None

def collect_metrics(yf,seed,req):
    asof,session=date.fromisoformat(req["asOf"]),date.fromisoformat(req["session"])
    syms=collector.validate_seed(seed,asof,session)
    now=datetime.now(collector.JST)
    if session!=now.date() or now.hour<8 or now.hour>=16: raise ValueError("AI_SESSION")
    symbols=req["symbols"]
    if not isinstance(symbols,list) or not 1<=len(symbols)<=4 or len(set(symbols))!=len(symbols) or not all(s in syms for s in symbols): raise ValueError("AI_SCOPE")
    morning=req.get("slot")=="08:50"
    out=[]
    for i,s in enumerate(symbols):
        out.append({"symbol":s,"metrics":metrics_for(yf.Ticker(s),asof,session,morning)})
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
            if req.get("action")=="ai-metrics":
                import yfinance as yf
                if yf.__version__!=collector.VERSION: raise ValueError("YFINANCE_VERSION_MISMATCH")
                return self.send(200,{"rows":collect_metrics(yf,seed,req),"realTimeCertified":False})
            if req.get("action")=="quotes":
                import yfinance as yf
                if yf.__version__!=collector.VERSION: raise ValueError("YFINANCE_VERSION_MISMATCH")
                quotes=collect_quotes(yf,seed,req["symbols"],req)
                print("ARK_QUOTE_GAP_COUNTS "+json.dumps({"quotes":sum("price" in q for q in quotes),"up":sum(q.get("gap")=="UP" for q in quotes),"down":sum(q.get("gap")=="DOWN" for q in quotes),"none":sum(q.get("gap")=="NONE" for q in quotes),"unknown":sum(q.get("kind")=="CURRENT" and q.get("gap") is None for q in quotes)}))
                return self.send(200,{"quotes":quotes,"source":"YFINANCE_UNOFFICIAL_QUOTE","realTimeCertified":False})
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
