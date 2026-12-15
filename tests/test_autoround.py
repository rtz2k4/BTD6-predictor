"""Automatic round reading: text parsing, voting, the stability filter, the tracker and real Windows OCR."""

import sys
import time
import unittest
from unittest import mock

from tests.qt_app import qt_app

from PySide6.QtCore import QPointF, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from btd6_overlay.autoround import (  # noqa: E402
    AutoRoundTracker,
    ReadingFilter,
    RoundReader,
    parse_round,
    prepare_for_ocr,
    text_mask,
)


def wait_until(condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        QTest.qWait(20)
    return condition()


def counter_image(text: str, size: int = 26, font: str = "Segoe UI Black", seed: int = 0) -> QImage:
    """A BTD6-like round counter: white digits with a dark outline on a busy background."""
    width, height = 40 + int(size * 0.62 * len(text)), int(size * 1.9)
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, width, height)
    g.setColorAt(0, QColor("#5d8f3a"))
    g.setColorAt(1, QColor("#c8a56a"))
    p.fillRect(img.rect(), g)
    for i in range(20):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor((37 * i + seed * 11) % 256, (91 * i) % 256, (53 * i + seed) % 256))
        p.drawEllipse(QPointF((i * 29 + seed * 7) % width, (i * 13) % height), 3 + i % 5, 3 + i % 4)
    f = QFont(font)
    f.setPixelSize(size)
    f.setBold(True)
    path = QPainterPath()
    path.addText(QPointF(8, height * 0.72), f, text)
    p.setPen(QPen(QColor("#111"), max(3, size // 6), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    p.fillPath(path, QColor("#ffffff"))
    p.end()
    return img


class ParseRoundTest(unittest.TestCase):
    def test_readings(self):
        cases = {
            "Round 63/100": 63, "63/100": 63, "Round 63": 63, "63": 63, "Found'63/100": 63, "*59/100": 59,
            "Round 6O/100": 60,  # letter O inside a number
            "7140": 7, "Round 6140": 6, "11140": 11, "Round 621100": 62, "411100": 41,  # slash read as "1"
            "10 40": 10,  # slash lost
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_round(text), expected)

    def test_ambiguous_or_impossible_gives_none(self):
        for text in ("", "Round", "63moo", "Round 1281140", "Round 24240", "abc 12 def 34", "Round 0/40",
                     "Round 2524/40", "7-17100", "1234", "Settings"):
            with self.subTest(text=text):
                self.assertIsNone(parse_round(text))


class ReadingFilterTest(unittest.TestCase):
    def test_next_round_needs_two_reads(self):
        f = ReadingFilter()
        self.assertIsNone(f.feed(5))
        self.assertEqual(f.feed(5), 5)
        self.assertIsNone(f.feed(5))  # unchanged: nothing to report
        self.assertIsNone(f.feed(6))
        self.assertEqual(f.feed(6), 6)

    def test_jumps_need_four_reads(self):
        f = ReadingFilter()
        f.feed(40), f.feed(40)
        for _ in range(3):
            self.assertIsNone(f.feed(4))  # a misread "4" for 40 ...
        self.assertEqual(f.feed(4), 4)  # ... only wins if it persists
        self.assertEqual(f.accepted, 4)

    def test_single_misread_is_ignored(self):
        f = ReadingFilter()
        f.feed(20), f.feed(20)
        for value in (20, 28, 20, 21, 21):
            result = f.feed(value)
        self.assertEqual(result, 21)
        self.assertEqual(f.accepted, 21)

    def test_unreadable_frames_do_not_reset(self):
        f = ReadingFilter()
        self.assertIsNone(f.feed(9))
        self.assertIsNone(f.feed(None))
        self.assertEqual(f.feed(9), 9)


class ReaderTest(unittest.TestCase):
    def test_mask_turns_bright_text_black(self):
        qt_app()
        img = QImage(20, 10, QImage.Format.Format_RGB32)
        img.fill(QColor("#336633"))
        for x in range(5, 10):
            img.setPixelColor(x, 4, QColor("#ffffff"))
        mask = text_mask(img, "min", 185)
        self.assertEqual(mask.format(), QImage.Format.Format_Grayscale8)
        self.assertEqual(mask.pixelColor(6, 4).red(), 0)
        self.assertEqual(mask.pixelColor(1, 1).red(), 255)
        luma = text_mask(img, "luma", 200)
        self.assertEqual(luma.pixelColor(6, 4).red(), 0)
        page = prepare_for_ocr(img, "min", 185, 72)
        self.assertGreaterEqual(page.height(), 72)

    def test_voting(self):
        qt_app()
        img = counter_image("Round 7/40")

        def reader_for(*texts):
            queue = list(texts)
            return RoundReader(lambda _img: queue.pop(0) if queue else "")

        value, texts = reader_for("Round 7/40", "7140", "", "Round 1/40").read(img)
        self.assertEqual(value, 7)
        self.assertEqual(len(texts), 4)  # agreed on the first pass
        value, _ = reader_for("7/40", "1/40", "", "").read(img)  # 1 vs 1, then nothing more
        self.assertIsNone(value)
        value, texts = reader_for("7/40", "1/40", "", "", "7/40", "", "", "", "").read(img)
        self.assertEqual(value, 7)  # the second pass broke the tie
        self.assertEqual(len(texts), 9)
        self.assertIsNone(RoundReader.agreed(["11/100", "11/100", "71/100", "81/100"]))  # no majority


class FakeReader:
    def __init__(self, values):
        self.values = list(values)
        self.calls = 0

    def read(self, img):
        self.calls += 1
        value = self.values.pop(0) if self.values else None
        return value, [f"read {value}"]


class TrackerTest(unittest.TestCase):
    def setUp(self):
        qt_app()
        self.frame = 0

    def capture(self, rect):
        self.frame += 1
        img = QImage(rect.width(), rect.height(), QImage.Format.Format_RGB32)
        img.fill(QColor(self.frame % 256, 0, 0))  # a different picture every time
        return img

    def make(self, reader, **kw):
        tracker = AutoRoundTracker(reader_factory=lambda: reader, capture=kw.pop("capture", self.capture),
                                   interval_ms=20, **kw)
        self.addCleanup(tracker.close)
        rounds = []
        tracker.round_detected.connect(rounds.append)
        return tracker, rounds

    def test_reports_confirmed_rounds(self):
        reader = FakeReader([12, 12, 12, 13, None, 13, 13])
        tracker, rounds = self.make(reader)
        tracker.start(QRect(0, 0, 60, 20))
        self.assertTrue(wait_until(lambda: rounds == [12, 13]), rounds)
        self.assertEqual(tracker.game_round, 13)
        self.assertTrue(wait_until(lambda: tracker.state == "searching"))  # the fake has run out of numbers
        tracker.stop()
        self.assertEqual(tracker.state, "off")
        self.assertFalse(tracker.running)

    def test_same_picture_is_not_read_twice(self):
        still = QImage(60, 20, QImage.Format.Format_RGB32)
        still.fill(QColor("#123456"))
        reader = FakeReader([30])
        tracker, rounds = self.make(reader, capture=lambda rect: still)
        tracker.start(QRect(0, 0, 60, 20))
        self.assertTrue(wait_until(lambda: rounds == [30]))  # confirmed from the repeated picture
        QTest.qWait(100)
        self.assertEqual(reader.calls, 1)

    def test_paused_while_game_is_not_active(self):
        reader = FakeReader([5] * 50)
        active = {"on": False}
        tracker, rounds = self.make(reader, game_active=lambda: (active["on"], "Paused: browser"))
        tracker.start(QRect(0, 0, 60, 20))
        QTest.qWait(100)
        self.assertEqual((tracker.state, tracker.detail), ("paused", "Paused: browser"))
        self.assertEqual(reader.calls, 0)
        active["on"] = True
        self.assertTrue(wait_until(lambda: rounds == [5]))

    def test_covered_by_overlay(self):
        reader = FakeReader([5] * 50)
        tracker, _ = self.make(reader, covered_by=lambda: QRect(50, 0, 100, 100))
        tracker.start(QRect(0, 0, 60, 20))
        QTest.qWait(60)
        self.assertEqual(tracker.state, "covered")
        self.assertEqual(reader.calls, 0)

    def test_missing_ocr_stops_with_error(self):
        def factory():
            raise ImportError("No module named 'winrt'")

        tracker = AutoRoundTracker(reader_factory=factory, capture=self.capture, interval_ms=20)
        self.addCleanup(tracker.close)
        tracker.start(QRect(0, 0, 60, 20))
        self.assertTrue(wait_until(lambda: tracker.state == "error"))
        self.assertIn("pip install", tracker.detail)
        self.assertFalse(tracker.running)

    def test_probe(self):
        tracker, _ = self.make(FakeReader([77]))
        results = []
        tracker.probe_finished.connect(lambda value, texts: results.append(value))
        tracker.probe(QImage(10, 10, QImage.Format.Format_RGB32))
        self.assertTrue(wait_until(lambda: results == [77]))
        self.assertEqual(tracker.state, "off")  # probing does not start tracking


class OverlayAutoRoundTest(unittest.TestCase):
    def setUp(self):
        qt_app()
        from btd6_overlay.data import BUNDLED_DATA_DIR, discover_round_sets
        from btd6_overlay.overlay import OverlayWindow
        from btd6_overlay.settings import Settings

        sets, _ = discover_round_sets([BUNDLED_DATA_DIR])
        self.settings = Settings(current_round=10, auto_round=True, auto_region=[100, 100, 80, 24])
        self.w = OverlayWindow(sets, self.settings)
        self.addCleanup(self.w.deleteLater)
        self.frame = 0

        def capture(rect):
            self.frame += 1
            img = QImage(rect.width(), rect.height(), QImage.Format.Format_RGB32)
            img.fill(QColor(self.frame % 256, 0, 0))
            return img

        self.game = {"round": 24}  # what the game's counter shows

        class GameReader:
            def read(_, img):
                return self.game["round"], [str(self.game["round"])]

        self.tracker = AutoRoundTracker(reader_factory=GameReader, capture=capture, interval_ms=20)
        self.addCleanup(self.tracker.close)

    def test_follows_the_game_and_allows_browsing(self):
        self.w.attach_auto_round(self.tracker)
        self.assertTrue(self.w.auto_round_on)
        self.assertTrue(wait_until(lambda: self.w.current_round == 24))
        self.w.set_round(60)  # the user looks ahead ...
        QTest.qWait(150)
        self.assertEqual(self.w.current_round, 60)  # ... and is left alone ...
        self.game["round"] = 25
        self.assertTrue(wait_until(lambda: self.w.current_round == 25))  # ... until the game moves on
        self.assertEqual(self.w.auto_label.text(), "AUTO 25")
        self.assertFalse(self.w.auto_label.isHidden())

    def test_toggle_and_menu(self):
        self.w.attach_auto_round(self.tracker)
        self.w.set_auto_round(False)
        self.assertFalse(self.settings.auto_round)
        self.assertTrue(self.w.auto_label.isHidden())
        QTest.keyClick(self.w, Qt.Key.Key_A)
        self.assertTrue(self.w.auto_round_on)
        titles = [a.text() for a in self.w.build_menu().actions()]
        self.assertIn("Automatic round", titles)
        self.assertIn("Automatic round", self.w.help_html())

    def test_without_area_turning_on_asks_for_the_counter(self):
        self.settings.auto_region = None
        self.w.attach_auto_round(self.tracker)
        self.assertFalse(self.settings.auto_round)
        with mock.patch.object(self.w, "mark_round_counter") as mark:
            self.w.set_auto_round(True)
        mark.assert_called_once()
        self.assertFalse(self.w.auto_round_on)

    def test_region_picker(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QGuiApplication

        from btd6_overlay.autoround_ui import RegionPicker

        picker = RegionPicker(QGuiApplication.primaryScreen())
        picked, cancelled = [], []
        picker.picked.connect(picked.append)
        picker.cancelled.connect(lambda: cancelled.append(True))
        picker.show()
        QTest.mouseClick(picker, Qt.MouseButton.LeftButton, pos=QPoint(50, 50))  # a click is not a box
        self.assertEqual(picked, [])
        QTest.mousePress(picker, Qt.MouseButton.LeftButton, pos=QPoint(300, 40))
        QTest.mouseMove(picker, QPoint(200, 70))
        QTest.mouseRelease(picker, Qt.MouseButton.LeftButton, pos=QPoint(200, 70))
        top_left = picker.mapToGlobal(QPoint(200, 40))
        self.assertEqual(picked, [QRect(top_left.x(), top_left.y(), 101, 31)])
        self.assertEqual(cancelled, [])

        other = RegionPicker(QGuiApplication.primaryScreen())
        other.cancelled.connect(lambda: cancelled.append(True))
        other.show()
        QTest.keyClick(other, Qt.Key.Key_Escape)
        self.assertEqual(cancelled, [True])

    def test_marking_the_counter_turns_it_on(self):
        from PySide6.QtWidgets import QDialog

        self.settings.auto_region = None
        self.w.attach_auto_round(self.tracker)
        self.w.show()
        rect = QRect(500, 20, 90, 30)
        with mock.patch("btd6_overlay.overlay.AutoRoundSetupDialog") as dialog_cls:
            dialog_cls.return_value.exec.return_value = QDialog.DialogCode.Accepted
            dialog_cls.return_value.value = 24
            self.w.mark_round_counter()
            self.assertFalse(self.w.isVisible())  # out of the way while marking
            self.w._picker.picked.emit(rect)
            self.w._picker.close()
            self.assertTrue(wait_until(lambda: self.w.auto_round_on))
        self.assertEqual(self.settings.auto_region, [500, 20, 90, 30])
        self.assertTrue(self.settings.auto_round)
        self.assertTrue(self.w.isVisible())
        self.assertEqual(self.w.current_round, 24)
        self.assertFalse(self.w.frameGeometry().intersects(rect))

    def test_overlay_moves_off_the_counter(self):
        self.w.attach_auto_round(self.tracker)
        self.w.move(90, 90)
        self.assertTrue(self.w.frameGeometry().intersects(QRect(*self.settings.auto_region)))
        self.w.move_off_round_counter()
        self.assertFalse(self.w.frameGeometry().intersects(QRect(*self.settings.auto_region)))


def _windows_ocr_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winrt.windows.media.ocr  # noqa: F401
    except ImportError:
        return False
    return True


OCR_SCRIPT = """
import json, sys, threading
from PySide6.QtGui import QGuiApplication
app = QGuiApplication(sys.argv[:1])
from tests.test_autoround import counter_image
from btd6_overlay.autoround import windows_reader
texts = json.loads(sys.argv[1])
images = [counter_image(t, size=(24, 28, 32)[i % 3], seed=i) for i, t in enumerate(texts)]
out = []
def work():  # on a worker thread, as in the app
    reader = windows_reader()
    out.extend(reader.read(img)[0] for img in images)
t = threading.Thread(target=work); t.start(); t.join()
print(json.dumps(out))
"""


@unittest.skipUnless(_windows_ocr_available(), "needs Windows and the winrt OCR packages")
class WindowsOcrTest(unittest.TestCase):
    def test_reads_rendered_counters(self):
        # The offscreen test platform has no fonts, so the counters are drawn and read in a
        # separate process on the normal Windows platform. No window is shown.
        import json
        import os
        import subprocess
        from pathlib import Path

        expected = {"Round 1/40": 1, "Round 24/40": 24, "63/100": 63, "Round 98/100": 98, "Round 140/140": 140}
        env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
        root = Path(__file__).resolve().parent.parent
        proc = subprocess.run([sys.executable, "-c", OCR_SCRIPT, json.dumps(list(expected))], cwd=root, env=env,
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        results = dict(zip(expected, json.loads(proc.stdout.strip().splitlines()[-1])))
        wrong = {t: v for t, v in results.items() if v not in (expected[t], None)}
        self.assertEqual(wrong, {}, "the OCR must never report a wrong round")
        read = sum(1 for t, v in results.items() if v == expected[t])
        self.assertGreaterEqual(read, 4, results)


if __name__ == "__main__":
    unittest.main()
