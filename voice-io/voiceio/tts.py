"""読み上げ（WAV を作る）と鳴らす部分。

作った WAV は cache\\ に文ごとに残し、同じ文はすぐ鳴らせるようにする。
試験では NullPlayer（鳴らさず、長さだけ返す）を使う。
"""
from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

import soundfile as sf

CACHE_MAX_FILES = 500

_SAFT16kHz16BitMono = 18
_SSFMCreateForWrite = 3


class SapiEngine:
    """Windows の SAPI の声。WAV のファイルに書くだけで、スピーカーは鳴らさない。"""

    name = "sapi"

    def __init__(self, voice_hint: str = "Haruka"):
        self.voice_hint = voice_hint
        self._lock = threading.Lock()

    def synth(self, text: str, out_path: Path) -> None:
        import comtypes
        import comtypes.client as cc

        with self._lock:
            comtypes.CoInitialize()
            try:
                voice = cc.CreateObject("SAPI.SpVoice")
                for token in voice.GetVoices():
                    if self.voice_hint and self.voice_hint in token.GetDescription():
                        voice.Voice = token
                        break
                fmt = cc.CreateObject("SAPI.SpAudioFormat")
                fmt.Type = _SAFT16kHz16BitMono
                stream = cc.CreateObject("SAPI.SpFileStream")
                stream.Format = fmt
                stream.Open(str(out_path), _SSFMCreateForWrite, False)
                try:
                    voice.AudioOutputStream = stream
                    voice.Speak(text, 0)
                finally:
                    stream.Close()
            finally:
                comtypes.CoUninitialize()


def sapi_available(voice_hint: str = "Haruka") -> bool:
    try:
        import comtypes
        import comtypes.client as cc

        comtypes.CoInitialize()
        try:
            voice = cc.CreateObject("SAPI.SpVoice")
            return any(voice_hint in t.GetDescription() for t in voice.GetVoices())
        finally:
            comtypes.CoUninitialize()
    except Exception:
        return False


class VoicevoxEngine:
    """VOICEVOX のエンジン（HTTP、既定 http://127.0.0.1:50021）の声。WAV のファイルに書くだけ。

    声は speaker（キャラクターの名前の一部）と style（スタイルの名前の一部）で選び、/speakers で番号を引く。
    """

    name = "voicevox"

    def __init__(self, url: str = "http://127.0.0.1:50021", speaker: str = "春日部つむぎ",
                 style: str = "ノーマル", speed: float = 1.0, timeout: float = 30.0):
        self.url = url.rstrip("/")
        self.speaker = speaker
        self.style = style
        self.speed = float(speed)
        self.timeout = timeout
        self._style_id: int | None = None
        self._style_label = ""

    @property
    def voice_hint(self) -> str:
        return f"{self.speaker}/{self.style}/{self.speed}"

    def describe(self) -> str:
        return f"VOICEVOX:{self.speaker}（{self._style_label or self.style}）"

    def _request(self, method: str, path: str, body: bytes | None = None, timeout: float | None = None):
        import urllib.request

        req = urllib.request.Request(self.url + path, data=body, method=method,
                                     headers={"Content-Type": "application/json"} if body is not None else {})
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as res:
            return res.read()

    def alive(self) -> bool:
        try:
            self._request("GET", "/version", timeout=2)
            return True
        except Exception:
            return False

    def style_id(self) -> int:
        """speaker と style に合う番号（見つからなければ ValueError）。"""
        import json

        if self._style_id is not None:
            return self._style_id
        speakers = json.loads(self._request("GET", "/speakers", timeout=10))
        for sp in speakers:
            if self.speaker and self.speaker not in sp.get("name", ""):
                continue
            styles = sp.get("styles") or []
            pick = next((st for st in styles if self.style and self.style in st.get("name", "")), None)
            pick = pick or (styles[0] if styles else None)
            if pick is not None:
                self._style_id = int(pick["id"])
                self._style_label = pick.get("name", "")
                return self._style_id
        raise ValueError(f"VOICEVOX に声「{self.speaker}」がありません")

    def synth(self, text: str, out_path: Path) -> None:
        import json
        import urllib.parse

        sid = self.style_id()
        q = urllib.parse.urlencode({"text": text, "speaker": sid})
        query = json.loads(self._request("POST", f"/audio_query?{q}", body=b""))
        query["speedScale"] = self.speed
        wav = self._request("POST", f"/synthesis?speaker={sid}", body=json.dumps(query).encode("utf-8"))
        Path(out_path).write_bytes(wav)


def voicevox_engine_paths(configured: str = "") -> list[Path]:
    """VOICEVOX のエンジン（run.exe）がありそうな場所。"""
    paths = [Path(configured)] if configured else []
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
        if base:
            for sub in (r"Programs\VOICEVOX", "VOICEVOX"):
                paths += [Path(base) / sub / "vv-engine" / "run.exe", Path(base) / sub / "run.exe"]
    # VOICEVOX のアプリで足したエンジン（.vvpp）。本体の声（四国めたん・ずんだもん・春日部つむぎ…）の入ったもの
    appdata = os.environ.get("APPDATA")
    if appdata:
        paths += sorted((Path(appdata) / "voicevox" / "vvpp-engines").glob("VOICEVOX_Engine*/run.exe"))
    return paths


