"""声のエンジンの中心: マイク → 声の区切り → 文字起こし → 聞いている接続へ配る、と読み上げの列。

- 接続（SSE の 1 本）ごとに「聞く・聞かない」を持つ。聞いている接続が 1 つでもあればマイクを開き、無くなれば閉じる。
- 発話の終わりとみなす無音の長さと長さの上限は、聞いている接続の求めの一番長いもの。
- 読み上げは列で 1 つずつ鳴らす。読み上げの列に何かある間・鳴らしている間・鳴らし終えて echo_tail_s の間は、
  マイクの音を捨てる（自分の読み上げを拾わない）。
- 聞き取り中の音（tone）は、tone を求めて聞いている接続があり、マイクが開いていて、読み上げで捨てていない間だけ鳴らす。
- 文字起こしと読み上げの WAV 作りは別のスレッド（executor）で行い、マイクの読み込みを止めない。
- 時間は clock（常駐は time.monotonic、試験は流した音の長さ）で測る。音のフレームは feed、音が来ない間は tick。
"""
from __future__ import annotations

import datetime as _dt
import math
import queue
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

STARTING = "starting"
READY = "ready"
ERROR = "error"

# whisper が無音・雑音から作りがちな決まり文句。聞き取った文として配らない
PHANTOM_PHRASES = ["ご視聴ありがとうございました", "チャンネル登録", "最後までご視聴", "字幕作成"]
_SENT_SPLIT = re.compile(r"[。、！？!?\s]+")  # 「.」は小数点なので区切りにしない


def _sentences(text: str) -> list[str]:
    return [x for x in _SENT_SPLIT.split(text or "") if x]


def prompt_echo(text: str, prompt: str | None) -> bool:
    """短い・はっきりしない音で、文字起こしが前置きをなぞった文を出したか。

    同じ文が 3 回以上くり返す、または 3 つ以上の文のほとんど（3 分の 2 以上）が前置きにある文なら、そうとみなす。
    （例: 前置きに「12番。13番。」があり、出てきたのが「13番。12番。12番。12番。13番。」）
    """
    parts = _sentences(text)
    if len(parts) < 3:
        return False
    if max(parts.count(x) for x in set(parts)) >= 3:
        return True
    if prompt:
        known = set(_sentences(prompt))
        return sum(1 for x in parts if x in known) * 3 >= len(parts) * 2
    return False
LEVEL_INTERVAL_S = 0.1
CONN_QUEUE_MAX = 2000
HISTORY_MAX = 50
CLIENT_NAME_MAX = 64
PROMPT_MAX = 400  # 聞いている接続の前置きをつないだ長さの上限

# 接続の queue に入れる「終わり」の印
CLOSE = object()


class Conn:
    """SSE の接続 1 本。出来事は queue に (種類, data) で入る（遅い相手の分は捨てる）。"""

    def __init__(self, cid: int, client: str, level: bool, monitor: bool):
        self.id = cid
        self.client = client
        self.level = level
        self.monitor = monitor
        self.listening = False
        self.end_silence_ms: float | None = None
        self.max_s: float | None = None
        self.prompt: str | None = None
        self.tone = False
        self.queue: queue.Queue = queue.Queue(maxsize=CONN_QUEUE_MAX)

    def send(self, event, data=None) -> None:
        try:
            self.queue.put_nowait((event, data))
        except queue.Full:
            pass


class _SpeakItem:
    def __init__(self, sid: int, text: str, client: str | None):
        self.id = sid
        self.text = text
        self.client = client
        self.future = None
        self.path = None


