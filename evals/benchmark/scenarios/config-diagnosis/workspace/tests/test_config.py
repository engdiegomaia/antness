import unittest

from app.config import load


class ConfigTest(unittest.TestCase):
    def test_gateway_uart(self) -> None:
        self.assertEqual(load(), {"device": "/dev/ttymxc1", "baudrate": 115200, "parity": "none"})


if __name__ == "__main__":
    unittest.main()
