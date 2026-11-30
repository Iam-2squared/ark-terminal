"""Manual, bounded Yahoo data requests. Never scheduled."""
from http.server import BaseHTTPRequestHandler
from datetime import date, datetime, timedelta
import json, os, sys
from pathlib import Path
import importlib.util
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("collector",ROOT/"collect-yahoo.py")
collector=importlib.util.module_from_spec(spec);spec.loader.exec_module(collector)
BATCH_LIMIT=25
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
