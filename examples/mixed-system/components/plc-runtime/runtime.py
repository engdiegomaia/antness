"""Minimal scan-cycle logic: open the inlet valve below the low level, close it above the high level."""
LOW, HIGH = 300, 700
READ_LEVEL, SET_VALVE = 0x10, 0x20


def scan(level: int, valve_open: bool) -> bool:
    if level < LOW:
        return True
    if level > HIGH:
        return False
    return valve_open
