import hashlib
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
import ark_browser_preopen as p
import no11_anytime_preopen as widening

HERE = Path(__file__).resolve().parent

class PreopenBrowser(unittest.TestCase):
    def test_patch_exact_after_success_and_preserves_trade(self):
        original = widening.ui((HERE / p.UI).read_bytes())
        for data in (original, b"\xef\xbb\xbf" + original.decode("utf-8-sig").replace("\r\n", "\n").replace("\n", "\r\n").encode()):
            after = p.patch(data)
            before = data.decode("utf-8-sig").replace("\r\n", "\n")
            text = after.decode("utf-8-sig").replace("\r\n", "\n")
            self.assertEqual(text.replace(p.HOOK.rstrip("\n"), "", 1), before)
            self.assertEqual(text.count("ARK_PREOPEN_BROWSER_V1"), 1)
            self.assertLess(text.index(p.ANCHOR), text.index("ARK_PREOPEN_BROWSER_V1"))
            self.assertIn("'--open'", text)
            self.assertIn("06:00:00", text)
            with self.assertRaises(ValueError):
                p.patch(after)

    def test_readonly_viewer_grace_window(self):
        for clock, allowed in (
            ("2026-11-30T05:59:59+09:00", False),
            ("2026-11-30T06:00:00+09:00", True),
            ("2026-11-30T08:59:59+09:00", True),
            ("2026-11-30T09:00:00+09:00", True),
            ("2026-11-30T09:01:32+09:00", True),
            ("2026-11-30T09:01:59+09:00", True),
            ("2026-11-30T09:02:00+09:00", False),
            ("2026-11-29T08:30:00+09:00", False),
            ("2026-11-30T08:30:00+00:00", False),
        ):
            self.assertEqual(p.viewer_window(datetime.fromisoformat(clock)), allowed, clock)

    def test_reservation_only_same_day_and_no_order_authority(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            worker = home / p.WORKER
            worker.write_bytes(b"synthetic worker")
            day = "2026-11-30"
            f = home / ("PREOPEN-" + day + ".request.json")
            req = dict(schemaId="ARK_NO11_PREOPEN_STANDBY_REQUEST_V1",
                       sessionDate=day, requestedAtJst=day+"T06:00:00+09:00",
                       sameDayExplicitOrderApproval=True, tradeLaunchedAtArm=False,
                       orderTransmissionAtArm=False, earliestTradeStartJst=day+"T09:00:00+09:00",
                       expiresAtJst=day+"T09:02:00+09:00", nonce="a"*32,
                       standbyRunnerSha256=hashlib.sha256(worker.read_bytes()).hexdigest())
            now = datetime.fromisoformat(day+"T07:00:00+09:00")
            f.write_text(json.dumps(req))
            self.assertEqual(p.reservation(home, now, home)[0], day)
            for change in (dict(requestedAtJst=day+"T05:59:59+09:00"),
                           dict(orderTransmissionAtArm=True), dict(standbyRunnerSha256="x"),
                           dict(sessionDate="2026-11-29")):
                f.write_text(json.dumps(dict(req, **change)))
                with self.assertRaises(ValueError):
                    p.reservation(home, now, home)

if __name__ == "__main__":
    unittest.main()
