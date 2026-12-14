"""Overlay window behaviour, driven with synthetic Qt events on the offscreen platform."""

import sys
import unittest
from unittest import mock

from tests.qt_app import qt_app

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from btd6_overlay.data import BUNDLED_DATA_DIR, discover_round_sets  # noqa: E402
from btd6_overlay.hotkeys import parse_hotkey  # noqa: E402
from btd6_overlay.overlay import OverlayWindow  # noqa: E402
from btd6_overlay.settings import DEFAULT_HOTKEYS, Settings  # noqa: E402


class OverlayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt_app()
        cls.sets, errors = discover_round_sets([BUNDLED_DATA_DIR])
        assert not errors, errors

    def setUp(self):
        self.saved = []
        self.settings = Settings(current_round=10)
        self.w = OverlayWindow(self.sets, self.settings, save=lambda s: self.saved.append(s.current_round))
        self.w.tray_available = True  # so hiding and click-through are allowed

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()

    def visible_upcoming(self):
        return [c.round.number for c in self.w.upcoming_cards if not c.isHidden()]

    def test_shows_current_and_upcoming(self):
        self.assertEqual(self.w.current_card.round.number, 10)
        self.assertEqual(self.visible_upcoming(), [11, 12, 13, 14, 15])
        self.w.set_upcoming(10)
        self.assertEqual(self.visible_upcoming(), list(range(11, 21)))
        self.w.set_upcoming(99)
        self.assertEqual(self.settings.upcoming, 10)
        self.w.set_upcoming(1)
        self.assertEqual(self.settings.upcoming, 5)
        self.assertTrue(self.w.end_label.isHidden())

    def test_end_of_round_set(self):
        self.w.set_round(138)
        self.assertEqual(self.visible_upcoming(), [139, 140])
        self.assertFalse(self.w.end_label.isHidden())
        self.assertIn("140", self.w.end_label.text())
        self.w.step(50)
        self.assertEqual(self.w.current_round, 140)
        self.assertEqual(self.visible_upcoming(), [])
        self.assertTrue(self.w.next_label.isHidden())
        self.assertFalse(self.w.next_btn.isEnabled())
        self.w.step(-500)
        self.assertEqual(self.w.current_round, 1)
        self.assertFalse(self.w.prev_btn.isEnabled())

    def test_keyboard_navigation(self):
        QTest.keyClick(self.w, Qt.Key.Key_Right)
        self.assertEqual(self.w.current_round, 11)
        QTest.keyClick(self.w, Qt.Key.Key_Left)
        QTest.keyClick(self.w, Qt.Key.Key_Left)
        self.assertEqual(self.w.current_round, 9)
        QTest.keyClick(self.w, Qt.Key.Key_PageDown)
        self.assertEqual(self.w.current_round, 19)
        QTest.keyClick(self.w, Qt.Key.Key_End)
        self.assertEqual(self.w.current_round, 140)
        QTest.keyClick(self.w, Qt.Key.Key_Home)
        self.assertEqual(self.w.current_round, 1)
        QTest.keyClick(self.w, Qt.Key.Key_Plus)
        self.assertEqual(self.settings.upcoming, 6)
        QTest.keyClick(self.w, Qt.Key.Key_BracketLeft)
        self.assertAlmostEqual(self.settings.opacity, 0.87)
        QTest.keyClick(self.w, Qt.Key.Key_S)
        self.assertEqual(self.settings.round_set, "abr")
        self.assertEqual(self.w.current_round, 1)

    def test_typing_a_round_number(self):
        self.w.show()
        QTest.keyClick(self.w, Qt.Key.Key_6)  # starts entry in the round box
        QTest.keyClick(self.w.round_box, Qt.Key.Key_3)
        self.assertEqual(self.w.current_round, 10)  # nothing applied before Enter
        QTest.keyClick(self.w.round_box, Qt.Key.Key_Return)
        self.assertEqual(self.w.current_round, 63)
        self.assertEqual(self.w.current_card.round.number, 63)

        self.w.begin_round_entry("7")
        QTest.keyClick(self.w.round_box, Qt.Key.Key_Escape)
        self.assertEqual(self.w.current_round, 63)
        self.assertEqual(self.w.round_box.text(), "63")

    def test_mouse_wheel(self):
        def wheel(dy, mods=Qt.KeyboardModifier.NoModifier):
            ev = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0), QPoint(0, dy),
                             Qt.MouseButton.NoButton, mods, Qt.ScrollPhase.NoScrollPhase, False)
            self.w.wheelEvent(ev)

        wheel(-120)
        self.assertEqual(self.w.current_round, 11)
        wheel(240)
        self.assertEqual(self.w.current_round, 9)
        wheel(60)
        wheel(60)  # two half-steps from a touchpad make one step
        self.assertEqual(self.w.current_round, 8)
        wheel(-120, Qt.KeyboardModifier.ControlModifier)
        self.assertAlmostEqual(self.settings.opacity, 0.87)

    def test_double_click_upcoming_makes_it_current(self):
        card = self.w.upcoming_cards[2]
        QTest.mouseDClick(card, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
        self.assertEqual(self.w.current_round, 13)

    def test_round_set_switch_keeps_round(self):
        self.w.set_round(77)
        self.w.set_round_set("abr")
        self.assertEqual(self.w.current_card.round.number, 77)
        self.assertEqual(self.w.current_card.round, self.sets[1].get(77))
        self.w.set_round_set("does-not-exist")
        self.assertEqual(self.settings.round_set, "abr")

    def test_hotkey_actions(self):
        self.w.hide()
        self.w.handle_action("next_round")
        self.assertEqual(self.w.current_round, 11)
        self.assertTrue(self.w.isVisible())  # navigating brings it back
        self.w.handle_action("forward_10")
        self.w.handle_action("back_10")
        self.w.handle_action("previous_round")
        self.assertEqual(self.w.current_round, 10)
        self.w.handle_action("toggle_visibility")
        self.assertFalse(self.w.isVisible())
        self.w.handle_action("toggle_visibility")
        self.assertTrue(self.w.isVisible())

    def test_click_through(self):
        self.w.show()
        self.w.handle_action("toggle_click_through")
        self.assertTrue(self.settings.click_through)
        self.assertTrue(self.w.windowFlags() & Qt.WindowType.WindowTransparentForInput)
        self.assertTrue(self.w.isVisible())
        self.assertFalse(self.w.lock_label.isHidden())
        self.w.handle_action("toggle_click_through")
        self.assertFalse(self.w.windowFlags() & Qt.WindowType.WindowTransparentForInput)
        self.assertTrue(self.w.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(self.w.windowFlags() & Qt.WindowType.FramelessWindowHint)

    def test_no_way_back_refuses_to_hide_or_lock(self):
        self.w.tray_available = False
        self.w.hotkeys_registered = set()
        self.w.show()
        with mock.patch("btd6_overlay.overlay.QMessageBox.information") as info:
            self.w.hide_overlay()
            self.w.set_click_through(True)
        self.assertEqual(info.call_count, 2)
        self.assertTrue(self.w.isVisible())
        self.assertFalse(self.settings.click_through)
        self.w.hotkeys_registered = {"toggle_visibility"}
        self.w.hide_overlay()
        self.assertFalse(self.w.isVisible())

    def test_window_is_frameless_on_top_tool(self):
        flags = self.w.windowFlags()
        for flag in (Qt.WindowType.FramelessWindowHint, Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.Tool):
            self.assertTrue(flags & flag)
        self.assertTrue(self.w.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))

    def test_settings_are_saved(self):
        self.w.set_round(42)
        self.w.flush_settings()
        self.assertEqual(self.saved[-1], 42)

    def test_scale_resizes(self):
        self.w.adjustSize()
        width = self.w.width()
        self.w.set_scale(1.4)
        self.w.adjustSize()
        self.assertGreater(self.w.width(), width)
        self.w.set_scale(9)
        self.assertEqual(self.settings.scale, 1.6)

    def test_menu_and_help_build(self):
        menu = self.w.build_menu()
        titles = [a.text() for a in menu.actions()]
        self.assertIn("Round set", titles)
        self.assertIn("Upcoming rounds", titles)
        self.assertIn("Quit", titles)
        html = self.w.help_html()
        self.assertIn("CC BY-NC-SA 4.0", html)
        self.assertIn(DEFAULT_HOTKEYS["next_round"], html)

    def test_tooltips(self):
        from btd6_overlay.widgets import round_tooltip, stack_tooltip

        rnd = self.sets[0].get(63)
        self.assertIn("14,413", round_tooltip(rnd))
        tip = stack_tooltip(rnd.stacks[1], rnd)
        self.assertIn("122 × Ceramic", tip)
        self.assertEqual(tip.count(" at ") + tip.count(" over "), 3)


class HotkeyParseTest(unittest.TestCase):
    def test_defaults_parse(self):
        qt_app()
        for action, seq in DEFAULT_HOTKEYS.items():
            with self.subTest(action=action):
                mods, vk = parse_hotkey(seq)
                self.assertTrue(mods & 0x3)  # Ctrl and Alt
                self.assertGreater(vk, 0)

    def test_rejects_bare_keys(self):
        qt_app()
        for bad in ("PgDown", "Shift+A", "", "Ctrl+Alt+PgUp, Ctrl+X"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_hotkey(bad)


@unittest.skipUnless(sys.platform == "win32", "global hotkeys are Windows-only")
class GlobalHotkeyTest(unittest.TestCase):
    def test_wm_hotkey_dispatch(self):
        import ctypes

        from PySide6.QtCore import QTimer

        from btd6_overlay.hotkeys import WM_HOTKEY, GlobalHotkeys

        app = qt_app()
        hk = GlobalHotkeys()
        # An unusual combination, so the test does not clash with programs already running.
        errors = hk.register_all({"next_round": "Ctrl+Alt+Shift+F24", "back_10": "nonsense+key"})
        self.assertIn("back_10", errors)
        if "next_round" in errors:
            hk.close()
            self.skipTest(errors["next_round"])
        got = []
        hk.activated.connect(got.append)
        user32 = ctypes.WinDLL("user32")
        thread = ctypes.WinDLL("kernel32").GetCurrentThreadId()

        def post():  # what Windows sends when the combination is pressed
            user32.PostThreadMessageW(thread, WM_HOTKEY, hk.registered["next_round"], 0)
            user32.PostThreadMessageW(thread, WM_HOTKEY, 9999, 0)

        QTimer.singleShot(20, post)
        QTimer.singleShot(250, app.quit)
        app.exec()
        hk.close()
        self.assertEqual(got, ["next_round"])
        self.assertEqual(hk.registered, {})


if __name__ == "__main__":
    unittest.main()
