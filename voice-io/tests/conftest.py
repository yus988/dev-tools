"""試験の共通の部品。

マイクは開かず、スピーカーも鳴らさない。声の区切り・文字起こし・読み上げは差し替える。
データの置き場は一時フォルダ（%USERPROFILE%\\.voice-io を作らない）。
"""
from __future__ import annotations

import copy
import queue
from concurrent.futures import Future
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from voiceio.config import DEFAULT_CONFIG
from voiceio.engine import Engine
from voiceio.tone import NullTone
from voiceio.tts import NullPlayer, Speaker
from voiceio.vad import FRAME, SAMPLE_RATE, Segment

STEP = FRAME / SAMPLE_RATE


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "vio-home"
    monkeypatch.setenv("VOICE_IO_HOME", str(home))
    return home


@pytest.fixture
def home(_isolated_home) -> Path:
    _isolated_home.mkdir(parents=True, exist_ok=True)
    return _isolated_home


@pytest.fixture
def cfg() -> dict:
    return copy.deepcopy(DEFAULT_CONFIG)


def write_silent_wav(path: Path, seconds: float) -> Path:
    sf.write(str(path), np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32), SAMPLE_RATE, subtype="PCM_16")
    return path


class FakeEngine:
    """決まった長さの無音の WAV を書く読み上げ（試験用）。"""

    name = "fake"

    def __init__(self, seconds: float = 1.0):
        self.seconds = seconds
        self.voice_hint = "fake"
        self.texts: list[str] = []

    def synth(self, text: str, out_path: Path) -> None:
        self.texts.append(text)
        write_silent_wav(Path(out_path), self.seconds)


class FakeTranscriber:
    """発話の代わりに、決まった文を順に返す（試験用）。"""

    def __init__(self, texts: list[str]):
        self.texts = list(texts)
        self.prompts: list = []

    def transcribe(self, pcm, prompt=None) -> str:
        self.prompts.append(prompt)
        return self.texts.pop(0) if self.texts else ""


class StreamClock:
    """流した音の長さで進む時計。"""

    def __init__(self):
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


class ImmediateExecutor:
    """渡された仕事をその場で済ませる（試験で別のスレッドを待たないため）。"""

    def submit(self, fn, *args, **kwargs):
        future = Future()
        try:
            future.set_result(fn(*args, **kwargs))
        except Exception as e:
            future.set_exception(e)
        return future

    def shutdown(self, wait=True, cancel_futures=False):
        pass


class FakeSource:
    """マイクの代わり。開け閉めの回数だけ数える。"""

    def __init__(self):
        self.device = None
        self.frames: queue.Queue = queue.Queue()
        self.is_open = False
        self.opens = 0
        self.closes = 0

    def describe(self) -> str:
        return f"fake-mic {self.device}"

    def open(self) -> None:
        self.is_open = True
        self.opens += 1

    def close(self) -> None:
        self.is_open = False
        self.closes += 1


class MarkSegmenter:
    """先頭が 1.0 のフレームで発話が 1 つ終わり、0.5 のフレームで発話が始まったことにする。"""

    def __init__(self):
        self.resets = 0
        self.mode = None
        self.active = False

    @property
    def in_speech(self) -> bool:
        return self.active

    def set_mode(self, end_silence_ms, max_s):
        self.mode = (end_silence_ms, max_s)

    def reset(self):
        self.resets += 1
        self.active = False

    def feed(self, frame):
        if frame[0] == 0.5:
            self.active = True
        if frame[0] == 1.0:
            self.active = False
            return [Segment(np.zeros(FRAME * 10, np.float32), 0, 9)]
        return []


def frame(mark: float = 0.0) -> np.ndarray:
    f = np.zeros(FRAME, np.float32)
    f[0] = mark
    return f


class Rig:
    """差し替えた部品で組んだエンジンと、時計を進める道具。"""

    def __init__(self, cfg, home, texts=(), speak_seconds=1.0):
        self.clock = StreamClock()
        self.source = FakeSource()
        self.player = NullPlayer()
        self.tone = NullTone()
        self.tts = FakeEngine(seconds=speak_seconds)
        self.segmenter = MarkSegmenter()
        self.transcriber = FakeTranscriber(list(texts))
        self.persisted: list[dict] = []
        self.engine = Engine(cfg, self.source, Speaker(self.tts, home / "cache"), self.player,
                             clock=self.clock, asr_executor=ImmediateExecutor(),
                             tts_executor=ImmediateExecutor(), meta=lambda: {"version": "test", "title": "voice-io test"},
                             persist=self.persisted.append,
                             resolve_input=lambda v: None if v == "" else 7, tone=self.tone)

    def ready(self):
        self.engine.attach(self.transcriber, self.segmenter)
        self.engine.ready()
        return self

    def run(self, seconds: float = 0.0, mark: float | None = None):
        if mark is not None:
            self.clock.advance(STEP)
            self.engine.feed(frame(mark))
        for _ in range(int(round(seconds / STEP))):
            self.clock.advance(STEP)
            self.engine.feed(frame())
            self.engine.tick()


def drain(conn) -> list[tuple[str, object]]:
    out = []
    while True:
        try:
            out.append(conn.queue.get_nowait())
        except queue.Empty:
            return out


def events(conn, kind: str) -> list:
    return [d for e, d in drain(conn) if e == kind]
