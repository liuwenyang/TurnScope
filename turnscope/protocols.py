"""Optional validators. Only operate on bytes. No serial writes."""
from functools import reduce
from operator import xor


def demo_check(tx, rx):
    """Fictional 4-byte protocol: marker, sequence, value, XOR."""
    errors = []
    for name, data, tag in (("TX", tx, 0xA5), ("RX", rx, 0x5A)):
        if len(data) != 4:
            errors.append(f"{name} length")
        if not data or data[0] != tag:
            errors.append(f"{name} header")
        if data and reduce(xor, data):
            errors.append(f"{name} XOR")
    if len(rx) >= 2 and len(tx) >= 2 and rx[1] != tx[1]:
        errors.append("sequence mismatch")
    return errors


def modbus_crc(data):
    crc = 0xffff
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0xa001 if crc & 1 else 0)
    return crc


def modbus_check(tx, rx):
    """Basic Modbus RTU checks, one unicast request and one response."""
    errors = []
    for name, data in (("TX", tx), ("RX", rx)):
        if not 4 <= len(data) <= 256 or modbus_crc(data):
            errors.append(f"{name} length/CRC")
    if len(rx) >= 2 and len(tx) >= 2:
        if rx[0] != tx[0] or rx[1] & 127 != tx[1]:
            errors.append("address/function mismatch")
        if rx[1] & 128:
            errors.append("Modbus exception")
    return errors


CHECKS = {"uart": None, "demo": demo_check, "modbus": modbus_check}


def describe(protocol, request):
    """Human-readable request labels for the report, never used for validation."""
    if protocol == "demo" and len(request) == 4:
        return f"Demo · sequence {request[1]} · value {request[2]}"
    if protocol == "modbus" and len(request) >= 2:
        names = {1: "Read coils", 2: "Read discrete inputs", 3: "Read holding registers",
                 4: "Read input registers", 5: "Write single coil", 6: "Write single register",
                 15: "Write multiple coils", 16: "Write multiple registers"}
        func = request[1]
        text = f"Unit {request[0]} · 0x{func:02X} {names.get(func, 'Function')}"
        if func in (1, 2, 3, 4) and len(request) == 8:
            text += f" · offset {int.from_bytes(request[2:4], 'big')} · count {int.from_bytes(request[4:6], 'big')}"
        return text
    return "UART · 8N1"
