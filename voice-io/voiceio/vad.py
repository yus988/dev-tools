"""発話の切り出し（silero VAD の確率をフレームごとに見る）。

16 kHz、1 フレーム 512 サンプル = 32 ms。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
FRAME = 512
FRAME_MS = FRAME * 1000 / SAMPLE_RATE  # 32 ms


class SileroVad:
    """transcribe_cpp の silero VAD。feed は (フレーム番号, 確率) の並びを返す。"""

    def __init__(self, model_path: str):
        import transcribe_cpp

        self._model = transcribe_cpp.Model(model_path)
        self._session = self._model.vad_session()

    def feed(self, pcm: np.ndarray) -> list[tuple[int, float]]:
        res = self._session.stream_feed(pcm)
        return [(res.first_frame + k, float(p)) for k, p in enumerate(res.probs)]

    def reset(self) -> None:
        self._session.stream_reset()


@dataclass
class Segment:
    pcm: np.ndarray
    start_frame: int  # 切り出しの始まり（前の preroll_ms を含む）
    end_frame: int    # 最後に声だったフレーム
    cut: bool = False  # 長さの上限で切った


class Segmenter:
    """VAD の確率から発話を切り出す。

    start_prob 以上が start_frames 続いたら始まり、end_prob 未満が end_silence_ms 続いたら終わり。
    始まりの前の preroll_ms も含める。min_speech_ms より短い発話は捨てる。max_s を超えたら切る。
    """

    def __init__(self, vad, cfg: dict):
        self.vad = vad
        self.start_prob = cfg["start_prob"]
        self.end_prob = cfg["end_prob"]
        self.start_frames = cfg["start_frames"]
        self.preroll = int(round(cfg["preroll_ms"] / FRAME_MS))
        self.min_frames = int(round(cfg["min_speech_ms"] / FRAME_MS))
        self.end_silence_frames = int(round(cfg["end_silence_ms"] / FRAME_MS))
        self.max_frames = int(round(cfg["max_s"] * 1000 / FRAME_MS))
        self._audio: dict[int, np.ndarray] = {}
        self._next_frame = 0
        self._run = 0           # start_prob 以上が続いた数
        self._silence = 0       # end_prob 未満が続いた数
        self._in_speech = False
        self._seg_start = 0
        self._first_voice = 0
        self._last_voice = 0

    def set_mode(self, end_silence_ms: float, max_s: float) -> None:
        self.end_silence_frames = int(round(end_silence_ms / FRAME_MS))
        self.max_frames = int(round(max_s * 1000 / FRAME_MS))

    @property
    def in_speech(self) -> bool:
        return self._in_speech or self._run > 0

    @property
    def active(self) -> bool:
        """発話の始まりと判定してから、終わりと判定するまで（画面の「聞き取り中」用）。"""
        return self._in_speech

    def reset(self) -> None:
        self.vad.reset()
        self._audio.clear()
        self._next_frame = 0
        self._run = 0
        self._silence = 0
        self._in_speech = False

    def feed(self, pcm: np.ndarray) -> list[Segment]:
        """512 サンプルずつ渡す。終わった発話を返す。"""
        idx = self._next_frame
        self._next_frame += 1
        self._audio[idx] = np.asarray(pcm, dtype=np.float32)
        out: list[Segment] = []
        for frame, prob in self.vad.feed(pcm):
            seg = self._step(frame, prob)
            if seg is not None:
                out.append(seg)
        self._trim()
        return out

    def _step(self, frame: int, prob: float) -> Segment | None:
        if not self._in_speech:
            if prob >= self.start_prob:
                self._run += 1
                if self._run >= self.start_frames:
                    self._in_speech = True
                    self._first_voice = frame - self.start_frames + 1
                    self._seg_start = max(0, self._first_voice - self.preroll)
                    self._last_voice = frame
                    self._silence = 0
            else:
                self._run = 0
            return None

        if prob < self.end_prob:
            self._silence += 1
        else:
            self._silence = 0
            if prob >= self.start_prob:
                self._last_voice = frame
        if self._silence >= self.end_silence_frames:
            return self._finish(cut=False)
        if frame - self._seg_start + 1 >= self.max_frames:
            self._last_voice = frame
            return self._finish(cut=True)
        return None

    def _finish(self, cut: bool) -> Segment | None:
        self._in_speech = False
        self._run = 0
        self._silence = 0
        start, last = self._seg_start, self._last_voice
        # 最後の声の後ろ 200 ms までを含める
        end = last + int(round(200 / FRAME_MS))
        frames = [self._audio[i] for i in range(start, end + 1) if i in self._audio]
        for i in [i for i in self._audio if i <= end]:
            del self._audio[i]
        if last - self._first_voice + 1 < self.min_frames:
            return None
        return Segment(np.concatenate(frames) if frames else np.zeros(0, np.float32), start, last, cut)

    def _trim(self) -> None:
        """声でない間は、前の preroll と VAD の遅れ分だけ持つ。"""
        if self._in_speech:
            return
        keep_from = self._next_frame - self.preroll - self.start_frames - 8
        for i in [i for i in self._audio if i < keep_from]:
            del self._audio[i]
