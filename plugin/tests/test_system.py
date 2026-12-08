import os
import tempfile
import unittest

import conftest  # noqa: F401
from playtogedeck.system import find_pids


class FindPidsTest(unittest.TestCase):
    def test_matches_command_line_and_skips_other_entries(self):
        with tempfile.TemporaryDirectory() as root:
            def proc(pid, argv):
                os.makedirs(os.path.join(root, str(pid)))
                with open(os.path.join(root, str(pid), "cmdline"), "wb") as fh:
                    fh.write(b"\0".join(a.encode() for a in argv) + b"\0")

            proc(101, ["/data/engine/tailscaled", "--state=/s", "--socket=/run/ptd/tailscaled.sock"])
            proc(102, ["/opt/tailscale/tailscaled", "--socket=/run/tailscale/tailscaled.sock"])
            proc(103, ["sunshine", "/cfg/sunshine.conf"])
            os.makedirs(os.path.join(root, "self"))
            os.makedirs(os.path.join(root, "104"))  # vanished process: no cmdline
            self.assertEqual(find_pids("--socket=/run/ptd/tailscaled.sock", root), [101])
            self.assertEqual(find_pids("/cfg/sunshine.conf", root), [103])
            self.assertEqual(find_pids("nothing", root), [])

    def test_missing_proc_root(self):
        self.assertEqual(find_pids("x", "/definitely/not/here"), [])


if __name__ == "__main__":
    unittest.main()
