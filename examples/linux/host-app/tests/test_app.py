import importlib.util
import unittest
from pathlib import Path

APP_PATH = Path(__file__).resolve().parents[1] / "src" / "app.py"
APP_MODULE = importlib.util.spec_from_file_location("antness_linux_reference", APP_PATH)
assert APP_MODULE is not None and APP_MODULE.loader is not None
APP = importlib.util.module_from_spec(APP_MODULE)
APP_MODULE.loader.exec_module(APP)


class ApplicationTests(unittest.TestCase):
    def test_describe(self) -> None:
        self.assertEqual(APP.describe(), "Antness Linux host reference")
