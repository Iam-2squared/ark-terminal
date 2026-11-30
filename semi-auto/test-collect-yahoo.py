import unittest
from datetime import date, datetime
import importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location("collector",Path(__file__).with_name("collect-yahoo.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Frame:
    def iterrows(self):
        return iter([(datetime(2026,11,27),{"Close":100}), (datetime(2026,11,30),{"Close":101}), (datetime(2026,12,1),{"Close":999})])
class Vendor:
    def __init__(self): self.calls=[]
    def Ticker(self,s):
        self.calls.append(s)
        return self
    def history(self,**kw):
        assert kw["auto_adjust"] is False and kw["raise_errors"] is True and kw["end"]=="2026-12-01"
        return Frame()
class Tests(unittest.TestCase):
    def test_scope(self):
        seed={"schema":"ARK_SEMI_AUTO_WEEK_SEED_V1","orderTransmission":False,"weekly":["1234.T","5678.T"],"asOf":"2026-11-27","weekStart":"2026-11-30","weekEnd":"2026-12-04"}
        vendor=Vendor()
        x=m.collect(vendor,seed,date(2026,11,30),date(2026,12,1),clock=lambda:"2026-11-30T23:00:00+09:00",pause=lambda _:None)
        self.assertEqual(vendor.calls,seed["weekly"])
        self.assertEqual([v["close"] for v in x["observations"][0]["rows"]],["100","101"])
        self.assertFalse(x["observations"][0]["splitAdjustmentCertified"])
        with self.assertRaises(ValueError):m.validate_seed({**seed,"weekly":["1234.T","1234.T"]},date(2026,11,30),date(2026,12,1))
    def test_adaptive_limit(self):
        seed={"schema":"ARK_SEMI_AUTO_WEEK_SEED_V1","orderTransmission":False,"weekly":["1234.T","5678.T","7203.T"],"asOf":"2026-11-27","weekStart":"2026-11-30","weekEnd":"2026-12-04"}
        vendor=Vendor()
        clock=iter([0,1,236])
        x=m.collect(vendor,seed,date(2026,11,30),date(2026,12,1),clock=lambda:"2026-11-30T23:00:00+09:00",pause=lambda _:None,max_seconds=235,monotonic=lambda:next(clock))
        self.assertEqual(vendor.calls,seed["weekly"][:2])
        self.assertEqual(len(x["observations"]),2)
    def test_invalid_price(self):
        for val in ("nan",0,-1,"Infinity"):
            with self.assertRaises(ValueError):m.normalize_close(val)
spec2=importlib.util.spec_from_file_location("quotes",Path(__file__).with_name("api")/"yahoo-batch.py")
q=importlib.util.module_from_spec(spec2);spec2.loader.exec_module(q)
class GapTests(unittest.TestCase):
    def test_gap_boundaries(self):
        for op,want in [(105,"UP"),(104,"NONE"),(95,"NONE"),(89,"DOWN"),(None,None),(float("nan"),None)]:
            self.assertEqual(q.opening_gap(op,104,90),want)
    def test_cached_range_skips_history(self):
        class NoHistory:
            def history(self,**kw): raise AssertionError("cached range should be used")
        base={"previousClose":100,"marketTime":"2026-12-01T09:01:00+09:00"}
        prior={"date":"2026-11-30","close":100,"high":104,"low":90}
        out=q.attach_gap(NoHistory(),dict(base),{"regularMarketOpen":105},date(2026,11,30),prior)
        self.assertEqual(out["gap"],"UP")
        self.assertEqual(out["rangeDate"],"2026-11-30")
        out=q.attach_gap(NoHistory(),dict(base),{"regularMarketOpen":105},date(2026,11,30),{**prior,"close":50})
        self.assertIsNone(out["gap"])
        self.assertEqual(out["gapStatus"],"RANGE_UNAVAILABLE")
    def test_no_open_no_gap(self):
        self.assertIsNone(q.attach_gap(None,{"marketTime":"x"},{},date(2026,11,30))["gap"])
if __name__=="__main__":unittest.main()
