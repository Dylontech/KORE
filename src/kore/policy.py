"""Shared checks at the boundary between a proposal and its effects."""
import os
from pathlib import Path
from typing import Literal

import httpx

Capability = Literal["launch", "apply", "desktop", "routine", "command", "message", "agent", "reminder", "search", "view"]


def file_allowed(root: Path, path: Path) -> bool:
    # Check the final XDG-expanded paths, never the planner's spelling.
    if not path.is_relative_to(root) or path == root:
        return False
    home = Path.home()
    base = home if path.is_relative_to(home) else root
    if any(part.startswith(".") for part in path.relative_to(base).parts):
        return False
    for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
        directory = os.getenv(key)
        if directory and path.is_relative_to(Path(directory) / "kore"):
            return False
    return True


def endpoint_allowed(endpoint: str) -> bool:
    try:
        url = httpx.URL(endpoint)
    except httpx.InvalidURL:
        return False
    if (not url.host or url.userinfo or url.query or url.fragment
            or "\\" in endpoint or any(c.isspace() for c in endpoint)):
        return False
    return url.scheme == "https" or (
        url.scheme == "http" and url.host in {"localhost", "127.0.0.1", "::1"}
    )
