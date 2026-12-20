"""文字起こし（transcribe.cpp の whisper turbo）とモデルの在りか。

モデルは config.json の場所 → Hugging Face のキャッシュ → Handy を入れた場所 の順で探す。
"""
from __future__ import annotations

import glob
import os
from pathlib import Path

import numpy as np

ASR_FILE = "whisper-large-v3-turbo-Q8_0.gguf"
VAD_FILE = "silero-vad-v6.2-F32.gguf"


class ModelNotFound(Exception):
    pass


def _hf_hub() -> Path:
    env = os.environ.get("HF_HUB_CACHE")
    if env:
        return Path(env)
    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        return Path(hf_home) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def _installed_handy_dirs() -> list[Path]:
    dirs = []
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles")):
        if base:
            dirs.append(Path(base) / "Handy" / "resources" / "models")
            dirs.append(Path(base) / "Programs" / "Handy" / "resources" / "models")
    return dirs


def find_model(configured: str, filename: str, what: str) -> Path:
    if configured:
        path = Path(configured)
        if path.is_file():
            return path
        raise ModelNotFound(f"{what}のモデルがありません: {path}")
    hub = _hf_hub()
    hits = sorted(glob.glob(str(hub / "models--*" / "snapshots" / "*" / filename)))
    if hits:
        return Path(hits[-1])
    for folder in _installed_handy_dirs():
        path = folder / filename
        if path.is_file():
            return path
    raise ModelNotFound(f"{what}のモデル {filename} が、Hugging Face のキャッシュ（{hub}）にも、"
                        "Handy を入れた場所にも見つかりません。config.json に場所を書いてください。")


def find_asr_model(configured: str) -> Path:
    return find_model(configured, ASR_FILE, "文字起こし")


def find_vad_model(configured: str) -> Path:
    return find_model(configured, VAD_FILE, "声の区切り")


class Transcriber:
    def __init__(self, model_path: str | os.PathLike, language: str = "ja", prompt: str | None = None):
        import transcribe_cpp

        self._model = transcribe_cpp.Model(str(model_path))
        self._session = self._model.session()
        self.language = language
        # 前置き（使えるモデルだけ）
        self.prompt = prompt if (prompt and self._model.supports("context_prompt")) else None

    def warm_up(self) -> None:
        """最初の 1 回は GPU の準備に時間がかかるので、無音 1 秒で回しておく。"""
        self.transcribe(np.zeros(16000, dtype=np.float32))

    def transcribe(self, pcm: np.ndarray, prompt: str | None = None) -> str:
        """prompt を渡せば、その発話だけ config の前置きの代わりに使う（使えるモデルだけ）。"""
        kwargs = {"language": self.language}
        use = prompt if (prompt and self._model.supports("context_prompt")) else self.prompt
        if use:
            kwargs["prompt"] = use
        result = self._session.run(np.asarray(pcm, dtype=np.float32), **kwargs)
        return (result.text or "").strip()
