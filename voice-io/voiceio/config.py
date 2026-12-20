"""設定（%USERPROFILE%\\.voice-io\\config.json）とデータの置き場。

試験では環境変数 VOICE_IO_HOME か引数 --home で一時フォルダを置き場にする。
"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path

DEFAULT_CONFIG: dict = {
    "server": {
        "port": 47840,
    },
    "audio": {
        "input_device": "",   # 名前の一部か番号。空は Windows の既定
        "output_device": "",
    },
    "asr": {
        "model": "",
        "language": "ja",
        "prompt": "",  # 文字起こしの前置き。空なら渡さない
    },
    "vad": {
        "model": "",
        "start_prob": 0.5,
        "end_prob": 0.35,
        "start_frames": 3,
        "end_silence_ms": 700,
        "max_s": 20,
        "preroll_ms": 320,
        "min_speech_ms": 300,
    },
    "tts": {
        "engine": "voicevox",          # voicevox（無ければ Windows の声）か sapi
        "voicevox_url": "http://127.0.0.1:50021",
        "voicevox_speaker": "春日部つむぎ",  # キャラクターの名前の一部（12/20 ユーザーが選んだ。ずんだもんも可）
        "voicevox_style": "ノーマル",
        "voicevox_engine_path": "",     # run.exe の場所（空なら VOICEVOX を入れた場所を探す）
        "speed": 1.1,
        "voice": "Haruka",              # Windows の声（SAPI）の名前の一部
        "echo_tail_s": 0.4,
    },
    "tone": {
        # 聞き取り中の音（ツールが listen で tone を求めた間だけ鳴らす）。G4。ほかの録音ツールの音
        # （中央のド C4 が多い）と聞き分けられる高さにした
        "frequency": 392.0,
        "volume": 0.08,                 # 0〜1（2 乗して振幅にする）。0 なら鳴らさない
    },
}

_write_lock = threading.Lock()


def data_dir(override: str | os.PathLike | None = None) -> Path:
    """データの置き場。引数 > 環境変数 VOICE_IO_HOME > %USERPROFILE%\\.voice-io。"""
    if override:
        return Path(override)
    env = os.environ.get("VOICE_IO_HOME")
    if env:
        return Path(env)
    return Path.home() / ".voice-io"


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(home: Path) -> dict:
    """config.json を読む。無ければ既定値で作る。足りない項目は既定値で補う。"""
    home.mkdir(parents=True, exist_ok=True)
    path = home / "config.json"
    if not path.exists():
        path.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
        return copy.deepcopy(DEFAULT_CONFIG)
    user = json.loads(path.read_text(encoding="utf-8"))
    return _merge(DEFAULT_CONFIG, user)


def update_config_file(home: Path, changes: dict) -> None:
    """config.json の一部だけを書き換える（ほかの項目は人が書いたまま残す）。"""
    path = Path(home) / "config.json"
    with _write_lock:
        user = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        merged = _merge(user, changes)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
