"""記録（logs\\YYYYMMDD.log）。起動・接続・マイクの開け閉め・エラーだけを残す。聞き取った文と読み上げの文は残さない。"""
from __future__ import annotations

import datetime as _dt
import threading
from pathlib import Path


class LogBook:
    def __init__(self, home: Path):
        self.dir = Path(home) / "logs"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, kind: str, text: str) -> None:
        now = _dt.datetime.now()
        path = self.dir / f"{now:%Y%m%d}.log"
        line = f"{now:%H:%M:%S} {kind}: {text.replace(chr(10), ' / ')}\n"
        with self._lock, path.open("a", encoding="utf-8") as f:
            f.write(line)
