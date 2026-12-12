import unittest

from protocol import decode, encode
from runtime import HIGH, LOW, scan


class RuntimeTest(unittest.TestCase):
    def test_hysteresis(self) -> None:
        self.assertTrue(scan(LOW - 1, False))
        self.assertFalse(scan(HIGH + 1, True))
        self.assertTrue(scan((LOW + HIGH) // 2, True))

    def test_frame_round_trip(self) -> None:
        self.assertEqual(decode(encode(0x10, 513)), (0x10, 513))
        with self.assertRaises(ValueError):
            decode(b"\x02\x10\x02\x01\x00")


if __name__ == "__main__":
    unittest.main()
