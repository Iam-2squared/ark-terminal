import os
import json
import no11_window_close_display as display
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock
import no11_graceful_close_stage as stage

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / stage.BASE / "tools"))
import no11_window_close_supervisor as s

class CloseTests(unittest.TestCase):
    def test_reversible_stage(self):
        for path in stage.EDITS:
            raw = (ROOT / path).read_bytes()
            for source in (raw, raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\n", "\r\n").encode()):
                patched = stage.transform(path, source)
                self.assertNotEqual(patched, source)
                with self.assertRaises(ValueError):
                    stage.transform(path, patched)

    def test_same_day_latch_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            self.assertFalse(s.stop_requested("2026-11-30", p))
            f = s.request_stop("2026-11-30", p)
            self.assertEqual(f.read_bytes(), b"STOP\n")
            self.assertEqual(s.request_stop("2026-11-30", p), f)
            self.assertFalse(s.stop_requested("2026-12-01", p))
            with self.assertRaises(ValueError):
                s.request_stop("../bad", p)

    def test_owner_dead_before_launch_never_spawns(self):
        owner = Mock()
        owner.alive.return_value = False
        launch, signal = Mock(), Mock()
        self.assertEqual(s.supervise(owner, launch, lambda: False, signal), 0)
        launch.assert_not_called()
        signal.assert_called_once()

    def test_existing_stop_never_spawns(self):
        owner = Mock()
        launch, signal = Mock(), Mock()
        self.assertEqual(s.supervise(owner, launch, lambda: True, signal), 0)
        launch.assert_not_called()
        signal.assert_called_once()

    def test_owner_exit_requests_stop_then_waits_without_kill(self):
        owner = Mock()
        owner.alive.side_effect = [True, True, False]
        child = Mock(returncode=0)
        child.poll.side_effect = [None, None, None, 0]
        signal = Mock()
        self.assertEqual(s.supervise(owner, lambda: child, lambda: False, signal, sleep=lambda _: None), 0)
        signal.assert_called_once()
        child.terminate.assert_not_called()
        child.kill.assert_not_called()

    def test_white_close_signal_preserves_failed_child_status(self):
        owner = Mock()
        owner.alive.return_value = True
        child = Mock(returncode=2)
        child.poll.side_effect = [None, None, 2]
        stop = Mock(side_effect=[False, True])
        signal = Mock()
        self.assertEqual(s.supervise(owner, lambda: child, stop, signal, sleep=lambda _: None), 2)
        signal.assert_called_once()

    def test_confirmation_no_does_not_stop(self):
        signal = Mock()
        self.assertFalse(s.confirm_close(lambda: False, signal))
        signal.assert_not_called()
        self.assertTrue(s.confirm_close(lambda: True, signal))
        signal.assert_called_once()

    def test_status_waits_for_actual_completion(self):
        day = "2026-11-30"
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            self.assertEqual(display.inspect(store, day), "NONE")
            s.request_stop(day, store)
            self.assertEqual(display.inspect(store, day), "STOPPING / AWAITING CONFIRMATION")
            s.completion(day, "a"*32, 123, 0, store)
            self.assertEqual(display.inspect(store, day), "STOPPED / RESUME CHECK REQUIRED")
            self.assertEqual(display.inspect(store, "2026-12-01"), "NONE")

    def test_failure_never_reports_stopped(self):
        day = "2026-11-30"
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            s.request_stop(day, store)
            s.completion(day, "b"*32, 123, 2, store)
            self.assertEqual(display.inspect(store, day), "STOP UNVERIFIED")

    def test_standby_ack_cannot_override_native_claim(self):
        day = "2026-11-30"
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            s.request_stop(day, store)
            (store / ("WINDOW-CLOSE-" + day + ".standby-stopped")).write_bytes(b"STOPPED_BEFORE_CLAIM\n")
            self.assertEqual(display.inspect(store, day), "STANDBY STOPPED / RESUME CHECK REQUIRED")
            (store / ("PREOPEN-" + day + ".execution-claimed")).touch()
            self.assertEqual(display.inspect(store, day), "STOP UNVERIFIED")

    @unittest.skipUnless(os.name == "nt", "Windows process handles")
    def test_actual_windows_owner_handle_and_cooperative_detached_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            owner_process = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(60)"])
            owner = s.Owner(owner_process.pid)
            child = None
            stop = root / "WINDOW-CLOSE-2026-11-30.stop"
            closed = root / "mock-closed"
            script = "import pathlib,sys,time;a,b=map(pathlib.Path,sys.argv[1:]);\nwhile not a.exists():time.sleep(.05)\nb.write_text('mock cleanup complete')"
            try:
                def launch():
                    nonlocal child
                    child = subprocess.Popen([sys.executable, "-c", script, str(stop), str(closed)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
                    owner_process.terminate()
                    owner_process.wait(timeout=10)
                    return child
                self.assertEqual(s.supervise(owner, launch, lambda: stop.exists(),
                    lambda: s.request_stop("2026-11-30", root)), 0)
                self.assertEqual(closed.read_text(), "mock cleanup complete")
                self.assertFalse(owner.alive())
            finally:
                owner.close()
                if child is not None and child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
                if owner_process.poll() is None:
                    owner_process.kill()
                    owner_process.wait(timeout=5)

if __name__ == "__main__":
    unittest.main()
