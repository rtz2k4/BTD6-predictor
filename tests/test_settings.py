import json
import tempfile
import unittest
from pathlib import Path

from btd6_overlay.settings import DEFAULT_HOTKEYS, Settings, load_settings, save_settings


class SettingsTest(unittest.TestCase):
    def test_defaults_for_missing_or_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            self.assertEqual(load_settings(path), Settings())
            path.write_text("{oops", encoding="utf-8")
            with self.assertLogs("btd6_overlay.settings", "WARNING"):
                self.assertEqual(load_settings(path), Settings())

    def test_values_are_clamped_and_bad_ones_ignored(self):
        with self.assertLogs("btd6_overlay.settings", "WARNING"):
            s = Settings.from_dict({
                "upcoming": 25, "opacity": 0.05, "scale": "big", "current_round": 0,
                "position": [10, "x"], "click_through": "yes", "round_set": " abr ",
                "hotkeys": {"next_round": "Ctrl+Alt+N", "launch_rockets": "Ctrl+R"},
            })
        self.assertEqual(s.upcoming, 10)
        self.assertEqual(s.opacity, 0.3)
        self.assertEqual(s.scale, 1.0)
        self.assertEqual(s.current_round, 1)
        self.assertIsNone(s.position)
        self.assertFalse(s.click_through)
        self.assertEqual(s.round_set, "abr")
        self.assertEqual(s.hotkeys["next_round"], "Ctrl+Alt+N")
        self.assertNotIn("launch_rockets", s.hotkeys)
        self.assertEqual(s.hotkeys["previous_round"], DEFAULT_HOTKEYS["previous_round"])

    def test_round_trip(self):
        s = Settings(round_set="abr", current_round=77, upcoming=8, opacity=0.75, scale=1.2,
                     position=[100, 200], click_through=True)
        s.hotkeys["toggle_visibility"] = ""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "settings.json"
            save_settings(s, path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["current_round"], 77)
            self.assertEqual(load_settings(path), s)


if __name__ == "__main__":
    unittest.main()
