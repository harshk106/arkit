"""Minimal feature-flag provider used for routing overrides and kill switches.

`LocalFlags` is enough for tests and demos. In production, implement the same
get/set/unset surface on top of Flagsmith (self-hosted) or any OpenFeature provider.
"""
from __future__ import annotations

import json
from pathlib import Path


class LocalFlags:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else None
        self._data: dict = {}
        if self.path and self.path.exists():
            self._data = json.loads(self.path.read_text())

    def get(self, name: str, default=None):
        return self._data.get(name, default)

    def set(self, name: str, value) -> None:
        self._data[name] = value
        self._flush()

    def unset(self, name: str) -> None:
        self._data.pop(name, None)
        self._flush()

    def snapshot(self) -> dict:
        return dict(self._data)

    def _flush(self) -> None:
        if self.path:
            self.path.write_text(json.dumps(self._data, indent=2))
