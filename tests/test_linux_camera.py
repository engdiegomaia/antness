"""DEX-25: read-only camera report (host only, fake executor).

The tool outputs below are representative samples in the documented formats of
v4l2-ctl, media-ctl and gst-inspect-1.0. They are not captures from a real board.
"""

from __future__ import annotations

import json
from pathlib import Path

from antness.application.linux_camera import (
    camera_report,
    parse_formats,
    parse_media_topology,
    parse_video_devices,
)
from antness.application.linux_diagnostics import run_camera_diagnostics
from tests.test_linux_diagnostics import FakeExecutor, _project

VIDEO_DEVICES = """mxc-isi-cap (platform:32e00000.isi):
\t/dev/video0
\t/dev/video1

mxc-isi-m2m (platform:32e00000.isi):
\t/dev/video2
\t/dev/media0
"""
TOPOLOGY = """Media controller API version 6.6.23

Media device information
------------------------
driver          mxc-isi
model           FSL Capture Media Device
bus info        platform:32e00000.isi

Device topology
- entity 1: crossbar (5 pads, 4 links)
            type V4L2 subdev subtype Unknown flags 0
            device node name /dev/v4l-subdev0
\tpad0: Sink
\t\t<- "csis-32e40000.csi":1 [ENABLED,IMMUTABLE]
\tpad2: Source
\t\t-> "mxc_isi.0":0 [ENABLED,IMMUTABLE]

- entity 7: sensor 2-0036 (1 pad, 1 link)
            type V4L2 subdev subtype Sensor flags 0
            device node name /dev/v4l-subdev2
\tpad0: Source
\t\t-> "csis-32e40000.csi":0 []
"""
FORMATS = """ioctl: VIDIOC_ENUM_FMT
\tType: Video Capture Multiplanar

\t[0]: 'YUYV' (YUYV 4:2:2)
\t\tSize: Continuous 1x1 - 4096x4096
\t[1]: 'NV12' (Y/UV 4:2:0)
\t\tSize: Discrete 1920x1080
"""
GST = """coreelements:  queue: Queue
video4linux2:  v4l2src: Video (video4linux2) Source
videoconvertscale:  videoconvert: Colorspace converter
"""
DMESG = "[    2.1] mxc-isi 32e00000.isi: Registered\n[    2.3] ov5640 2-0036: probe ok\n[ 3.0] usb 1-1: new\n"


def test_parsers_extract_structure() -> None:
    devices = parse_video_devices(VIDEO_DEVICES)
    topology = parse_media_topology(TOPOLOGY)
    formats = parse_formats(FORMATS)

    assert devices[0] == {"name": "mxc-isi-cap", "bus": "platform:32e00000.isi",
                          "nodes": ["/dev/video0", "/dev/video1"]}
    assert topology["device"]["driver"] == "mxc-isi"
    sensor = topology["entities"][1]
    assert sensor["type"] == "V4L2 subdev subtype Sensor"
    assert sensor["links"] == [{"pad": "pad0", "direction": "source", "remote": "csis-32e40000.csi",
                                "remote_pad": 0, "flags": []}]
    assert [f["fourcc"] for f in formats] == ["YUYV", "NV12"]
    assert formats[1]["sizes"] == ["discrete 1920x1080"]


def test_report_separates_stages_and_never_claims_streaming() -> None:
    results = [{"diagnostic": n, "status": "ok"} for n in
               ("video_devices", "media0_topology", "video0_formats", "kernel_log",
                "peripherals_i2c", "gstreamer_elements")]
    raw = {"video_devices": VIDEO_DEVICES, "media0_topology": TOPOLOGY, "video0_formats": FORMATS,
           "kernel_log": DMESG, "peripherals_i2c": "2-0036\n", "gstreamer_elements": GST}

    report = camera_report(results, raw)

    stages = report["stages"]
    assert stages["sensor_discovery"]["status"] == "observed"
    assert len(stages["sensor_discovery"]["evidence"]["kernel_log_lines"]) == 2
    assert stages["media_graph"]["disabled_links"] == ["sensor 2-0036 pad0 source csis-32e40000.csi"]
    assert stages["format_negotiation"]["status"] == "enumerated"
    assert stages["streaming_validation"]["status"] == "not_performed"
    assert stages["image_acquisition"]["status"] == "not_performed"
    assert report["gstreamer"]["v4l2src"] is True
    assert "does not establish that the camera works" in report["conclusion"]


def test_missing_tools_and_devices_are_distinguished() -> None:
    results = [{"diagnostic": "video_devices", "status": "missing_command"},
               {"diagnostic": "media0_topology", "status": "failed"},
               {"diagnostic": "kernel_log", "status": "privilege_required"}]

    report = camera_report(results, {})

    assert "v4l2-ctl (v4l-utils) is not installed on the target" in report["missing_evidence"]
    assert "media-ctl /dev/media0 did not complete (failed)" in report["missing_evidence"]
    assert any("dmesg_restrict" in item for item in report["missing_evidence"])
    assert report["stages"]["driver_binding"]["status"] == "no_evidence"


def test_camera_flow_uses_the_confirmed_plan(tmp_path: Path) -> None:
    root = _project(tmp_path)
    executor = FakeExecutor({
        "v4l2-ctl --list-devices": (0, VIDEO_DEVICES, ""),
        "media-ctl -d /dev/media0 -p": (0, TOPOLOGY, ""),
        "v4l2-ctl -d /dev/video0 --list-formats-ext": (0, FORMATS, ""),
        "gst-inspect-1.0": (127, "", "bash: gst-inspect-1.0: command not found\n"),
        "dmesg": (0, DMESG, ""),
    })
    token = run_camera_diagnostics(root, "verdin-1", executor=executor)["token"]

    report = run_camera_diagnostics(root, "verdin-1", confirm=token, executor=executor)

    assert report["camera"]["stages"]["driver_binding"]["status"] == "observed"
    assert "gst-inspect-1.0 is not installed on the target" in report["camera"]["missing_evidence"]
    assert "outputs" not in report
    assert "/dev/video0" in json.dumps(report)
