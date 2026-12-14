# TurnScope

A local, dependency-free Python 3.10+ UART decoder and timing report for half-duplex RS-485. [Chinese guide and screenshot](../README.md) · [MIT license](../LICENSE)

## Try it

```sh
git clone https://github.com/liuwenyang/TurnScope.git
cd TurnScope
python -m turnscope demo
python -m unittest discover -s tests -v
```

Open `captures/latest/report.html` locally. Select **Flagged** and switch between **Turnaround** and **Full frame**. The synthetic example includes eight exchanges. Number 3 drops a header byte, number 6 has an incorrect XOR. The first visible RX edge can make the margin look good even when a byte is missing.

## Record and analyze

Connect only compatible logic-level inputs on the same ground domain. Never probe differential A/B wires or power rails with ordinary logic inputs. D0 is TX/DI, D1 RX/RO and D2 active-high EN/DE. Start and finish with EN low. Capture an entire exchange at preferably 10 or more samples per bit.

```sh
python -m turnscope trace.csv --baud 460800 --channels 0,1,2 --out captures/bench
python -m turnscope trace.csv --baud 115200 --protocol modbus --strict --min-margin 15 --out captures/check
python -m turnscope capture --driver fx2lafw --rate 12000000 --seconds 3 --baud 460800 --out captures/live
python -m turnscope captures/live/capture.bin --rate 12000000 --baud 460800 --out captures/replay
```

CSV uses seconds in column one, followed by 0/1 channel states. Header starting with Time is optional. Channel indices exclude time and start at 0. Export raw digital transitions, not decoded bytes. Binary uses one byte per sample with D0 in bit 0. Live capture needs [sigrok-cli](https://sigrok.org/wiki/Sigrok-cli) on PATH and a supported device. Use a fresh output folder per run.

Optional [Logic 2 automation](https://saleae.github.io/logic2-automation/) requires compatible authorized hardware, one connected device and the local server on port 10430. Install with `python -m pip install ".[logic2]"` and run `python -m turnscope logic2 --baud 460800 --out captures/logic`. This project does not distribute third-party software, drivers or firmware.

Neither capture mode sends test commands by default. Run your own bench script during recording or append `--trigger python my_bench_test.py` as the last option. This explicitly executes your trusted local program once after a fixed 0.6 s delay. It cannot guarantee hardware readiness. Check device safety first.

## Reading results

- Non-inverted UART 8N1, LSB first. Each EN pulse encloses a request. RX is decoded only after release until the next pulse or capture end.
- EN delay in microseconds measures release relative to the last TX start plus ten bit periods. RX margin measures time from release to the first visible RX start. Both depend on sample resolution and configured baud.
- UART mode cannot guarantee packet completeness. Modbus RTU mode checks unicast length bounds, CRC, unit, function and exception responses. It does not validate all PDUs or silent intervals. Extend [protocols.py](../turnscope/protocols.py) with your own validators.
- JSON and HTML contain captured bytes and transitions. Keep private traces out of public issues. Use synthetic reproductions.
- Use a clean output directory in CI. A successful analysis returns 0, runtime errors return 1 and flagged exchanges with `--strict` return 2. Argument errors can also return 2. Check for the generated JSON file.
- Automated tests cover synthetic replay and mocked automation. Validate actual hardware separately.
