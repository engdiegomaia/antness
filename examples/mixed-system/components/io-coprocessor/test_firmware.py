import unittest

from firmware import READ_LEVEL, SET_VALVE, Coprocessor


class FirmwareTest(unittest.TestCase):
    def test_commands(self) -> None:
        mcu = Coprocessor(level=420)
        self.assertEqual(mcu.handle(Coprocessor._frame(READ_LEVEL, 0))[2:4], (420).to_bytes(2, "big"))
        mcu.handle(Coprocessor._frame(SET_VALVE, 1))
        self.assertTrue(mcu.valve_open)

    def test_rejects_bad_checksum(self) -> None:
        self.assertEqual(Coprocessor().handle(b"\x02\x10\x00\x00\x00")[1], 0xEE)


if __name__ == "__main__":
    unittest.main()
