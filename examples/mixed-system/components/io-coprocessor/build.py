"""Produce a deterministic stand-in firmware image: a header plus the handler source."""
import hashlib
import pathlib

source = pathlib.Path(__file__).parent
payload = (source / "firmware.py").read_bytes()
image = b"ANTFW1" + len(payload).to_bytes(4, "big") + hashlib.sha256(payload).digest() + payload
(source / "build").mkdir(exist_ok=True)
(source / "build" / "io-coprocessor.bin").write_bytes(image)
print(f"built build/io-coprocessor.bin ({len(image)} bytes)")
