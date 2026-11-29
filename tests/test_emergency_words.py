# SPDX-License-Identifier: GPL-3.0-or-later
"""Emergency messages name only readings that exist and never claim fans that are not there.

Found 2026-11-29 in the service log of a laptop (Lenovo V15 G4 IRU, no fan FanPilot can control), 13 times in an
hour of load: "WARNING Critical temperature (CPU 91.0 °C, GPU None °C): all board fans 100 %". There is no GPU
sensor ("None") and no fan to speed up, and as a warning every one of them would also pop up from the tray. Now:
the readings that exist; with no controllable fan, an info line that says nothing can be sped up (no pop-up)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qt import needs_qt  # noqa: E402

from sim import FakeMachine, w  # noqa: E402
from test_daemon import Base  # noqa: E402
from test_laptop import lenovo  # noqa: E402
from test_universal import Machine  # noqa: E402


def emergency_events(d):
    return [e for e in d.events if "critical" in e["msg"].lower() or "emergency" in e["msg"].lower()
            or "unreadable" in e["msg"].lower() or "back to normal" in e["msg"].lower()]


class Laptop(Machine):
    def setUp(self):
        self.load(lenovo())
        self.temp = os.path.join(self.chip_dir("coretemp"), "temp1_input")   # CPU package
        os.chmod(self.temp, 0o644)              # the report makes it read-only like the real one; we play the CPU

    def test_hot_cpu_on_a_machine_with_nothing_to_speed_up(self):
        d = self.daemon()
        w(self.temp, "95000\n")
        self.ticks(d, 3)
        ev = emergency_events(d)
        self.assertTrue(ev, d.events)
        self.assertEqual({e["level"] for e in ev}, {"info"}, ev)          # no warning, so no tray pop-up
        text = " ".join(e["msg"] for e in ev)
        self.assertIn("95", text)
        self.assertNotIn("None", text)
        self.assertNotIn("100 %", text)
        w(self.temp, "50000\n")
        self.ticks(d, 3)
        self.assertTrue(any("normal" in e["msg"] for e in emergency_events(d)))

    def test_unreadable_cpu_on_a_machine_with_nothing_to_speed_up(self):
        d = self.daemon()
        self.ticks(d, 2)
        w(self.temp, "garbage\n")
        self.ticks(d, 5)
        ev = [e for e in emergency_events(d) if "unreadable" in e["msg"].lower()]
        self.assertTrue(ev, d.events)
        self.assertNotIn("100 %", ev[-1]["msg"])
        self.assertNotEqual(ev[-1]["level"], "error")

    def test_profile_delete_of_a_built_in_one_says_so(self):
        d = self.daemon({"allowed_uids": [os.getuid()]})
        r = d.handle({"cmd": "delete_profile", "name": "Balanced"}, os.getuid())
        self.assertFalse(r["ok"])
        self.assertIn("built in", r["error"])


class DesktopWithoutGpu(Base):
    def setUp(self):
        super().setUp()
        self.m.cleanup()
        self.m = FakeMachine(with_gpu=False)
        self.cfg_path = os.path.join(self.m.root, "etc/fanpilot/config.json")
        self.run_dir = os.path.join(self.m.root, "run/fanpilot")

    def test_no_gpu_sensor_is_not_named(self):
        d = self.daemon()
        self.m.cpu(95)
        self.ticks(d, 3)
        ev = [e for e in d.events if "ritical" in e["msg"]]
        self.assertTrue(ev, d.events)
        self.assertEqual(ev[0]["level"], "warn")                         # fans really go to 100 %: a warning
        self.assertIn("100 %", ev[0]["msg"])
        self.assertIn("CPU 95", ev[0]["msg"])
        self.assertNotIn("GPU", ev[0]["msg"])


@needs_qt
class LaptopBanner(Machine):
    def setUp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])
        self.load(lenovo())

    def test_critical_banner_does_not_claim_fans(self):
        from PySide6.QtWidgets import QLabel
        from fanpilot.gui import MainWindow
        d = self.daemon()
        temp = os.path.join(self.chip_dir("coretemp"), "temp1_input")
        os.chmod(temp, 0o644)
        w(temp, "95000\n")
        self.ticks(d, 3)
        win = MainWindow.__new__(MainWindow)
        win.banner = QLabel()
        win.status, win.writable = d.status(), True
        self.assertTrue(win.status["critical"])
        try:
            win._update_banner()
            self.assertNotIn("fans are running at full speed", win.banner.text())
            self.assertIn("95", win.banner.text())
        finally:
            win.banner.deleteLater()


if __name__ == "__main__":
    unittest.main()