class VoiceChooser:
    """VOICEVOX があればそれ、無ければ Windows の声（SAPI）で読む。

    VOICEVOX が答えなければ、run.exe が見つかれば画面なしで起動する（自分が起動したものは close で止める）。
    使っている声で WAV のキャッシュの名前が変わる（name・voice_hint は今使っている声のもの）。
    """

    def __init__(self, tts_cfg: dict, log=None, popen=None):
        self.cfg = tts_cfg
        self.log = log or (lambda kind, text: None)
        self.sapi = SapiEngine(tts_cfg.get("voice", "Haruka"))
        self.voicevox = None
        if tts_cfg.get("engine", "voicevox") == "voicevox":
            self.voicevox = VoicevoxEngine(tts_cfg.get("voicevox_url", "http://127.0.0.1:50021"),
                                           tts_cfg.get("voicevox_speaker", "春日部つむぎ"),
                                           tts_cfg.get("voicevox_style", "ノーマル"),
                                           float(tts_cfg.get("speed", 1.0)))
        self.active = self.sapi
        self.notice: str | None = None
        self._popen = popen
        self._started = None
        self._tried_start = False
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return self.active.name

    @property
    def voice_hint(self) -> str:
        return self.active.voice_hint

    @voice_hint.setter
    def voice_hint(self, value: str) -> None:
        self.sapi.voice_hint = value  # 設定の voice は Windows の声の名前

    def describe(self) -> str:
        return self.active.describe() if self.active is self.voicevox else f"Windows の声（{self.sapi.voice_hint}）"

    def _start_engine(self) -> bool:
        import subprocess

        for path in voicevox_engine_paths(self.cfg.get("voicevox_engine_path", "")):
            if path.is_file():
                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                popen = self._popen or subprocess.Popen
                self._started = popen([str(path)], cwd=str(path.parent), creationflags=flags,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.log("読み上げ", f"VOICEVOX のエンジンを起動しました（{path}）")
                return True
        return False

    def check(self, wait_s: float = 30.0) -> None:
        """VOICEVOX を使えるか確かめ、使えれば切り替える（起動時と、その後は時々呼ぶ）。"""
        import time

        vv = self.voicevox
        if vv is None or self.active is vv:
            return
        with self._lock:
            ok = vv.alive()
            if not ok and not self._tried_start:
                # 起動を試すのは、run.exe が見つかった最初の 1 回だけ（入れる前は 60 秒ごとに探し続ける）
                if self._start_engine():
                    self._tried_start = True
                    t0 = time.monotonic()
                    while time.monotonic() - t0 < wait_s and not ok:
                        time.sleep(1.0)
                        ok = vv.alive()
            if ok:
                try:
                    vv.style_id()
                except Exception as e:
                    self.notice = f"VOICEVOX の声を選べません（{e}）。Windows の声で読みます"
                    return
                self.active = vv
                self.notice = None
                self.log("読み上げ", f"{vv.describe()} で読みます")
            else:
                self.notice = ("VOICEVOX が見つからないか動いていないので、Windows の声で読みます"
                               "（VOICEVOX を入れると、次の確かめで切り替えます）")

    def synth(self, text: str, out_path: Path) -> None:
        if self.active is self.voicevox:
            try:
                self.voicevox.synth(text, out_path)
                return
            except Exception as e:
                self.active = self.sapi
                self.notice = f"VOICEVOX で読めませんでした（{e}）。Windows の声で読みます"
                self.log("エラー", self.notice)
        self.sapi.synth(text, out_path)

    def close(self) -> None:
        if self._started is not None:
            try:
                self._started.terminate()
            except Exception:
                pass
            self._started = None


class Speaker:
    """文から WAV を作る。作った WAV は文ごとに cache_dir に残す（古いものから消し、CACHE_MAX_FILES まで）。"""

    def __init__(self, engine, cache_dir: Path):
        self.engine = engine
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _path_for(self, text: str) -> Path:
        digest = hashlib.sha1(f"{self.engine.name}:{getattr(self.engine, 'voice_hint', '')}:{text}"
                              .encode("utf-8")).hexdigest()[:16]
        return self.cache_dir / f"{digest}.wav"

    def synth(self, text: str) -> Path:
        with self._lock:
            path = self._path_for(text)
            if path.exists():
                try:
                    os.utime(path)  # 使ったものを新しくして、消す順の後ろへ
                except OSError:
                    pass
                return path
            tmp = path.with_suffix(".tmp.wav")
            self.engine.synth(text, tmp)
            path = self._path_for(text)  # 作る途中で声が変わったとき（VOICEVOX → Windows の声）は、その声の名前で残す
            os.replace(tmp, path)
            self._prune()
            return path

    def _prune(self) -> None:
        files = sorted(self.cache_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime)
        for old in files[:max(0, len(files) - CACHE_MAX_FILES)]:
            try:
                old.unlink()
            except OSError:
                pass


def wav_duration(path: Path) -> float:
    info = sf.info(str(path))
    return info.frames / float(info.samplerate)


class SoundDevicePlayer:
    """sounddevice で鳴らす（常駐のときだけ使う。試験では使わない）。"""

    def __init__(self, device: int | None = None):
        self.device = device

    def describe(self) -> str:
        from .audio import device_name

        return device_name(self.device, "output")

    def play(self, path: Path) -> float:
        import sounddevice as sd

        data, sr = sf.read(str(path), dtype="float32")
        sd.play(data, sr, device=self.device)
        return len(data) / float(sr)

    def busy(self) -> bool:
        import sounddevice as sd

        try:
            return bool(sd.get_stream().active)
        except RuntimeError:
            return False

    def stop(self) -> None:
        import sounddevice as sd

        sd.stop()


class NullPlayer:
    """鳴らさない（--player null・試験用）。鳴らすはずだった WAV と長さを残し、長さの間は鳴っているものとする。"""

    def __init__(self):
        self.device = None
        self.played: list[tuple[Path, float]] = []
        self.stops = 0

    def describe(self) -> str:
        return "null（鳴らさない）"

    def play(self, path: Path) -> float:
        duration = wav_duration(path)
        self.played.append((Path(path), duration))
        return duration

    def busy(self) -> bool:
        return False

    def stop(self) -> None:
        self.stops += 1
