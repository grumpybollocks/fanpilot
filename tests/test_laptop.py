# SPDX-License-Identifier: GPL-3.0-or-later
"""Laptops: the laptop's own controller runs the fans and FanPilot only reads. Real report, 2026-11-29:
Lenovo V15 G4 IRU (83A1, DMI chassis type 10 = Notebook), no fan chip in hwmon. Before this fix the self-test
said FAIL "fan chip not found" and every hint told the user to run sensors-detect."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qt import needs_qt  # noqa: E402

import boards  # noqa: E402
from fanpilot import report  # noqa: E402
from fanpilot.hw import discover  # noqa: E402
from test_universal import REPORTS, Machine  # noqa: E402

USER = 1000


def lenovo():
    with open(os.path.join(REPORTS, "lenovo-v15-g4-iru-laptop.json")) as f:
        return json.load(f)


def asus_laptop():
    """The read-only ASUS board, but in a laptop: the ASUS 'modprobe nct6775' desktop hint must not appear."""
    r = boards.readonly_board()
    r["dmi"] = dict(r["dmi"], chassis_type="10")
    return r


class LenovoLaptop(Machine):
    def setUp(self):
        self.load(lenovo())

    def test_detected_as_laptop(self):
        hw = discover(self.m.root)
        self.assertTrue(hw.laptop)
        self.assertEqual(hw.board_chips, [])
        self.assertEqual(hw.fans, {})

    def test_one_laptop_hint_and_no_desktop_advice(self):
        hints = self.daemon().status()["diagnosis"]
        self.assertEqual(len(hints), 1, hints)
        self.assertIn("laptop", hints[0])
        self.assertNotIn("sensors-detect", hints[0])

    def test_status_says_laptop(self):
        self.assertIs(self.daemon().status()["laptop"], True)

    def test_start_message_is_not_a_warning(self):
        d = self.daemon()
        d.stop_event.set()                          # start messages only: the control loop never runs
        d.run()
        msgs = [(e["level"], e["msg"]) for e in d.events]
        self.assertFalse(any(lvl == "warn" and "fan chip" in m for lvl, m in msgs), msgs)
        self.assertTrue(any("laptop" in m for _lvl, m in msgs), msgs)

    def test_selftest_skips_the_chip_check(self):
        d = self.daemon({"allowed_uids": [USER]})
        self.assertTrue(d.handle({"cmd": "selftest"}, USER)["ok"])
        for _ in range(60):
            self.ticks(d)
            if d.selftest.state != "running":
                break
        t = d.selftest
        self.assertEqual(t.state, "done", t.results)
        chip = next(r for r in t.results if r["name"] == "Motherboard fan chip")
        self.assertIsNone(chip["ok"], chip)
        self.assertIn("laptop", chip["detail"])
        self.assertEqual(t.failed, 0, t.results)

    def test_report_carries_the_chassis_type(self):
        self.assertEqual(report.build(self.m.root)["dmi"].get("chassis_type"), "10")


class AsusLaptop(Machine):
    def setUp(self):
        self.load(asus_laptop())

    def test_no_desktop_driver_advice(self):
        hints = self.daemon().status()["diagnosis"]
        self.assertFalse(any("modprobe" in h or "sensors-detect" in h for h in hints), hints)
        self.assertTrue(any("laptop" in h for h in hints), hints)


class DesktopWithoutChipUnchanged(Machine):
    """The same read-only board as a desktop (chassis type 3) keeps today's advice and FAIL."""
    def setUp(self):
        r = boards.readonly_board()
        r["dmi"] = dict(r["dmi"], chassis_type="3")
        self.load(r)

    def test_desktop_advice_kept(self):
        d = self.daemon()
        self.assertFalse(d.hw.laptop)
        self.assertIs(d.status()["laptop"], False)
        hints = d.status()["diagnosis"]
        self.assertTrue(any("sensors-detect" in h for h in hints), hints)
        self.assertFalse(any("laptop" in h for h in hints), hints)

    def test_unknown_chassis_is_not_a_laptop(self):
        os.remove(os.path.join(self.m.root, "sys/class/dmi/id/chassis_type"))
        self.assertFalse(discover(self.m.root).laptop)


class CtlStatusLine(Machine):
    """`fanpilotctl status` first line, through a running service. Both halves of one merge (1.0.2 + sensor names,
    2026-11-30) meet on this line: the laptop wording (1.0.2) and asking without the Sensors list (readings=False)."""
    def run_ctl(self, report_):
        import io
        import threading
        import time
        from contextlib import redirect_stdout
        from fanpilot import ctl
        self.load(report_)
        d = self.daemon({"allowed_uids": [os.getuid()]})
        asked = []
        real = d.status
        d.status = lambda readings=True: (asked.append(readings), real(readings))[1]
        t = threading.Thread(target=d.run, daemon=True)
        t.start()
        self.addCleanup(lambda: (d.stop_event.set(), t.join(5)))
        sock = os.path.join(self.run_dir, "s.sock")
        for _ in range(100):
            if os.path.exists(sock):
                break
            time.sleep(0.05)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ctl.main(["--socket", sock, "status"]), 0)
        return out.getvalue().splitlines()[0], asked

    def test_laptop(self):
        line, asked = self.run_ctl(lenovo())
        self.assertIn("board chip: none (laptop)", line)
        self.assertEqual(asked, [False])            # status alone does not build the Sensors view list

    def test_desktop_without_chip(self):
        r = boards.readonly_board()
        r["dmi"] = dict(r["dmi"], chassis_type="3")
        line, _ = self.run_ctl(r)
        self.assertIn("board chip: not found", line)


@needs_qt
class LaptopBanner(Machine):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.load(lenovo())

    def test_banner_says_laptop(self):
        from fanpilot.gui import MainWindow
        d = self.daemon({"allowed_uids": [os.getuid()]})
        w = MainWindow.__new__(MainWindow)
        from PySide6.QtWidgets import QLabel
        w.banner = QLabel()
        w.status = d.status()
        w.writable = True
        try:
            w._update_banner()
            text = w.banner.text()
            self.assertIn("laptop", text)
            self.assertNotIn("No supported fan chip driver", text)
        finally:
            w.banner.deleteLater()

    def test_empty_fan_editor_has_no_blank_choice(self):
        """With no fan to load, the first mode button showed no text at all (its label was only set by load())."""
        from fanpilot.gui import FanEditor
        e = FanEditor()
        try:
            self.assertEqual([rb.text() for rb in (e.rb_auto, e.rb_fixed, e.rb_curve)],
                             ["Automatic", "Fixed speed", "Temperature curve"])
        finally:
            e.deleteLater()


if __name__ == "__main__":
    unittest.main()
