"""Keeping the computer awake during a render, sharing the film lock with status checks, and making several shots at once."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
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


class SeveralShots(unittest.TestCase):
    def crew(self, code):
        crew = job.Crew(SimpleNamespace(final=False, width=64, keep_frames=False), Path("film"))
        self.assertEqual(crew.command[-3:], ["--width", "64", "--only"])
        crew.command = [sys.executable, "-c", code]
        self.addCleanup(crew.stop)
        return crew

    def wait(self, crew):
        ended, deadline = [], time.monotonic()+90
        while crew.running and time.monotonic() < deadline:
            ended += crew.finished()
            time.sleep(.02)
        return ended

    def test_shots_run_side_by_side_and_report(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        crew = self.crew("import os, sys, time\n"         # Each one ends only once it has seen all three.
                         f"here = {folder.name!r}\nopen(os.path.join(here, sys.argv[1]), 'w').close()\n"
                         "for _ in range(1200):\n    if len(os.listdir(here)) == 3: sys.exit()\n    time.sleep(.05)\nsys.exit(1)")
        for name in ("s1", "s2"):
            crew.start(name)
        self.assertEqual(crew.finished(), [])
        crew.start("s3")
        self.assertEqual(sorted(self.wait(crew)), ["s1", "s2", "s3"])

    def test_failures_name_the_shot(self):
        for code, says in (("raise SystemExit(3)", "s1 failed"), ("import os, signal; os.kill(os.getpid(), signal.SIGKILL)", "memory ran out.*--at-once 1")):
            if "SIGKILL" in code and os.name == "nt":
                continue
            crew = self.crew(code)
            crew.start("s1")
            with self.assertRaisesRegex(RuntimeError, says):
                self.wait(crew)

    def test_stop_ends_them(self):
        crew = self.crew("import time; time.sleep(60)")
        crew.start("s1")
        child, since = crew.running["s1"], time.monotonic()
        crew.stop()
        self.assertIsNotNone(child.returncode)
        self.assertLess(time.monotonic()-since, 10)

    @unittest.skipIf(os.name == "nt", "Windows does not tell its memory")
    def test_small_computers_make_one_at_a_time(self):
        for gigabytes, cores, expected in ((8, 8, 1), (16.9, 4, 2), (64, 12, 3), (64, 2, 1)):
            with patch.object(job.os, "sysconf", lambda name, g=gigabytes: int(g*1e9/4096) if name == "SC_PHYS_PAGES" else 4096), patch.object(job.os, "cpu_count", lambda c=cores: c):
                self.assertEqual(job.together(), expected, (gigabytes, cores))
        self.assertEqual(job.together(5), 5)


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
