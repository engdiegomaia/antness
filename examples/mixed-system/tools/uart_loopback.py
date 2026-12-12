"""Host-side protocol check between the runtime and the coprocessor over an OS pipe.

It exercises both components' frame handling through a real byte stream. It is not a
test of the physical UART, the cable or the target boards.
"""
import os
import pathlib
import sys

root = pathlib.Path(__file__).resolve().parents[1] / "components"
sys.path[:0] = [str(root / "plc-runtime"), str(root / "io-coprocessor")]

from firmware import Coprocessor  # noqa: E402
from protocol import decode, encode  # noqa: E402
from runtime import READ_LEVEL, SET_VALVE  # noqa: E402

mcu = Coprocessor(level=280)
to_mcu_r, to_mcu_w = os.pipe()
for command, value in ((READ_LEVEL, 0), (SET_VALVE, 1), (READ_LEVEL, 0)):
    os.write(to_mcu_w, encode(command, value))
    reply = mcu.handle(os.read(to_mcu_r, 5))
    print(f"sent {command:#04x}={value} -> reply {decode(reply)}")
assert mcu.valve_open, "valve command was not applied"
print("protocol loopback passed (host pipe; physical UART not tested)")
