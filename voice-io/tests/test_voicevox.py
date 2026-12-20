"""VOICEVOX の声と、無いときに Windows の声へ切り替える部分（偽の VOICEVOX のサーバーで試す）。"""
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import numpy as np
import soundfile as sf

from voiceio.tts import Speaker, VoiceChooser, VoicevoxEngine


def _wav_bytes(seconds=0.2, sr=24000) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.zeros(int(seconds * sr), np.float32), sr, format="WAV")
    return buf.getvalue()


class FakeVoicevox:
    def __init__(self):
        self.calls = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, body, ctype="application/json"):
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                u = urlsplit(self.path)
                outer.calls.append(("GET", u.path, {}))
                if u.path == "/version":
                    self._send(b'"0.25.0"')
                elif u.path == "/speakers":
                    self._send(json.dumps([
                        {"name": "四国めたん", "styles": [{"name": "ノーマル", "id": 2}]},
                        {"name": "ずんだもん", "styles": [{"name": "あまあま", "id": 1}, {"name": "ノーマル", "id": 3}]},
                        {"name": "春日部つむぎ", "styles": [{"name": "ノーマル", "id": 8}]},
                    ]).encode("utf-8"))

            def do_POST(self):
                u = urlsplit(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                outer.calls.append(("POST", u.path, q, body))
                if u.path == "/audio_query":
                    self._send(json.dumps({"speedScale": 1.0, "accent_phrases": []}).encode("utf-8"))
                elif u.path == "/synthesis":
                    self._send(_wav_bytes(), "audio/wav")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_voicevox_picks_speaker_style_and_synthesizes(tmp_path):
    fake = FakeVoicevox()
    try:
        vv = VoicevoxEngine(fake.url, "ずんだもん", "ノーマル", speed=1.2)
        assert vv.alive()
        out = tmp_path / "a.wav"
        vv.synth("こんにちは", out)
        assert sf.info(str(out)).samplerate == 24000
        posts = [c for c in fake.calls if c[0] == "POST"]
        assert posts[0][1] == "/audio_query" and posts[0][2] == {"text": "こんにちは", "speaker": "3"}
        assert posts[1][1] == "/synthesis" and json.loads(posts[1][3])["speedScale"] == 1.2
        assert vv.describe() == "VOICEVOX:ずんだもん（ノーマル）"
    finally:
        fake.close()


def test_chooser_switches_to_voicevox_and_caches_by_voice(tmp_path):
    fake = FakeVoicevox()
    try:
        chooser = VoiceChooser({"engine": "voicevox", "voicevox_url": fake.url, "voicevox_speaker": "春日部つむぎ"})
        assert chooser.name == "sapi"
        chooser.check()
        assert chooser.name == "voicevox" and chooser.notice is None
        speaker = Speaker(chooser, tmp_path / "cache")
        p1 = speaker.synth("テスト")
        assert speaker.synth("テスト") == p1  # 2 回目はキャッシュ
        assert chooser.describe() == "VOICEVOX:春日部つむぎ（ノーマル）"
    finally:
        fake.close()


def test_chooser_falls_back_when_voicevox_is_missing(tmp_path, monkeypatch):
    chooser = VoiceChooser({"engine": "voicevox", "voicevox_url": "http://127.0.0.1:9",
                            "voicevox_engine_path": str(tmp_path / "none.exe")})
    monkeypatch.setattr("voiceio.tts.voicevox_engine_paths", lambda configured="": [tmp_path / "none.exe"])
    chooser.check(wait_s=0)
    assert chooser.name == "sapi" and "Windows の声" in chooser.notice


def test_chooser_starts_engine_once_it_is_installed(tmp_path, monkeypatch):
    exe = tmp_path / "vv-engine" / "run.exe"
    started = []
    chooser = VoiceChooser({"engine": "voicevox", "voicevox_url": "http://127.0.0.1:9"},
                           popen=lambda *a, **k: started.append(a[0]))
    monkeypatch.setattr("voiceio.tts.voicevox_engine_paths", lambda configured="": [exe])
    chooser.check(wait_s=0)
    assert started == []  # まだ入っていない
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    chooser.check(wait_s=0)
    chooser.check(wait_s=0)
    assert started == [[str(exe)]]  # 入れた後の最初の確かめで 1 回だけ起動する


def test_engine_paths_include_vvpp_engine(tmp_path, monkeypatch):
    from voiceio.tts import voicevox_engine_paths

    exe = tmp_path / "voicevox" / "vvpp-engines" / "VOICEVOX_Engine+abc" / "run.exe"
    other = tmp_path / "voicevox" / "vvpp-engines" / "VOICEVOX_Nemo_Engine+def" / "run.exe"
    for f in (exe, other):
        f.parent.mkdir(parents=True)
        f.write_bytes(b"")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    paths = voicevox_engine_paths()
    assert exe in paths and other not in paths
