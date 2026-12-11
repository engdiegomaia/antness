"""Composable engineering profiles bundled with the SDK (DEX-09).

A profile names the skills, optional tools, workflows and documentation relevant to a
kind of engineering work. Profiles never carry hardware facts (board identity, pins,
memory map, recovery path, SSH targets); those come only from project evidence.
Tracks are derived from the scopes of the resolved skills.
"""
from __future__ import annotations

import json
from importlib.resources import files
from typing import Any

from antness.application.skill_catalog import bundled_skills
from antness.hardware.transports.ssh import SSHRemoteDiagnostic

_LIST_FIELDS = ("skills", "optional_tools", "workflows", "docs", "diagnostics")
_SCOPE_TRACK = {"mcu": "mcu", "linux-embedded": "linux"}


class ProfileError(ValueError):
    """A profile request cannot be resolved."""


def load_profiles() -> dict[str, dict[str, Any]]:
    """Return the bundled profile catalog keyed by profile id."""
    raw = files("antness.profile_catalog").joinpath("profiles.json").read_text(encoding="utf-8")
    document = json.loads(raw)
    if document.get("schema_version") != 1 or not isinstance(document.get("profiles"), dict):
        raise ProfileError("unsupported profile catalog")
    return dict(document["profiles"])


def _order(
    ids: list[str], catalog: dict[str, dict[str, Any]]
) -> list[str]:
    ordered: list[str] = []
    visiting: set[str] = set()

    def visit(profile_id: str, trail: tuple[str, ...]) -> None:
        if profile_id not in catalog:
            raise ProfileError(f"unknown profile: {profile_id}")
        if profile_id in ordered:
            return
        if profile_id in visiting:
            raise ProfileError("profile cycle: " + " -> ".join((*trail, profile_id)))
        visiting.add(profile_id)
        for parent in catalog[profile_id].get("extends", []):
            visit(parent, (*trail, profile_id))
        visiting.discard(profile_id)
        ordered.append(profile_id)

    for profile_id in ids:
        visit(profile_id, ())
    return ordered


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def resolve_profiles(
    ids: list[str], *, catalog: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    """Resolve profiles and their ancestors into one deduplicated resource set."""
    profiles = load_profiles() if catalog is None else catalog
    ordered = _order(_dedupe(ids), profiles)
    for profile_id in ordered:
        clashes = set(profiles[profile_id].get("conflicts", [])) & set(ordered)
        if clashes:
            raise ProfileError(
                f"profile conflict: {profile_id} cannot be combined with "
                + ", ".join(sorted(clashes))
            )
    merged: dict[str, list[str]] = {
        field: _dedupe([v for pid in ordered for v in profiles[pid].get(field, [])])
        for field in _LIST_FIELDS
    }
    scopes = {skill.name: skill.scope for skill in bundled_skills()}
    unknown = [name for name in merged["skills"] if name not in scopes]
    if unknown and catalog is None:
        raise ProfileError("profiles reference unknown skills: " + ", ".join(unknown))
    registered = {item.value for item in SSHRemoteDiagnostic}
    bad = [name for name in merged["diagnostics"] if name not in registered]
    if bad:
        raise ProfileError("profiles reference unregistered diagnostics: " + ", ".join(bad))
    tracks = sorted(
        {_SCOPE_TRACK[scopes[name]] for name in merged["skills"] if scopes.get(name) in _SCOPE_TRACK}
    )
    return {"profiles": ordered, "tracks": tracks, **merged}


def describe_profiles() -> list[dict[str, Any]]:
    """Return a summary row for each bundled profile."""
    return [
        {
            "id": profile_id,
            "title": profile.get("title", ""),
            "extends": profile.get("extends", []),
            "skills": len(resolve_profiles([profile_id])["skills"]),
        }
        for profile_id, profile in sorted(load_profiles().items())
    ]
