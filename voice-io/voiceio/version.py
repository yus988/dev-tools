"""版の表示: __version__ ＋ 起動時の git のブランチ・commit・未 commit の変更の有無。"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from . import __version__

# voice-io のフォルダ（repo の中の 1 つのツール）
TOOL_ROOT = Path(__file__).resolve().parent.parent


def _git(repo: Path, *args: str) -> str | None:
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=5, creationflags=flags)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def git_info(root: Path = TOOL_ROOT) -> dict:
    # 未 commit の印は voice-io のフォルダの中だけを見る（同じ repo の別のツールの作業中の変更は数えない）
    status = _git(root, "status", "--porcelain", "--", ".")
    return {
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "commit": _git(root, "rev-parse", "--short", "HEAD"),
        "dirty": bool(status) if status is not None else False,
    }


def title(info: dict) -> str:
    """「voice-io 0.1.0（main abc1234）」の形。"""
    if info.get("commit"):
        inner = f"{info.get('branch') or '?'} {info['commit']}"
        if info.get("dirty"):
            inner += " 未 commit の変更あり"
        return f"voice-io {__version__}（{inner}）"
    return f"voice-io {__version__}"


class VersionWatch:
    """起動した後に repo の HEAD が変わったら stale にする（10 秒ごとに見る）。"""

    def __init__(self, root: Path = TOOL_ROOT, interval_s: float = 10.0):
        self.root = root
        self.info = git_info(root)
        self.interval_s = interval_s
        self._checked = time.monotonic()
        self._stale = False

    @property
    def stale(self) -> bool:
        now = time.monotonic()
        if not self._stale and self.info.get("commit") and now - self._checked >= self.interval_s:
            self._checked = now
            head = _git(self.root, "rev-parse", "--short", "HEAD")
            self._stale = bool(head) and head != self.info["commit"]
        return self._stale

    def meta(self) -> dict:
        return {
            "version": __version__,
            "branch": self.info.get("branch"),
            "commit": self.info.get("commit"),
            "dirty": bool(self.info.get("dirty")),
            "stale": self.stale,
            "title": title(self.info),
        }
