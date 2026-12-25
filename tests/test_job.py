"""Keeping the computer awake during a render, and sharing the film lock with status checks."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director/scripts"))
import job
import studio


class Awake(unittest.TestCase):
    def test_mac_holds_until_the_render_ends(self):
        with patch.object(sys, "platform", "darwin"), patch.object(job.subprocess, "Popen") as start:
            with job.awake():
                self.assertEqual(start.call_args[0][0], ["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
                start.return_value.terminate.assert_not_called()
            start.return_value.terminate.assert_called_once()

    def test_released_after_a_failed_or_stopped_render(self):
        real = subprocess.Popen
        started = []

        def stand_in(command, **options):
            started.append(real([sys.executable, "-c", "import time; time.sleep(60)"], **options))
            return started[-1]
        for failure in (RuntimeError, KeyboardInterrupt):
            with patch.object(sys, "platform", "darwin"), patch.object(job.subprocess, "Popen", side_effect=stand_in):
                with self.assertRaises(failure), job.awake():
                    self.assertIsNone(started[-1].poll())
                    raise failure
            self.assertIsNotNone(started[-1].poll())

    def test_windows(self):
        state = Mock()
        fake = SimpleNamespace(windll=SimpleNamespace(kernel32=SimpleNamespace(SetThreadExecutionState=state)))
        with patch.object(sys, "platform", "win32"), patch.dict(sys.modules, ctypes=fake):
            with job.awake():
                state.assert_called_once_with(0x80000001)
            state.assert_called_with(0x80000000)

    def test_a_missing_helper_does_not_stop_the_render(self):
        ran = []
        with patch.object(sys, "platform", "darwin"), patch.object(job.subprocess, "Popen", side_effect=FileNotFoundError("caffeinate")), \
                patch("builtins.print"):
            with job.awake():
                ran.append(True)
        self.assertTrue(ran)

    def test_every_render_uses_it(self):
        with patch.object(job, "run") as run, patch.object(job, "awake") as awake:
            with tempfile.TemporaryDirectory() as tmp:
                film = Path(tmp).resolve()/"film"
                job.d.create(film, seconds=1)
                run.side_effect = lambda *a: self.assertTrue(awake.return_value.__enter__.called)
                with patch.object(sys, "argv", ["job.py", str(film)]):
                    job.main()
        run.assert_called_once()
        self.assertTrue(awake.return_value.__exit__.called)


class Lock(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.film = Path(folder.name).resolve()/"film"
        job.d.create(self.film, seconds=1)
        self.lock = (self.film/".director.lock").open("a")
        self.addCleanup(self.lock.close)
        job.lock_output(self.lock)

    def start(self):
        with patch.object(job, "run") as run, patch.object(job, "awake"), patch("sys.stderr"), \
                patch.object(sys, "argv", ["job.py", str(self.film)]):
            job.main()
        run.assert_called_once()

    def test_a_status_check_does_not_block_a_new_render(self):
        threading.Timer(.3, self.lock.close).start()
        self.start()

    def test_a_status_check_is_not_mistaken_for_a_render(self):
        threading.Timer(.05, self.lock.close).start()
        self.assertFalse(studio._running(self.film))

    def test_a_second_render_is_still_refused(self):
        self.assertTrue(studio._running(self.film))
        with self.assertRaises(SystemExit):
            self.start()


if __name__ == "__main__":
    unittest.main()