class Engine:
    def __init__(self, cfg: dict, source, speaker, player, logbook=None, clock=time.monotonic,
                 meta=None, asr_executor=None, tts_executor=None, devices=None, persist=None,
                 resolve_input=None, resolve_output=None, tone=None):
        """source: マイクか WAV（open・close・frames・describe）。speaker: 文 → WAV（Speaker）。
        player: 鳴らす部分。meta: 版の表示を返す関数。devices: 機器の一覧を返す関数。
        persist: config.json に書く関数（変えた項目の dict を受ける）。
        resolve_input / resolve_output: 設定の値 → 機器の番号（見つからなければ ValueError）。
        tone: 聞き取り中の音（set・close・device）。None なら鳴らさない。
        """
        self.cfg = cfg
        self.source = source
        self.speaker = speaker
        self.player = player
        self.tone = tone
        self._tone_on = False
        self.logbook = logbook
        self.clock = clock
        self._meta = meta or (lambda: {})
        self._asr = asr_executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="voiceio-asr")
        self._tts = tts_executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="voiceio-tts")
        self._devices = devices or (lambda: {"inputs": [], "outputs": []})
        self._persist = persist or (lambda changes: None)
        self._resolve_input = resolve_input or (lambda value: None)
        self._resolve_output = resolve_output or (lambda value: None)
        self._lock = threading.RLock()

        self.transcriber = None
        self.segmenter = None
        self.state = STARTING
        self.error: str | None = None
        self.notice: str | None = None
        self._mic_error: str | None = None
        self._tts_notice: str | None = None

        self._conns: dict[int, Conn] = {}
        self._next_conn = 1
        self._idle_since: float | None = time.monotonic()
        self._mic_open = False
        self._speech_on = False

        self._queue: list[_SpeakItem] = []
        self._current: _SpeakItem | None = None
        self._play_until: float | None = None
        self._echo_until: float | None = None
        self._echo_item: _SpeakItem | None = None
        self._next_speak = 1

        self._next_utt = 1
        self.history: list[dict] = []
        self._level_peak = 0.0
        self._level_at = clock()

        self._input_name = self._describe(source)
        self._output_name = self._describe(player)

    # ---- 起動 ----

    def attach(self, transcriber, segmenter, notice: str | None = None) -> None:
        """起動の準備（モデルの読み込みと温め）で作った部品を入れる。"""
        with self._lock:
            self.transcriber = transcriber
            self.segmenter = segmenter
            if notice:
                self.notice = notice
            self._apply_mode()

    def ready(self) -> None:
        with self._lock:
            self.state = READY
            self._log("準備完了", "聞き取りの準備ができました")
            self._update_mic()
            self._status_changed()

    def set_tts_notice(self, notice: str | None) -> None:
        """読み上げの声の知らせ（VOICEVOX が無いので Windows の声で読む、など）。"""
        with self._lock:
            if notice != self._tts_notice:
                self._tts_notice = notice
                self._status_changed()

    def fail(self, message: str) -> None:
        with self._lock:
            self.state = ERROR
            self.error = message
            self._log("エラー", message)
            self._send_all("error", {"message": message})
            self._status_changed()

    # ---- 接続 ----

    def connect(self, client: str = "", level: bool = False, monitor: bool = False) -> Conn:
        with self._lock:
            name = (client or "unknown").strip()[:CLIENT_NAME_MAX] or "unknown"
            conn = Conn(self._next_conn, name, level, monitor)
            self._next_conn += 1
            self._conns[conn.id] = conn
            self._idle_since = None
            self._log("接続", f"{name}（{conn.id}）")
            conn.send("hello", {"conn": conn.id, "status": self.status()})
            self._status_changed(skip=conn)
            return conn

    def disconnect(self, conn_id: int) -> None:
        with self._lock:
            conn = self._conns.pop(conn_id, None)
            if conn is None:
                return
            if not self._conns:
                self._idle_since = time.monotonic()
            self._log("切断", f"{conn.client}（{conn.id}）")
            self._update_mic()
            self._update_tone()
            self._status_changed()

    def connection_count(self) -> int:
        with self._lock:
            return len(self._conns)

    def idle_since(self) -> float | None:
        """接続が無くなった時刻（time.monotonic）。接続があれば None。"""
        with self._lock:
            return self._idle_since

    def set_listen(self, conn_id: int, on: bool, end_silence_ms: float | None = None,
                   max_s: float | None = None, prompt: str | None = None, tone: bool = False) -> None:
        """この接続が聞くかどうか。知らない接続なら KeyError。
        prompt: 文字起こしの前置き（このツールで話す言葉の例。数値・決まった言葉の聞き取りがよくなる）。
        tone: 聞いている間、聞き取り中の音を鳴らす（命令を受けている間など、今聞いていると伝えたいとき）。"""
        with self._lock:
            conn = self._conns[conn_id]
            conn.listening = bool(on)
            conn.end_silence_ms = end_silence_ms if on else None
            conn.max_s = max_s if on else None
            conn.prompt = (prompt or "").strip() or None if on else None
            conn.tone = bool(tone) if on else False
            self._update_mic()
            self._apply_mode()
            self._update_tone()
            self._status_changed()

    # ---- 読み上げ ----

    def speak(self, text: str, client: str | None = None, interrupt: bool = False) -> int:
        with self._lock:
            if interrupt:
                self._cancel_speech(echo=False)
            item = _SpeakItem(self._next_speak, text, client)
            self._next_speak += 1
            if not self._muted():
                self._begin_mute()
            self._queue.append(item)
            self._update_tone()  # 読み上げの前に止める
            self._speech_tick()
            self._status_changed()
            return item.id

    def stop_speaking(self) -> None:
        with self._lock:
            had = self._current is not None or bool(self._queue)
            self._cancel_speech(echo=True)
            if had:
                self._status_changed()

    def prepare(self, texts: list[str]) -> int:
        """読み上げの WAV を先に作っておく（別のスレッドで）。"""
        for text in texts:
            self._tts.submit(self._prepare_one, text)
        return len(texts)

    def _prepare_one(self, text: str) -> None:
        try:
            self.speaker.synth(text)
        except Exception as e:
            with self._lock:
                self._log("エラー", f"読み上げの準備に失敗しました: {e}")
                self._send_all("error", {"message": f"読み上げの準備に失敗しました: {e}"})

    # ---- 設定 ----

    def devices(self) -> dict:
        return self._devices()

    def update_config(self, input_device=None, output_device=None, voice=None) -> None:
        """変える項目だけ渡す（None は変えない）。機器が見つからなければ ValueError（何も変えない）。"""
        with self._lock:
            in_index = self._resolve_input(input_device) if input_device is not None else None
            out_index = self._resolve_output(output_device) if output_device is not None else None
            changes: dict = {}
            if input_device is not None:
                self.cfg["audio"]["input_device"] = str(input_device)
                changes.setdefault("audio", {})["input_device"] = str(input_device)
                was_open = self._mic_open
                if was_open:
                    self._close_mic()
                self.source.device = in_index
                self._input_name = self._describe(self.source)
                if was_open:
                    self._update_mic()
            if output_device is not None:
                self.cfg["audio"]["output_device"] = str(output_device)
                changes.setdefault("audio", {})["output_device"] = str(output_device)
                self.player.device = out_index
                self._output_name = self._describe(self.player)
                if self.tone is not None:
                    if self._tone_on:
                        self._tone_set(False)
                    self._safe(self.tone.close)
                    self.tone.device = out_index
                    self._update_tone()
            if voice is not None:
                self.cfg["tts"]["voice"] = str(voice)
                changes.setdefault("tts", {})["voice"] = str(voice)
                if hasattr(self.speaker.engine, "voice_hint"):
                    self.speaker.engine.voice_hint = str(voice)
            if changes:
                self._persist(changes)
                self._status_changed()

    # ---- 状態 ----

    def status(self) -> dict:
        with self._lock:
            listeners = [c for c in self._conns.values() if c.listening]
            out = {
                "state": self.state,
                "error": self.error or self._mic_error,
                "notice": " ".join(n for n in (self.notice, self._tts_notice) if n) or None,
                "mic_open": self._mic_open,
                "input_device": self._input_name,
                "output_device": self._output_name,
                "input_setting": self.cfg["audio"]["input_device"],
                "output_setting": self.cfg["audio"]["output_device"],
                "voice": self.cfg["tts"]["voice"],
                "tts": self._tts_describe(),
                "listeners": [{"conn": c.id, "client": c.client,
                               "end_silence_ms": self._eff_end(c), "max_s": self._eff_max(c),
                               "prompt": c.prompt, "tone": c.tone}
                              for c in listeners],
                "clients": [{"conn": c.id, "client": c.client, "listening": c.listening}
                            for c in self._conns.values()],
                "speaking": self._current is not None or bool(self._queue),
                "tone": self._tone_on,
            }
            out.update(self._meta())
            return out

    def recent(self) -> list[dict]:
        with self._lock:
            return list(self.history)

    # ---- 音 ----

    def feed(self, frame) -> None:
        """マイク（または WAV）の 512 サンプルを渡す。"""
        with self._lock:
            if not self._mic_open or self.segmenter is None:
                return
            self._level(frame)
            self._speech_tick()
            self._update_tone()
            if self._muted():
                return  # 読み上げの間の音は捨てる
            for seg in self.segmenter.feed(frame):
                self._submit_segment(seg)
            self._speech_flag(self.segmenter.active)

    def tick(self) -> None:
        """音が来ない間も時間の判定（読み上げの進み）を進める。"""
        with self._lock:
            self._speech_tick()
            self._update_tone()

    def run(self, stop: threading.Event, interval: float = 0.05) -> None:
        """常駐の読み込みの輪: 音の入り口の frames を読み、無ければ tick する。"""
        while not stop.is_set():
            try:
                frame = self.source.frames.get(timeout=interval)
            except queue.Empty:
                self.tick()
                continue
            self.feed(frame)

    def shutdown(self) -> None:
        with self._lock:
            self._cancel_speech(echo=False)
            self._close_mic()
            if self.tone is not None:
                self._tone_on = False
                self._safe(self.tone.close)
            for conn in list(self._conns.values()):
                conn.send(CLOSE)
            self._conns.clear()
        self._asr.shutdown(wait=False, cancel_futures=True)
        self._tts.shutdown(wait=False, cancel_futures=True)

    # ---- 中の処理 ----

    def _tts_describe(self) -> str:
        eng = getattr(self.speaker, "engine", None)
        try:
            return eng.describe() if hasattr(eng, "describe") else getattr(eng, "name", "")
        except Exception:
            return ""

    @staticmethod
    def _describe(part) -> str:
        try:
            return part.describe()
        except Exception:
            return "（不明）"

    def _log(self, kind: str, text: str) -> None:
        if self.logbook is not None:
            try:
                self.logbook.write(kind, text)
            except OSError:
                pass

    def _send_all(self, event: str, data) -> None:
        for conn in self._conns.values():
            conn.send(event, data)

    def _status_changed(self, skip: Conn | None = None) -> None:
        status = self.status()
        for conn in self._conns.values():
            if conn is not skip:
                conn.send("status", status)

    def _eff_end(self, conn: Conn) -> float:
        return float(conn.end_silence_ms if conn.end_silence_ms is not None else self.cfg["vad"]["end_silence_ms"])

    def _eff_max(self, conn: Conn) -> float:
        return float(conn.max_s if conn.max_s is not None else self.cfg["vad"]["max_s"])

    def _apply_mode(self) -> None:
        if self.segmenter is None:
            return
        listeners = [c for c in self._conns.values() if c.listening]
        if listeners:
            end = max(self._eff_end(c) for c in listeners)
            max_s = max(self._eff_max(c) for c in listeners)
        else:
            end, max_s = float(self.cfg["vad"]["end_silence_ms"]), float(self.cfg["vad"]["max_s"])
        self.segmenter.set_mode(end, max_s)

    def _update_mic(self) -> None:
        want = self.state == READY and any(c.listening for c in self._conns.values())
        if want and not self._mic_open:
            try:
                self.source.open()
            except Exception as e:
                self._mic_error = f"マイクを開けませんでした: {e}"
                self._log("エラー", self._mic_error)
                self._send_all("error", {"message": self._mic_error})
                return
            self._mic_error = None
            self._mic_open = True
            if self.segmenter is not None:
                self.segmenter.reset()
            self._level_peak = 0.0
            self._level_at = self.clock()
            self._log("マイク", f"開きました（{self._input_name}）")
            self._update_tone()
        elif not want and self._mic_open:
            self._close_mic()

    def _close_mic(self) -> None:
        if not self._mic_open:
            return
        try:
            self.source.close()
        except Exception as e:
            self._log("エラー", f"マイクを閉じられませんでした: {e}")
        self._mic_open = False
        if self.segmenter is not None:
            self.segmenter.reset()
        self._speech_flag(False)
        self._update_tone()
        self._log("マイク", "閉じました")

    def _speech_flag(self, on: bool) -> None:
        if on != self._speech_on:
            self._speech_on = on
            self._send_all("speech", {"on": on})

    def _level(self, frame) -> None:
        try:
            peak = float(max(abs(float(frame.max())), abs(float(frame.min()))))
        except (AttributeError, ValueError):
            return
        self._level_peak = max(self._level_peak, peak)
        now = self.clock()
        if now - self._level_at >= LEVEL_INTERVAL_S:
            db = round(20 * math.log10(max(self._level_peak, 1e-5)), 1)
            for conn in self._conns.values():
                if conn.level:
                    conn.send("level", {"db": db})
            self._level_peak = 0.0
            self._level_at = now

    # ---- 発話 → 文字起こし ----

    def _submit_segment(self, seg) -> None:
        if self.transcriber is None:
            return
        transcriber = self.transcriber
        self._asr.submit(self._transcribe_job, transcriber, seg, self._prompt())

    def _prompt(self) -> str | None:
        """聞いている接続の前置き（重ならないもの）を、つないだ順につなぐ。無ければ None（config の前置き）。"""
        seen: list[str] = []
        for c in sorted(self._conns.values(), key=lambda c: c.id):
            if c.listening and c.prompt and c.prompt not in seen:
                seen.append(c.prompt)
        return " ".join(seen)[:PROMPT_MAX] or None

    def _transcribe_job(self, transcriber, seg, prompt=None) -> None:
        try:
            text = transcriber.transcribe(seg.pcm, prompt=prompt) if prompt else transcriber.transcribe(seg.pcm)
        except Exception as e:  # 文字起こしの失敗は知らせて続ける
            with self._lock:
                self._log("エラー", f"文字起こしに失敗しました: {e}")
                self._send_all("error", {"message": f"文字起こしに失敗しました: {e}"})
            return
        text = (text or "").strip()
        if not text or any(p in text for p in PHANTOM_PHRASES):
            return
        if prompt_echo(text, prompt):
            with self._lock:
                self._log("捨てた", "前置きの書き出しとみられる文を捨てました")
            return
        with self._lock:
            utt = {
                "id": self._next_utt,
                "text": text,
                "duration_s": round(len(seg.pcm) / 16000.0, 2),
                "cut": bool(seg.cut),
                "t": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            self._next_utt += 1
            targets = [c for c in self._conns.values() if c.listening]
            utt_record = dict(utt, clients=[c.client for c in targets])
            self.history.append(utt_record)
            del self.history[:-HISTORY_MAX]
            for conn in self._conns.values():
                if conn.listening or conn.monitor:
                    conn.send("utterance", utt)

    # ---- 聞き取り中の音 ----

    def _update_tone(self) -> None:
        want = (self._mic_open and not self._muted()
                and any(c.listening and c.tone for c in self._conns.values()))
        if want != self._tone_on:
            self._tone_set(want)
            self._status_changed()

    def _tone_set(self, on: bool) -> None:
        self._tone_on = on
        if self.tone is None:
            return
        try:
            self.tone.set(on)
        except Exception as e:
            self._log("エラー", f"聞き取り中の音を{'鳴らせ' if on else '止められ'}ませんでした: {e}")

    def _safe(self, fn) -> None:
        try:
            fn()
        except Exception as e:
            self._log("エラー", f"聞き取り中の音: {e}")

    # ---- 読み上げの進み ----

    def _muted(self) -> bool:
        return self._current is not None or bool(self._queue) or self._echo_until is not None

    def _begin_mute(self) -> None:
        """読み上げの前に、途中まで聞いた発話を捨てる。"""
        if self.segmenter is not None and self._mic_open:
            self.segmenter.reset()
        self._speech_flag(False)

    def _cancel_speech(self, echo: bool) -> None:
        dropped = ([self._current] if self._current is not None else []) + self._queue
        playing = self._current is not None
        self._queue = []
        self._current = None
        self._play_until = None
        if self._echo_item is not None:
            self._send_all("spoken", {"id": self._echo_item.id, "interrupted": False})
            self._echo_item = None
        if playing:
            try:
                self.player.stop()
            except Exception:
                pass
        for item in dropped:
            self._send_all("spoken", {"id": item.id, "interrupted": True})
        if echo and playing:
            # 止めた直後の部屋の響きも捨てる
            self._echo_until = self.clock() + float(self.cfg["tts"]["echo_tail_s"])
        elif not echo:
            self._echo_until = None

    def _speech_tick(self) -> None:
        now = self.clock()
        if self._current is not None and now >= self._play_until and not self.player.busy():
            item, self._current, self._play_until = self._current, None, None
            if self._queue:
                self._send_all("spoken", {"id": item.id, "interrupted": False})
            else:
                self._echo_until = now + float(self.cfg["tts"]["echo_tail_s"])
                self._echo_item = item
                self._status_changed()

        if self._current is None and self._queue:
            head = self._queue[0]
            if head.path is None:
                if head.future is None:
                    head.future = self._tts.submit(self.speaker.synth, head.text)
                if head.future.done():
                    try:
                        head.path = head.future.result()
                    except Exception as e:
                        self._queue.pop(0)
                        self._log("エラー", f"読み上げの WAV を作れませんでした: {e}")
                        self._send_all("error", {"message": f"読み上げの WAV を作れませんでした: {e}"})
                        self._send_all("spoken", {"id": head.id, "interrupted": True})
                        if not self._queue:
                            self._echo_until = now
                            self._status_changed()
                        return
            if head.path is not None:
                self._queue.pop(0)
                if self._echo_item is not None:
                    self._send_all("spoken", {"id": self._echo_item.id, "interrupted": False})
                    self._echo_item = None
                self._echo_until = None
                try:
                    duration = float(self.player.play(head.path))
                except Exception as e:
                    self._log("エラー", f"読み上げを鳴らせませんでした: {e}")
                    self._send_all("error", {"message": f"読み上げを鳴らせませんでした: {e}"})
                    self._send_all("spoken", {"id": head.id, "interrupted": True})
                    if not self._queue:
                        self._echo_until = now
                    return
                self._current = head
                self._play_until = now + duration
                self._send_all("speak_start", {"id": head.id, "text": head.text, "client": head.client})

        if (self._echo_until is not None and now >= self._echo_until
                and self._current is None and not self._queue):
            self._echo_until = None
            if self._echo_item is not None:
                self._send_all("spoken", {"id": self._echo_item.id, "interrupted": False})
                self._echo_item = None
            if self.segmenter is not None and self._mic_open:
                self.segmenter.reset()
