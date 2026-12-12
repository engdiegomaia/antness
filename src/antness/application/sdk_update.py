"""Fetch remote refs for the Antness SDK source checkout."""
from __future__ import annotations

import json
from importlib import metadata
from pathlib import Path
from urllib.parse import unquote, urlparse

from antness.runtime.process import ProcessExecutor, ProcessRequest


class SDKUpdateError(ValueError):
    """The SDK source checkout could not be located or fetched."""


def _checkout_from_install_metadata() -> Path | None:
    try:
        distribution = metadata.distribution("antness-sdk")
        raw = distribution.read_text("direct_url.json")
        if not raw:
            return None
        document = json.loads(raw)
    except (metadata.PackageNotFoundError, json.JSONDecodeError, OSError):
        return None
    if not isinstance(document, dict) or not isinstance(document.get("url"), str):
        return None

    try:
        parsed = urlparse(document["url"])
    except ValueError:
        return None
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        return None
    return Path(unquote(parsed.path))


def _checkout_root(checkout: Path | None) -> Path:
    candidates = [checkout] if checkout is not None else [Path(__file__).resolve().parents[3]]
    if checkout is None:
        installed_checkout = _checkout_from_install_metadata()
        if installed_checkout is not None:
            candidates.append(installed_checkout)

    for candidate in candidates:
        if candidate is None:
            continue
        try:
            root = candidate.expanduser().resolve(strict=True)
        except OSError:
            continue
        if (root / ".git").exists():
            return root
    raise SDKUpdateError(
        "Antness SDK source checkout not found; pass --checkout with its Git directory"
    )


def fetch_sdk_updates(
    *, checkout: Path | None = None, remote: str = "origin"
) -> dict[str, str | bool]:
    """Run ``git fetch --tags`` for the SDK checkout without checking out changes."""
    root = _checkout_root(checkout)
    if not remote or remote.startswith("-"):
        raise SDKUpdateError("remote must be a configured Git remote name")
    executor = ProcessExecutor()
    remotes = executor.execute(
        ProcessRequest(
            argv=("git", "remote"),
            cwd=root,
            timeout_seconds=10,
            max_output_bytes=20_000,
        )
    )
    if not remotes.ok or remote not in remotes.stdout.splitlines():
        raise SDKUpdateError(f"Git remote {remote!r} is not configured in the SDK checkout")
    result = executor.execute(
        ProcessRequest(
            argv=("git", "fetch", "--tags", remote),
            cwd=root,
            timeout_seconds=120,
            max_output_bytes=20_000,
        )
    )
    if not result.ok:
        raise SDKUpdateError(
            f"Git fetch from remote {remote!r} failed with exit code {result.exit_code}"
        )
    return {"status": "ok", "checkout": str(root), "remote": remote, "fetched": True}
