"""Package the runtime as a zip application in build/."""
import pathlib
import zipapp

source = pathlib.Path(__file__).parent
staging = source / "build" / "stage"
staging.mkdir(parents=True, exist_ok=True)
for name in ("protocol.py", "runtime.py"):
    (staging / name).write_text((source / name).read_text())
(staging / "__main__.py").write_text("from runtime import scan\nprint(scan(100, False))\n")
zipapp.create_archive(staging, source / "build" / "plc-runtime.pyz")
print("built build/plc-runtime.pyz")
