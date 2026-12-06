import json
import unittest

import conftest  # noqa: F401  (sets sys.path)
from playtodecker import sunshine_config as sc


class ManagedSettingsTest(unittest.TestCase):
    def test_contains_settings_validated_on_the_deck(self):
        s = sc.managed_settings("/x/apps.json")
        self.assertEqual(s["system_tray"], "disabled")
        self.assertEqual(s["encoder"], "vaapi")
        self.assertEqual(s["capture"], "kms")
        self.assertEqual(s["hevc_mode"], "1")
        self.assertEqual(s["av1_mode"], "1")
        self.assertEqual(s["file_apps"], "/x/apps.json")
        self.assertNotIn("csrf_allowed_origins", s)
        self.assertEqual(s["max_bitrate"], "0")  # no cap by default

    def test_max_bitrate_is_written_in_kbps(self):
        self.assertEqual(sc.managed_settings("a", (), 15)["max_bitrate"], "15000")

    def test_origins_are_comma_separated_sorted_and_deduplicated(self):
        s = sc.managed_settings("a", ["https://b:47990", "https://a:47990", "https://b:47990", ""])
        self.assertEqual(s["csrf_allowed_origins"], "https://a:47990,https://b:47990")

    def test_web_ui_origins_skip_empty_hosts(self):
        self.assertEqual(sc.web_ui_origins("192.168.1.5", ""), ["https://192.168.1.5:47990"])


class MergeTest(unittest.TestCase):
    def test_empty_file_gets_all_managed_keys(self):
        out = sc.merge("", {"a": "1", "b": "2"})
        self.assertEqual(out, "a = 1\nb = 2\n")

    def test_replaces_managed_values_in_place_and_keeps_other_lines(self):
        existing = "# my comment\nencoder = vulkan\nfps = [60]\n"
        out = sc.merge(existing, {"encoder": "vaapi"})
        self.assertEqual(out, "# my comment\nencoder = vaapi\nfps = [60]\n")

    def test_drops_duplicates_of_managed_keys(self):
        out = sc.merge("encoder = a\nx = 1\nencoder = b\n", {"encoder": "vaapi"})
        self.assertEqual(out, "encoder = vaapi\nx = 1\n")

    def test_is_idempotent(self):
        managed = sc.managed_settings("/apps.json", ["https://1.2.3.4:47990"])
        once = sc.merge("min_log_level = info\n", managed)
        self.assertEqual(sc.merge(once, managed), once)

    def test_handles_crlf_and_spacing(self):
        out = sc.merge("encoder=vulkan\r\nother =  x \r\n", {"encoder": "vaapi"})
        self.assertEqual(out, "encoder = vaapi\nother =  x \n")
        self.assertEqual(sc.parse(out), {"encoder": "vaapi", "other": "x"})


class ParseTest(unittest.TestCase):
    def test_later_duplicates_win_and_comments_are_ignored(self):
        self.assertEqual(sc.parse("# a = 0\na = 1\n\na = 2\nnoequals\n"), {"a": "2"})


class AppsJsonTest(unittest.TestCase):
    def test_single_desktop_app_without_prep_commands(self):
        data = json.loads(sc.apps_json())
        self.assertEqual(data["apps"], [{"name": "Desktop"}])


if __name__ == "__main__":
    unittest.main()
