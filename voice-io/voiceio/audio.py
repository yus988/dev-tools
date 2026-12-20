"""音の入り口。常駐はマイク（MicSource）、試験は WAV（WavSource・WavStreamSource）。

どの入り口も open で開き、close で閉じ、開いている間は frames（queue）に 512 サンプルずつ入れる。
"""
from __future__ import annotations

import queue
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .vad import FRAME, SAMPLE_RATE


def list_devices() -> dict:
    """マイクとスピーカーの一覧（Windows の既定の音の仕組み〔host API〕のものだけ。同じ機器が仕組みごとに並ぶため）。

    一覧を読むだけで、マイクは開かない。
    """
    import sounddevice as sd

    devs = sd.query_devices()

    def api_of(kind: str) -> int:
        try:
            return int(sd.query_devices(kind=kind)["hostapi"])
        except Exception:
            return 0

    in_api, out_api = api_of("input"), api_of("output")
    return {
        "inputs": [{"index": i, "name": d["name"]} for i, d in enumerate(devs)
                   if d["hostapi"] == in_api and d["max_input_channels"] > 0],
        "outputs": [{"index": i, "name": d["name"]} for i, d in enumerate(devs)
                    if d["hostapi"] == out_api and d["max_output_channels"] > 0],
    }


def resolve_device(value, entries: list[dict]) -> int | None:
    """設定の値（空・番号・名前の一部）を機器の番号にする。空は None（Windows の既定）。"""
    if value is None or value == "":
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    low = text.lower()
    for entry in entries:
        if low in str(entry["name"]).lower():
            return int(entry["index"])
    raise ValueError(f"機器が見つかりません: {text}")


def device_name(index: int | None, kind: str) -> str:
    """機器の名前（None は Windows の既定の機器の名前）。"""
    import sounddevice as sd

    try:
        return str(sd.query_devices(index, kind=kind)["name"]) if index is not None \
            else str(sd.query_devices(kind=kind)["name"])
    except Exception:
        return "（不明）" if index is None else f"#{index}"


class MicSource:
    """マイク（16 kHz mono）。open で開き、close で閉じる（閉じると Windows のマイクの印も消える）。"""

    def __init__(self, device: int | None = None):
        self.device = device
        self.frames: queue.Queue = queue.Queue()
        self._stream = None

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def describe(self) -> str:
        return device_name(self.device, "input")

    def open(self) -> None:
        if self._stream is not None:
            return
        import sounddevice as sd

        def callback(indata, frames, time_info, status):
            self.frames.put(indata[:, 0].copy())

        stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                blocksize=FRAME, device=self.device, callback=callback)
        stream.start()
        self._stream = stream

    def close(self) -> None:
        if self._stream is None:
            return
        try:
            self._stream.stop()
            self._stream.close()
        finally:
            self._stream = None
            _drain(self.frames)


def _drain(q: queue.Queue) -> None:
    while True:
        try:
            q.get_nowait()
        except queue.Empty:
            break


def load_wav_16k(path: str | Path) -> np.ndarray:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    if sr != SAMPLE_RATE:
        raise ValueError(f"16 kHz の WAV だけ扱えます（{path} は {sr} Hz）")
    return data[:, 0]


class WavSource:
    """WAV（または PCM の並び）を 32 ms（512 サンプル）ずつ切る。"""

    def __init__(self, pcm: np.ndarray):
        self.pcm = np.asarray(pcm, dtype=np.float32)

    @classmethod
    def from_file(cls, path: str | Path) -> "WavSource":
        return cls(load_wav_16k(path))

    def frames(self):
        n = len(self.pcm) // FRAME
        for i in range(n):
            yield self.pcm[i * FRAME:(i + 1) * FRAME]
        rest = len(self.pcm) - n * FRAME
        if rest:
            tail = np.zeros(FRAME, dtype=np.float32)
            tail[:rest] = self.pcm[n * FRAME:]
            yield tail


class WavStreamSource:
    """マイクの代わりに WAV を流す（--source wav:<file>。試験用）。

    開いている間だけ、実時間の速さで 512 サンプルずつ frames に入れる。閉じて開き直すと続きから流し、
    WAV が終わった後は無音を流す（最後の発話の終わりを判定させるため）。
    """

    def __init__(self, pcm: np.ndarray, name: str = "wav"):
        self.frames: queue.Queue = queue.Queue()
        self.name = name
        self.device = None
        self._chunks = list(WavSource(pcm).frames())
        self._pos = 0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    @classmethod
    def from_file(cls, path: str | Path) -> "WavStreamSource":
        return cls(load_wav_16k(path), name=f"wav:{Path(path).name}")

    @property
    def is_open(self) -> bool:
        return self._thread is not None

    def describe(self) -> str:
        return self.name

    def open(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def close(self) -> None:
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join(timeout=2)
        self._thread = None
        _drain(self.frames)

    def _run(self) -> None:
        step = FRAME / SAMPLE_RATE
        silence = np.zeros(FRAME, dtype=np.float32)
        next_t = time.monotonic()
        while not self._stop.is_set():
            if self._pos < len(self._chunks):
                chunk = self._chunks[self._pos]
                self._pos += 1
            else:
                chunk = silence
            self.frames.put(chunk)
            next_t += step
            delay = next_t - time.monotonic()
            if delay > 0:
                self._stop.wait(delay)
