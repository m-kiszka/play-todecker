import os
import tempfile
import unittest

import conftest  # noqa: F401
from playtogedeck.guest_status import GuestLogWatcher, apply_line

INFO = "[2026-12-05 20:00:00.000]: Info: "


class ApplyLineTest(unittest.TestCase):
    def test_counts_connects_disconnects_and_timeouts(self):
        count = apply_line(0, INFO + "CLIENT CONNECTED")
        self.assertEqual(count, 1)
        self.assertEqual(apply_line(count, INFO + "CLIENT DISCONNECTED"), 0)
        self.assertEqual(apply_line(count, INFO + "100.64.0.2: Ping Timeout"), 0)
        self.assertEqual(apply_line(0, INFO + "CLIENT DISCONNECTED"), 0)  # never negative
        self.assertEqual(apply_line(1, INFO + "Initial Ping Timeout"), 1)  # not a client leaving
        self.assertEqual(apply_line(1, INFO + "New streaming session started"), 1)


class GuestLogWatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "sunshine-stdout.log")

    def tearDown(self):
        self.tmp.cleanup()

    def append(self, text, mode="a"):
        with open(self.path, mode, encoding="utf-8", newline="") as fh:
            fh.write(text)

    def test_missing_file_means_nobody(self):
        self.assertEqual(GuestLogWatcher(self.path).poll(), 0)

    def test_follows_appended_lines_and_partial_lines(self):
        w = GuestLogWatcher(self.path)
        self.append(INFO + "CLIENT CONN")
        self.assertEqual(w.poll(), 0)
        self.append("ECTED\n")
        self.assertEqual(w.poll(), 1)
        self.assertEqual(w.poll(), 1)
        self.append(INFO + "CLIENT DISCONNECTED\r\n")
        self.assertEqual(w.poll(), 0)

    def test_truncated_log_starts_over(self):
        w = GuestLogWatcher(self.path)
        self.append(INFO + "CLIENT CONNECTED\n" + INFO + "some long line to make the file bigger\n")
        self.assertEqual(w.poll(), 1)
        self.append(INFO + "x\n", mode="w")
        self.assertEqual(w.poll(), 0)

    def test_reset(self):
        w = GuestLogWatcher(self.path)
        self.append(INFO + "CLIENT CONNECTED\n")
        w.poll()
        self.append("", mode="w")
        w.reset()
        self.assertEqual(w.poll(), 0)


if __name__ == "__main__":
    unittest.main()
