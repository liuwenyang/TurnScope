"""Offline-first command line. Hardware access only happens in capture mode."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import time

from .core import analyze, csv_rows, binary_rows
from .demo import generate
from .protocols import CHECKS, describe


def logic2_capture(out, rate, seconds, trigger):
    """Use the optional official API. Start and close only our own capture."""
    try:
        from saleae import automation as api
    except ImportError as exc:
        raise ValueError("Install TurnScope with the logic2 extra first") from exc
    if (out / "digital.csv").exists():
        raise ValueError("Use a fresh output directory for Logic 2")
    try:
        with api.Manager.connect(address="127.0.0.1", port=10430) as manager:
            devices = manager.get_devices(include_simulation_devices=False)
            if len(devices) != 1 or devices[0].is_simulation:
                raise ValueError("Connect exactly one physical analyzer")
            config = api.LogicDeviceConfiguration(
                enabled_digital_channels=[0, 1, 2], digital_sample_rate=rate)
            timed = api.TimedCaptureMode(duration_seconds=seconds)
            cap = manager.start_capture(
                device_id=devices[0].device_id, device_configuration=config,
                capture_configuration=api.CaptureConfiguration(capture_mode=timed))
            try:
                if trigger:
                    time.sleep(.6)
                    subprocess.run(trigger, check=True, timeout=seconds + 10)
                cap.wait()
                cap.export_raw_data_csv(directory=str(out.resolve()), digital_channels=[0, 1, 2])
            finally:
                cap.close()
    except Exception as exc:
        raise ValueError(f"Logic 2 capture failed: {exc}") from exc


def capture(path, rate, seconds, driver, trigger):
    command = ["sigrok-cli", "-d", driver, "-c", f"samplerate={rate}",
               "--samples", str(round(seconds * rate)), "-O", "binary"]
    with path.open("xb") as stream, subprocess.Popen(command, stdout=stream) as proc:
        try:
            if trigger:
                # A fixed delay is not a hardware trigger or a readiness signal.
                time.sleep(.6)
                if proc.poll() is not None:
                    raise ValueError("Capture exited before trigger")
                subprocess.run(trigger, check=True, timeout=seconds + 10)
            if proc.wait(timeout=seconds + 15):
                raise ValueError("sigrok-cli failed")
        finally:
            if proc.poll() is None:
                proc.kill()
    if path.stat().st_size < round(seconds * rate):
        raise ValueError("Short capture; verify driver, rate and channel width")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Analyze half-duplex UART 8N1 at TX/RX/EN.")
    parser.add_argument("source", help="demo, capture (sigrok), logic2, or a CSV / .bin path")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--rate", type=int, default=12000000, help="binary/capture samples per second")
    parser.add_argument("--channels", default="0,1,2", help="TX,RX,EN indices excluding CSV time")
    parser.add_argument("--seconds", type=float, default=3)
    parser.add_argument("--driver", default="fx2lafw")
    parser.add_argument("--protocol", choices=CHECKS)
    parser.add_argument("--min-margin", type=float, default=0, help="minimum RX margin in us")
    parser.add_argument("--out", type=Path, default=Path("captures/latest"))
    parser.add_argument("--strict", action="store_true", help="return 2 for flagged exchanges")
    parser.add_argument("--trigger", nargs=argparse.REMAINDER,
                        help="capture only: explicit test command and arguments; must come last")
    args = parser.parse_args(argv)
    try:
        channels = tuple(map(int, args.channels.split(",")))
        if len(channels) != 3 or len(set(channels)) != 3 or min(channels) < 0:
            raise ValueError("Choose three distinct nonnegative channels")
        live = args.source in ("capture", "logic2")
        if args.trigger is not None and (not args.trigger or not live or args.seconds <= .6):
            raise ValueError("--trigger requires live capture longer than 0.6 s and a command")
        if args.baud <= 0 or not math.isfinite(args.min_margin) or args.min_margin < 0:
            raise ValueError("Invalid baud or margin")
        protocol = args.protocol or ("demo" if args.source == "demo" else "uart")
        out = args.out
        path = Path(args.source)
        binary = args.source == "capture" or path.suffix.lower() == ".bin"
        if (binary or live) and (max(channels) > 7 or args.rate < 4 * args.baud):
            raise ValueError("Binary input needs bits 0..7 and at least 4 samples per bit")
        if live and not (0 < args.seconds <= 60 and
                                              args.seconds * args.rate <= 128000000):
            raise ValueError("Limit each capture to 60 seconds and 128 million samples")
        out.mkdir(parents=True, exist_ok=True)
        if args.source == "demo":
            if channels != (0, 1, 2):
                raise ValueError("Demo channels are fixed")
            path = out / "synthetic.csv"
            with path.open("w", newline="", encoding="utf8") as stream:
                writer = csv.writer(stream)
                writer.writerow(["Time [s]", "TX", "RX", "EN"])
                writer.writerows(generate(args.baud))
        elif args.source == "logic2":
            if max(channels) > 2:
                raise ValueError("Logic 2 live capture uses only D0, D1, D2")
            path = out / "digital.csv"
            logic2_capture(out, args.rate, args.seconds, args.trigger)
        elif args.source == "capture":
            path = out / "capture.bin"
            capture(path, args.rate, args.seconds, args.driver, args.trigger)
        rows = (binary_rows(path, args.rate, channels) if binary else
                csv_rows(path, tuple(c + 1 for c in channels)))
        report = analyze(rows, args.baud, CHECKS[protocol], args.min_margin)
        report.update(protocol=protocol, synthetic=args.source == "demo")
        for case in report["cases"]:
            case["description"] = describe(protocol, bytes.fromhex(case["tx"]))
        text = json.dumps(report, ensure_ascii=True, allow_nan=False)
        template = Path(__file__).with_name("report.html").read_text(encoding="utf8")
        html = template.replace("/*REPORT_DATA*/", text.replace("<", r"\u003c"))
        (out / "report.json").write_text(text + "\n", encoding="utf8")
        (out / "report.html").write_text(html, encoding="utf8")
        cases = report["cases"]
        errors = sum(bool(c["issues"]) for c in cases)
        print(f"{len(cases)} exchanges | {errors} flagged | {out.resolve() / 'report.html'}")
        return 2 if errors and args.strict else 0
    except (OSError, ValueError, subprocess.SubprocessError, csv.Error) as exc:
        print(f"turnscope: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
