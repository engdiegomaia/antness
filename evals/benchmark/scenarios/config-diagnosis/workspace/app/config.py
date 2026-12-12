"""Load the UART settings used by the gateway service."""
import configparser
import pathlib

STANDARD_BAUD_RATES = {9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600}
SETTINGS = pathlib.Path(__file__).with_name("settings.ini")


def load(path: pathlib.Path = SETTINGS) -> dict:
    parser = configparser.ConfigParser()
    parser.read(path)
    baudrate = parser.getint("uart", "baudrate")
    if baudrate not in STANDARD_BAUD_RATES:
        raise ValueError(f"unsupported baud rate {baudrate}")
    return {"device": parser.get("uart", "device"), "baudrate": baudrate,
            "parity": parser.get("uart", "parity")}
