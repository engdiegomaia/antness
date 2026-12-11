"""Camera/multimedia diagnostic report over registered read-only diagnostics (DEX-25).

The report keeps the stages of a camera bring-up separate: sensor discovery, driver
binding, media graph, format negotiation, streaming, image acquisition. A stage is only
``observed`` when its own evidence is present. Streaming and image acquisition are never
exercised here, so they are always ``not_performed``. Absence of evidence is reported as
missing evidence, never as a camera failure or success.
"""
from __future__ import annotations

import re
from typing import Any

CAMERA_SET = ("video_devices", "media0_topology", "video0_formats", "media_video",
              "peripherals_i2c", "modules", "kernel_log", "gstreamer_elements")
_CAMERA_LOG = re.compile(
    r"(csi|mipi|isi|isp|v4l2|video|camera|sensor|\bov\d{3,5}|\bimx\d{3}|\bar\d{4}|gmsl|serdes)",
    re.IGNORECASE,
)
_MAX_LINES = 60


def parse_video_devices(text: str) -> list[dict[str, Any]]:
    """Parse ``v4l2-ctl --list-devices``: a header line, then indented device nodes."""
    devices: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if not line[0].isspace() and line.rstrip().endswith(":"):
            header = line.rstrip()[:-1]
            match = re.match(r"^(?P<name>.*?)\s*\((?P<bus>[^()]*)\)$", header)
            devices.append({
                "name": match.group("name") if match else header,
                "bus": match.group("bus") if match else None,
                "nodes": [],
            })
        elif devices and line.strip().startswith("/dev/"):
            devices[-1]["nodes"].append(line.strip())
    return devices


def parse_media_topology(text: str) -> dict[str, Any]:
    """Parse ``media-ctl -p`` into device info, entities and their links."""
    info: dict[str, str] = {}
    entities: list[dict[str, Any]] = []
    in_info = False
    pad: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "Media device information":
            in_info = True
            continue
        if stripped == "Device topology":
            in_info = False
            continue
        if in_info:
            match = re.match(r"^(driver|model|serial|bus info|hw revision|driver version)\s+(.*)$", stripped)
            if match:
                info[match.group(1).replace(" ", "_")] = match.group(2).strip()
            continue
        entity = re.match(r"^- entity (\d+): (.+?) \((\d+) pads?, (\d+) links?", stripped)
        if entity:
            entities.append({"id": int(entity.group(1)), "name": entity.group(2),
                             "pads": int(entity.group(3)), "link_count": int(entity.group(4)),
                             "type": None, "device_node": None, "links": []})
            pad = None
            continue
        if not entities:
            continue
        current = entities[-1]
        if stripped.startswith("type "):
            current["type"] = stripped[5:].split(" flags")[0]
        elif stripped.startswith("device node name "):
            current["device_node"] = stripped[len("device node name "):]
        elif re.match(r"^pad\d+:", stripped):
            pad = stripped.split(":")[0]
        else:
            link = re.match(r'^(<-|->)\s+"([^"]+)":(\d+)\s+\[([^\]]*)\]', stripped)
            if link:
                current["links"].append({
                    "pad": pad, "direction": "sink" if link.group(1) == "<-" else "source",
                    "remote": link.group(2), "remote_pad": int(link.group(3)),
                    "flags": [f for f in link.group(4).split(",") if f],
                })
    return {"device": info, "entities": entities}


def parse_formats(text: str) -> list[dict[str, Any]]:
    """Parse ``v4l2-ctl --list-formats-ext`` into fourcc codes and frame sizes."""
    formats: list[dict[str, Any]] = []
    for line in text.splitlines():
        fmt = re.match(r"^\s*\[\d+\]: '(.{4})' \((.*)\)", line)
        if fmt:
            formats.append({"fourcc": fmt.group(1), "description": fmt.group(2), "sizes": []})
            continue
        size = re.match(r"^\s*Size: (\w+) (\S+)", line)
        if size and formats:
            formats[-1]["sizes"].append(f"{size.group(1).lower()} {size.group(2)}")
    return formats


