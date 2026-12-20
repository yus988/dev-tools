"""HTTP の API と守り（127.0.0.1、ポートは空いているものを使う）。"""
import http.client
import json
import socket
import time

import pytest

from voiceio.server import BODY_MAX, VoiceServer

from conftest import Rig, frame


@pytest.fixture
def rig(cfg, home):
    r = Rig(cfg, home, texts=["一番 はってんよんご"]).ready()
    r.engine._devices = lambda: {"inputs": [{"index": 1, "name": "mic"}], "outputs": []}
    yield r
    r.engine.shutdown()


@pytest.fixture
def server(rig):
    srv = VoiceServer(rig.engine, 0)
    srv.start()
    yield srv
    srv.stop()


def request(srv, method, path, body=None, headers=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    conn.request(method, path, body=data, headers=headers or {})
    res = conn.getresponse()
    text = res.read().decode("utf-8")
    out = (res.status, text, dict(res.getheaders()))
    conn.close()
    return out


OK = {"X-VoiceIO": "1", "Content-Type": "application/json"}


def test_info_status_page_and_client(server):
    code, body, _ = request(server, "GET", "/api/info")
    info = json.loads(body)
    assert code == 200 and info["app"] == "voice-io" and info["version"] == "test"
    assert set(info) == {"app", "version", "branch", "commit", "dirty"}
    code, body, _ = request(server, "GET", "/api/status")
    status = json.loads(body)
    for key in ("state", "error", "notice", "mic_open", "input_device", "output_device",
                "listeners", "clients", "speaking", "version", "title"):
        assert key in status
    code, page, headers = request(server, "GET", "/")
    assert code == 200 and "<title>voice-io test</title>" in page and "text/html" in headers["Content-Type"]
    code, js, headers = request(server, "GET", "/client.js")
    assert code == 200 and "VoiceIO" in js and "javascript" in headers["Content-Type"]
    code, body, _ = request(server, "GET", "/api/devices")
    assert json.loads(body)["inputs"] == [{"index": 1, "name": "mic"}]
    assert request(server, "GET", "/nothing")[0] == 404


def test_host_must_be_loopback_with_port(server):
    assert request(server, "GET", "/api/status", headers={"Host": "evil.example"})[0] == 403
    assert request(server, "GET", "/api/status", headers={"Host": "127.0.0.1"})[0] == 403
    assert request(server, "POST", "/api/stop-speaking", {}, dict(OK, Host="evil.example"))[0] == 403
    assert request(server, "GET", "/api/status", headers={"Host": f"localhost:{server.port}"})[0] == 200


def test_origin_rules(server):
    code, _, headers = request(server, "GET", "/api/status", headers={"Origin": "http://localhost:5173"})
    assert code == 200 and headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
    code, _, headers = request(server, "POST", "/api/stop-speaking", {},
                               dict(OK, Origin="http://127.0.0.1:8080"))
    assert code == 200 and headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:8080"
    for bad in ("http://evil.example", "https://localhost:5173", "http://pc.tailnet.ts.net", "null"):
        assert request(server, "GET", "/api/status", headers={"Origin": bad})[0] == 403
        assert request(server, "POST", "/api/stop-speaking", {}, dict(OK, Origin=bad))[0] == 403


def test_post_needs_header(server, rig):
    assert request(server, "POST", "/api/speak", {"text": "はい"}, {"Content-Type": "application/json"})[0] == 403
    assert request(server, "POST", "/api/speak", {"text": "はい"}, dict(OK, **{"X-VoiceIO": "0"}))[0] == 403
    assert rig.tts.texts == []


def test_options_preflight(server):
    code, _, headers = request(server, "OPTIONS", "/api/speak", headers={
        "Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-voiceio"})
    assert code == 204
    assert headers["Access-Control-Allow-Origin"] == "http://localhost:3000"
    assert "X-VoiceIO" in headers["Access-Control-Allow-Headers"]
    assert "POST" in headers["Access-Control-Allow-Methods"]
    assert request(server, "OPTIONS", "/api/speak", headers={"Origin": "http://evil.example"})[0] == 403
    assert request(server, "OPTIONS", "/api/speak")[0] == 403


def test_body_limit(server, rig):
    big = json.dumps({"text": "あ" * (BODY_MAX // 2)}).encode("utf-8")
    assert len(big) > BODY_MAX
    code, body, _ = request(server, "POST", "/api/speak", raw=big, headers=OK)
    assert code == 413
    # 断った後も同じサーバーは答える
    assert request(server, "GET", "/api/status")[0] == 200
    # 上限を超える本文は、守りで断るときも読み終えてから返す（接続を切らない）
    code, _, _ = request(server, "POST", "/api/speak", raw=big, headers={"Content-Type": "application/json"})
    assert code == 403
    assert rig.tts.texts == []


def test_bad_requests(server):
    assert request(server, "POST", "/api/speak", raw=b"{bad", headers=OK)[0] == 400
    assert request(server, "POST", "/api/speak", {"text": ""}, OK)[0] == 400
    assert request(server, "POST", "/api/listen", {"conn": 999, "on": True}, OK)[0] == 404
    assert request(server, "POST", "/api/listen", {"conn": 1, "on": "yes"}, OK)[0] == 400
    assert request(server, "POST", "/api/listen", {"conn": 1, "on": True, "end_silence_ms": 5}, OK)[0] == 400
    assert request(server, "POST", "/api/listen", {"conn": 1, "on": True, "tone": "yes"}, OK)[0] == 400
    assert request(server, "POST", "/api/prepare", {"texts": "はい"}, OK)[0] == 400


def test_speak_prepare_config(server, rig):
    code, body, _ = request(server, "POST", "/api/speak", {"text": "試しです", "client": "t"}, OK)
    assert code == 200 and isinstance(json.loads(body)["id"], int)
    assert rig.tts.texts == ["試しです"]
    code, body, _ = request(server, "POST", "/api/prepare", {"texts": ["はい", "いいえ"]}, OK)
    assert code == 200 and json.loads(body)["count"] == 2
    assert rig.tts.texts == ["試しです", "はい", "いいえ"]
    code, body, _ = request(server, "POST", "/api/config", {"voice": "Ayumi"}, OK)
    assert code == 200 and json.loads(body)["voice"] == "Ayumi"
    assert rig.persisted[-1] == {"tts": {"voice": "Ayumi"}}


class Sse:
    """SSE を読む小さな道具。"""

    def __init__(self, srv, query="client=test"):
        self.conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
        self.conn.request("GET", f"/api/events?{query}")
        self.sock = self.conn.sock
        self.res = self.conn.getresponse()
        assert self.res.status == 200
        assert self.res.getheader("Content-Type").startswith("text/event-stream")

    def next(self, kind: str, timeout: float = 5.0):
        end = time.monotonic() + timeout
        event = None
        while time.monotonic() < end:
            line = self.res.fp.readline().decode("utf-8").rstrip("\r\n")
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: ") and event is not None:
                if event == kind:
                    return json.loads(line[6:])
                event = None
        raise AssertionError(f"{kind} が届きません")

    def close(self):
        self.sock.shutdown(socket.SHUT_RDWR)
        self.sock.close()
        self.res.close()


def test_sse_hello_listen_and_utterance(server, rig):
    sse = Sse(server, "client=fit-lab&level=1")
    hello = sse.next("hello")
    conn = hello["conn"]
    assert hello["status"]["state"] == "ready"
    code, _, _ = request(server, "POST", "/api/listen", {"conn": conn, "on": True, "end_silence_ms": 600, "tone": True}, OK)
    assert code == 200
    status = sse.next("status")
    assert status["listeners"] == [{"conn": conn, "client": "fit-lab", "end_silence_ms": 600.0, "max_s": 20.0, "prompt": None,
                                    "tone": True}]
    assert status["tone"] is True and rig.tone.on
    assert rig.source.is_open
    rig.engine.feed(frame(0.5))
    rig.engine.feed(frame(1.0))
    utt = sse.next("utterance")
    assert utt["text"] == "一番 はってんよんご"
    sse.close()
    # 接続が切れたら、その接続の「聞く」は消え、マイクを閉じる
    end = time.monotonic() + 5
    while time.monotonic() < end and rig.engine.connection_count():
        time.sleep(0.05)
    assert rig.engine.connection_count() == 0
    assert not rig.source.is_open


def test_second_server_on_same_port_fails(server, rig):
    with pytest.raises(OSError):
        VoiceServer(rig.engine, server.port)
