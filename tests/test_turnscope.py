import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from turnscope.__main__ import main
from turnscope.core import analyze, binary_rows, csv_rows
from turnscope.demo import generate
from turnscope.protocols import demo_check, describe, modbus_check, modbus_crc


class DecodeTests(unittest.TestCase):
    def test_demo(self):
        for baud in (9600, 115200, 460800):
            cases = analyze(generate(baud), baud, demo_check)["cases"]
            self.assertEqual([c["index"] for c in cases if c["issues"]], [3, 6])
            self.assertEqual(cases[0]["tx"], "A5 01 07 A3")
            self.assertEqual(cases[0]["rx"], "5A 01 1F 44")
            self.assertAlmostEqual(cases[0]["en_us"], 1e6 / baud, places=3)
            self.assertAlmostEqual(cases[0]["margin_us"], 15e6 / baud, places=3)
            self.assertEqual(cases[5]["issues"], ["RX XOR"])

    def test_empty_or_bad_samples(self):
        for rows in ([], [(0, 1, 1, 0), (1, 1, 1, 0)],
                     [(0, 1, 1, 0), (1, 1, 1, 1)],
                     [(1, 1, 1, 0), (0, 1, 1, 0)],
                     [(0, 1, 2, 0)], [(float("nan"), 0, 1, 0)]):
            with self.assertRaises(ValueError):
                analyze(rows, 9600)

    def test_en_falls_mid_character_and_no_response(self):
        rows = [(0, 1, 1, 0), (.001, 1, 1, 1), (.002, 0, 1, 1),
                (.003, 1, 1, 1), (.009, 1, 1, 0), (.02, 1, 1, 0)]
        case = analyze(rows, 1000)["cases"][0]
        self.assertEqual(case["tx"], "FF")
        self.assertEqual(case["en_us"], -3000)
        self.assertEqual(case["issues"], ["no RX", "early EN release"])

    def test_stop_bit_and_margin(self):
        rows = [(0, 1, 1, 0), (.001, 1, 1, 1), (.002, 0, 1, 1),
                (.012, 1, 1, 1), (.013, 1, 1, 0), (.014, 1, 0, 0),
                (.015, 1, 1, 0), (.03, 1, 1, 0)]
        case = analyze(rows, 1000, min_margin=1200)["cases"][0]
        self.assertEqual(case["issues"], ["TX stop-bit", "low margin"])

    def test_modbus(self):
        tx = bytes.fromhex("01 03 00 00 00 0A C5 CD")
        self.assertEqual(modbus_crc(tx), 0)
        self.assertIn("Read holding registers", describe("modbus", tx))
        self.assertIn("count 10", describe("modbus", tx))
        rx = bytes.fromhex("01 03 02 00 2A")
        rx += modbus_crc(rx).to_bytes(2, "little")
        self.assertEqual(modbus_check(tx, rx), [])
        self.assertIn("RX length/CRC", modbus_check(tx, rx[:-1]))

    def test_packed_samples(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "test.bin"
            samples = bytearray()
            rows = list(generate(1000))
            for a, b in zip(rows, rows[1:]):
                v = (a[1] << 4) | (a[2] << 2) | a[3]
                samples.extend(bytes([v]) * round((b[0] - a[0]) * 16000))
            p.write_bytes(samples)
            result = analyze(binary_rows(p, 16000, (4, 2, 0)), 1000, demo_check)
            self.assertEqual(result, analyze(rows, 1000, demo_check))


class CommandTests(unittest.TestCase):
    def test_report_roundtrip(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(main(["demo", "--strict", "--out", root]), 2)
            data = Path(root) / "synthetic.csv"
            self.assertEqual(main([str(data), "--out", root, "--protocol", "demo"]), 0)
            report = json.loads((Path(root) / "report.json").read_text())
            self.assertEqual(len(report["cases"]), 8)
            self.assertNotIn("/*REPORT_DATA*/", (Path(root) / "report.html").read_text("utf8"))
            data.write_text("Time,TX,RX,EN\n0,2,1,0\n")
            with self.assertRaises(ValueError):
                analyze(csv_rows(data), 115200)

    def test_no_offline_trigger(self):
        with patch("subprocess.run") as run:
            self.assertEqual(main(["demo", "--trigger", "unexpected"]), 1)
            run.assert_not_called()

    def test_logic2_api_with_fake_device(self):
        import csv
        saleae = MagicMock()
        manager = saleae.automation.Manager.connect.return_value.__enter__.return_value
        device = MagicMock(is_simulation=False)
        manager.get_devices.return_value = [device]
        cap = manager.start_capture.return_value

        def export(directory, digital_channels):
            with (Path(directory) / "digital.csv").open("w", newline="") as f:
                csv.writer(f).writerows(generate(115200))

        cap.export_raw_data_csv.side_effect = export
        with patch.dict(sys.modules, {"saleae": saleae}), tempfile.TemporaryDirectory() as root:
            self.assertEqual(main(["logic2", "--out", root]), 0)
            cap.wait.assert_called_once()
            cap.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