def _gst(text: str) -> dict[str, Any]:
    elements = []
    for line in text.splitlines():
        match = re.match(r"^\s*([\w-]+):\s+([\w-]+):", line)
        if match:
            elements.append(match.group(2))
    video = sorted({e for e in elements if re.search(r"v4l2|video|imx|vpu|camera|libcamera", e)})
    return {"element_count": len(elements), "v4l2src": "v4l2src" in elements,
            "video_related": video[:100]}


def _stage(status: str, evidence: Any = None, note: str | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {"status": status}
    if evidence is not None:
        entry["evidence"] = evidence
    if note:
        entry["note"] = note
    return entry


def camera_report(results: list[dict[str, Any]], raw: dict[str, str]) -> dict[str, Any]:
    """Build a staged camera report from diagnostic results and their redacted stdout."""
    status = {r["diagnostic"]: r["status"] for r in results}
    missing: list[str] = []

    def tool_state(name: str, label: str) -> str | None:
        state = status.get(name)
        if state == "missing_command":
            missing.append(f"{label} is not installed on the target")
        elif state not in (None, "ok"):
            missing.append(f"{label} did not complete ({state})")
        return state

    log_lines = [line for line in raw.get("kernel_log", "").splitlines() if _CAMERA_LOG.search(line)]
    i2c = raw.get("peripherals_i2c", "").split()
    sensor = (_stage("observed", {"kernel_log_lines": log_lines[-_MAX_LINES:], "i2c_devices": i2c})
              if log_lines else _stage("no_evidence", {"i2c_devices": i2c},
                                       "no camera-related kernel log lines; an I2C client entry alone "
                                       "does not show a sensor responded"))
    if status.get("kernel_log") == "privilege_required":
        missing.append("kernel log needs privileges (dmesg_restrict); sensor probe messages unseen")

    tool_state("video_devices", "v4l2-ctl (v4l-utils)")
    devices = parse_video_devices(raw.get("video_devices", "")) if status.get("video_devices") == "ok" else []
    driver = _stage("observed", devices) if devices else _stage(
        "no_evidence", None, "no V4L2 device was listed" if status.get("video_devices") == "ok" else None)

    tool_state("media0_topology", "media-ctl /dev/media0")
    topology = (parse_media_topology(raw.get("media0_topology", ""))
                if status.get("media0_topology") == "ok" else None)
    graph = _stage("observed", topology) if topology and topology["entities"] else _stage(
        "no_evidence", None, "media graph not available (no /dev/media0, or media-ctl missing)")
    if topology:
        disabled = [f"{e['name']} {link['pad']} {link['direction']} {link['remote']}"
                    for e in topology["entities"] for link in e["links"] if "ENABLED" not in link["flags"]]
        if disabled:
            graph["disabled_links"] = disabled[:_MAX_LINES]

    tool_state("video0_formats", "v4l2-ctl formats on /dev/video0")
    formats = parse_formats(raw.get("video0_formats", "")) if status.get("video0_formats") == "ok" else []
    negotiation = _stage("enumerated", formats,
                         "formats the driver offers on /dev/video0; nothing was negotiated or set") \
        if formats else _stage("no_evidence")

    tool_state("gstreamer_elements", "gst-inspect-1.0")
    gst = _gst(raw.get("gstreamer_elements", "")) if status.get("gstreamer_elements") == "ok" else None

    return {
        "stages": {
            "sensor_discovery": sensor,
            "driver_binding": driver,
            "media_graph": graph,
            "format_negotiation": negotiation,
            "streaming_validation": _stage("not_performed", None,
                                           "requires starting a stream; not authorized by this read-only report"),
            "image_acquisition": _stage("not_performed", None, "no frame was captured"),
        },
        "gstreamer": gst,
        "missing_evidence": missing,
        "limits": ["only /dev/video0 and /dev/media0 are queried",
                   "no control, format, link or stream state was changed"],
        "conclusion": "observations only; this report does not establish that the camera works",
    }
