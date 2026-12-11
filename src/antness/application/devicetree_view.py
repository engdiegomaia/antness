"""Decoded, bounded views over parsed Device Tree declarations (DEX-24).

Everything here describes what a tree *declares*. Nothing infers physical wiring, and
structural decoding is not binding (schema) validation.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from antness.context.devicetree import DeviceTreeInfo, DeviceTreeNode

MAX_LIST = 200
_STRING_PROPS = {"compatible", "status", "model", "label", "device_type", "pinctrl-names",
                 "clock-names", "reg-names", "interrupt-names", "target-path", "bootargs"}
# Specifier properties whose element size is given by the provider's #*-cells property.
_SPECIFIERS = {
    "clocks": "#clock-cells", "assigned-clocks": "#clock-cells", "resets": "#reset-cells",
    "power-domains": "#power-domain-cells", "dmas": "#dma-cells", "phys": "#phy-cells",
    "pwms": "#pwm-cells", "io-channels": "#io-channel-cells", "mboxes": "#mbox-cells",
    "interrupts-extended": "#interrupt-cells", "thermal-sensors": "#thermal-sensor-cells",
}
_PLAIN_REFERENCES = {"interrupt-parent", "remote-endpoint", "phy-handle", "memory-region",
                     "target", "cpu", "sound-dai", "iommus"}


def _bytes(node: DeviceTreeNode, name: str) -> bytes | None:
    for prop in node.properties:
        if prop.name == name:
            return bytes.fromhex(prop.value_hex)
    return None


def _strings(value: bytes) -> list[str] | None:
    if not value or value[-1] != 0:
        return None
    parts = value[:-1].split(b"\x00")
    try:
        decoded = [part.decode("ascii") for part in parts]
    except UnicodeDecodeError:
        return None
    if any(not text or not text.isprintable() for text in decoded):
        return None
    return decoded


def _cells(value: bytes) -> list[int] | None:
    if len(value) % 4:
        return None
    return [int.from_bytes(value[i:i + 4], "big") for i in range(0, len(value), 4)]


def _reference_kind(name: str) -> str | None:
    if name in _SPECIFIERS:
        return _SPECIFIERS[name]
    if name == "gpios" or name.endswith(("-gpios", "-gpio")):
        return "#gpio-cells"
    if name in _PLAIN_REFERENCES or name.endswith("-supply") or (
        name.startswith("pinctrl-") and name[8:].isdigit()
    ):
        return "plain"
    return None


class TreeView:
    """Index over one DeviceTreeInfo with phandle resolution."""

    def __init__(self, info: DeviceTreeInfo) -> None:
        self.info = info
        self.nodes = {node.path: node for node in info.nodes}
        self.by_phandle = {node.phandle: node.path for node in info.nodes if node.phandle}

    def string(self, node: DeviceTreeNode, name: str) -> list[str] | None:
        value = _bytes(node, name)
        return _strings(value) if value is not None else None

    def _provider_cells(self, path: str, cells_name: str) -> int | None:
        value = _bytes(self.nodes[path], cells_name)
        cells = _cells(value) if value is not None else None
        return cells[0] if cells and len(cells) == 1 else None

    def references(self, node: DeviceTreeNode, name: str) -> list[dict[str, Any]] | None:
        """Decode a phandle-bearing property; None when it is not a known reference."""
        kind = _reference_kind(name)
        value = _bytes(node, name)
        if kind is None or value is None:
            return None
        cells = _cells(value)
        if cells is None:
            return [{"unresolved": "length is not a multiple of 4 bytes"}]
        refs: list[dict[str, Any]] = []
        index = 0
        while index < len(cells):
            phandle = cells[index]
            target = self.by_phandle.get(phandle)
            if kind == "plain":
                refs.append({"phandle": phandle, "target": target})
                index += 1
                continue
            if target is None:
                refs.append({"phandle": phandle, "target": None,
                             "unresolved": "provider phandle not found; remaining cells not decoded"})
                break
            count = self._provider_cells(target, kind)
            if count is None or index + 1 + count > len(cells):
                refs.append({"phandle": phandle, "target": target,
                             "unresolved": f"provider lacks a usable {kind}"})
                break
            refs.append({"phandle": phandle, "target": target,
                         "args": cells[index + 1:index + 1 + count]})
            index += 1 + count
        return refs

    def interrupt_parent(self, node: DeviceTreeNode) -> str | None:
        current: str | None = node.path
        while current is not None:
            refs = self.references(self.nodes[current], "interrupt-parent")
            if refs:
                return refs[0].get("target")
            current = self.nodes[current].parent_path
        return None

    def render(self, node: DeviceTreeNode, name: str) -> str:
        """Stable text for comparison: references by path, strings decoded, else hex."""
        refs = self.references(node, name)
        if refs is not None:
            return "; ".join(
                f"&{r.get('target') or '?'}" + (f" {r['args']}" if "args" in r else "")
                for r in refs
            )
        value = _bytes(node, name) or b""
        strings = _strings(value)
        if strings is not None:
            return " | ".join(strings)
        cells = _cells(value) if value else None
        if cells:
            return "<" + " ".join(f"0x{cell:x}" for cell in cells) + ">"
        return "[" + value.hex(" ") + "]" if value else "<empty>"


def _bounded(items: list[Any]) -> dict[str, Any]:
    return {"items": items[:MAX_LIST], "total": len(items), "truncated": len(items) > MAX_LIST}


def _labels(view: TreeView, node_name: str) -> dict[str, str]:
    node = view.nodes.get(f"/{node_name}")
    if node is None:
        return {}
    result = {}
    for prop in node.properties:
        decoded = _strings(bytes.fromhex(prop.value_hex))
        if decoded:
            result[prop.name] = decoded[0]
    return result


def _overlay(view: TreeView) -> dict[str, Any] | None:
    fixup_node = view.nodes.get("/__fixups__")
    pending: dict[str, str] = {}
    for prop in fixup_node.properties if fixup_node else ():
        for site in _strings(bytes.fromhex(prop.value_hex)) or []:
            pending[site.rsplit(":", 1)[0]] = prop.name
    fragments = []
    for node in view.info.nodes:
        if node.parent_path != "/" or not any(c.endswith("/__overlay__") for c in node.children):
            continue
        path_target = view.string(node, "target-path")
        refs = view.references(node, "target")
        fragments.append({
            "fragment": node.path,
            "target_path": path_target[0] if path_target else None,
            "target_phandle": refs[0]["phandle"] if refs and refs[0]["phandle"] != 0xFFFF_FFFF else None,
            "target_label": pending.get(f"{node.path}:target"),
            "overlay_nodes": sum(1 for p in view.nodes if p.startswith(node.path + "/__overlay__/")),
        })
    fixups = _labels(view, "__fixups__")
    if not fragments and not fixups:
        return None
    return {"fragments": fragments, "unresolved_labels": sorted(fixups),
            "note": "offline analysis only; nothing was applied to a target"}


def _walk_references(view: TreeView) -> Iterator[dict[str, Any]]:
    for node in view.info.nodes:
        for prop in node.properties:
            refs = view.references(node, prop.name)
            for ref in refs or []:
                yield {"node": node.path, "property": prop.name, **ref}


def summarize(view: TreeView) -> dict[str, Any]:
    """Return the declared structure of a tree, bounded."""
    root = view.nodes.get("/")
    nodes, disabled, compatibles, buses, interrupts = [], [], [], [], []
    for node in view.info.nodes:
        compatible = view.string(node, "compatible")
        status = view.string(node, "status")
        if compatible:
            compatibles.append({"node": node.path, "compatible": compatible})
        if status and status[0] not in {"okay", "ok"}:
            disabled.append({"node": node.path, "status": status[0]})
        if _bytes(node, "interrupts") is not None:
            interrupts.append({"node": node.path, "cells": _cells(_bytes(node, "interrupts") or b""),
                               "interrupt_parent": view.interrupt_parent(node)})
        parent = view.nodes.get(node.parent_path or "")
        if parent is not None and _bytes(node, "reg") is not None and parent.path != "/":
            buses.append({"node": node.path, "parent_bus": parent.path,
                          "bus_kind": parent.name.split("@")[0]})
        nodes.append(node.path)
    references = list(_walk_references(view))
    endpoints = [r for r in references if r["property"] == "remote-endpoint"]
    return {
        "model": (view.string(root, "model") or [""])[0] or None if root else None,
        "root_compatible": view.string(root, "compatible") if root else None,
        "node_count": len(nodes),
        "nodes": _bounded(nodes),
        "compatibles": _bounded(compatibles),
        "non_okay_status": _bounded(disabled),
        "status_note": "a node without a status property is enabled (okay) per the DT specification",
        "aliases": _labels(view, "aliases"),
        "labels": _labels(view, "__symbols__"),
        "references": {kind: _bounded([r for r in references if _group(r["property"]) == kind])
                       for kind in ("clocks", "regulators", "gpios", "pinctrl", "other")},
        "interrupts": _bounded(interrupts),
        "bus_children": _bounded(buses),
        "endpoints": _bounded(endpoints),
        "overlay": _overlay(view),
        "interpretation": "declared configuration only; does not establish physical wiring",
    }


def _group(name: str) -> str:
    if name in {"clocks", "assigned-clocks"}:
        return "clocks"
    if name.endswith("-supply"):
        return "regulators"
    if name == "gpios" or name.endswith(("-gpios", "-gpio")):
        return "gpios"
    if name.startswith("pinctrl-"):
        return "pinctrl"
    return "other"


def node_detail(view: TreeView, path: str) -> dict[str, Any] | None:
    node = view.nodes.get(path)
    if node is None:
        return None
    return {
        "path": node.path,
        "children": list(node.children),
        "phandle": node.phandle,
        "properties": {prop.name: view.render(node, prop.name) for prop in node.properties},
    }


_IGNORED = {"phandle", "linux,phandle"}


def _normalized(view: TreeView) -> dict[str, dict[str, str]]:
    skip = ("/__symbols__", "/__fixups__", "/__local_fixups__")
    return {
        node.path: {p.name: view.render(node, p.name) for p in node.properties if p.name not in _IGNORED}
        for node in view.info.nodes if not node.path.startswith(skip)
    }


def compare(first: TreeView, second: TreeView) -> dict[str, Any]:
    """Report node and property differences; phandle numbers are compared by target path."""
    a, b = _normalized(first), _normalized(second)
    changed = []
    for path in sorted(set(a) & set(b)):
        before, after = a[path], b[path]
        delta = {
            "added": {k: after[k] for k in sorted(set(after) - set(before))},
            "removed": {k: before[k] for k in sorted(set(before) - set(after))},
            "changed": {k: {"from": before[k], "to": after[k]}
                        for k in sorted(set(before) & set(after)) if before[k] != after[k]},
        }
        if any(delta.values()):
            changed.append({"node": path, **delta})
    return {
        "nodes_added": _bounded(sorted(set(b) - set(a))),
        "nodes_removed": _bounded(sorted(set(a) - set(b))),
        "nodes_changed": _bounded(changed),
        "identical": not (set(a) ^ set(b)) and not changed,
        "note": "phandle values are compared by the path they resolve to; labels and fixup "
                "tables are ignored",
    }
