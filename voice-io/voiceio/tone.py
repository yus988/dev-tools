"""聞き取り中の音: ツールが「今、声を聞いている」と伝えるための、静かなサイン波。

ツールが listen で tone を求めた間だけ鳴らす。読み上げの列に何かある間・鳴らしている間・その後の
echo_tail_s の間は止める（エンジンが set で切り替える）。音は小さく、声の区切り・文字起こしに
影響しない大きさにする（README の「聞き取り中の音」）。
"""
from __future__ import annotations

import math
import threading

import numpy as np

SAMPLE_RATE = 48000
MIN_HZ, MAX_HZ = 20.0, 20000.0
MAX_AMPLITUDE = 0.25        # volume 1.0 のときの振幅。音は気づければよいので、上限でも小さく抑える
MAX_BOOST_DB = 30.0         # 低い音に足す音量の上限
AMPLITUDE_LIMIT = 0.5       # 足した後の振幅の上限（割れない大きさ）
FADE_S = 0.05               # 鳴らし始めと止めるときのフェード（ぷつっと鳴らさない）


def loudness_boost(frequency: float) -> float:
    """低い音を 1 kHz と同じくらいの大きさに聞こえさせる倍率（A 特性〔IEC 61672-1〕の逆。足すだけで、上限あり）。"""
    f2 = float(frequency) ** 2
    ra = (12194.0 ** 2 * f2 * f2
          / ((f2 + 20.6 ** 2) * math.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)) * (f2 + 12194.0 ** 2)))
    a_weighting_db = 20.0 * math.log10(ra) + 2.0
    boost_db = min(max(-a_weighting_db, 0.0), MAX_BOOST_DB)
    return 10.0 ** (boost_db / 20.0)


def tone_amplitude(frequency: float, volume: float) -> float:
    """設定の volume（0〜1。2 乗するので、小さい側の目盛りが細かい）から振幅を決める。"""
    v = min(max(float(volume), 0.0), 1.0)
    return min(v * v * MAX_AMPLITUDE * loudness_boost(frequency), AMPLITUDE_LIMIT)


def clamp_frequency(frequency: float) -> float:
    return min(max(float(frequency), MIN_HZ), MAX_HZ)


class SoundDeviceTone:
    """sounddevice の出力ストリームで鳴らす（常駐のときだけ使う。試験では使わない）。

    読み上げ（sd.play）とは別のストリームなので、読み上げの busy・stop に影響しない。
    """

    def __init__(self, device: int | None = None, frequency: float = 392.0, volume: float = 0.08):
        self.device = device
        self.frequency = clamp_frequency(frequency)
        self.volume = float(volume)
        self._lock = threading.Lock()
        self._stream = None
        self._target = 0.0
        self._gain = 0.0
        self._phase = 0.0
        self._timer: threading.Timer | None = None

    @property
    def on(self) -> bool:
        return self._target > 0.0

    def set(self, on: bool) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if on:
                self._target = tone_amplitude(self.frequency, self.volume)
                if self._target > 0.0 and self._stream is None:
                    self._open()
            else:
                self._target = 0.0
                if self._stream is not None:
                    # フェードアウトが済んでから閉じる（閉じるとスピーカーの印も消える）
                    self._timer = threading.Timer(FADE_S * 3, self._close_if_off)
                    self._timer.daemon = True
                    self._timer.start()

    def close(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._target = 0.0
            self._close()

    def _open(self) -> None:
        import sounddevice as sd

        self._gain = 0.0
        stream = sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                 device=self.device, callback=self._callback)
        stream.start()
        self._stream = stream

    def _close_if_off(self) -> None:
        with self._lock:
            self._timer = None
            if self._target == 0.0:
                self._close()

    def _close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        self._gain = 0.0

    def _callback(self, outdata, frames, time_info, status) -> None:
        outdata[:, 0] = self.render(frames)

    def render(self, frames: int) -> np.ndarray:
        """次の frames サンプル（振幅は目標へ FADE_S かけて近づける）。"""
        target = self._target
        full = max(tone_amplitude(self.frequency, self.volume), 1e-9)
        step = full / (FADE_S * SAMPLE_RATE)
        n = np.arange(1, frames + 1, dtype=np.float64)
        if target >= self._gain:
            gains = np.minimum(self._gain + step * n, target)
        else:
            gains = np.maximum(self._gain - step * n, target)
        omega = 2.0 * math.pi * self.frequency / SAMPLE_RATE
        out = (gains * np.sin(self._phase + omega * np.arange(frames))).astype(np.float32)
        self._phase = (self._phase + omega * frames) % (2.0 * math.pi)
        self._gain = float(gains[-1]) if frames else self._gain
        return out


class NullTone:
    """鳴らさない（--player null・試験用）。切り替えの記録だけ残す。"""

    def __init__(self):
        self.device = None
        self.changes: list[bool] = []
        self.closed = 0

    @property
    def on(self) -> bool:
        return bool(self.changes and self.changes[-1])

    def set(self, on: bool) -> None:
        self.changes.append(bool(on))

    def close(self) -> None:
        self.closed += 1
