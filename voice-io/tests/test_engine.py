"""エンジンの決まり（差し替えた声の区切り・文字起こし・読み上げ。マイクもスピーカーも使わない）。"""
from voiceio.engine import READY, STARTING

from conftest import Rig, drain, events


def kinds(evts, kind):
    return [d for e, d in evts if e == kind]


def test_mic_opens_only_while_someone_listens(cfg, home):
    rig = Rig(cfg, home)
    eng = rig.engine
    a = eng.connect("tool-a")
    b = eng.connect("tool-b")
    # 準備中は listen を受けるが、マイクは開かない
    eng.set_listen(a.id, True)
    assert eng.state == STARTING and rig.source.opens == 0 and not eng.status()["mic_open"]
    rig.ready()
    assert eng.state == READY and rig.source.is_open and rig.source.opens == 1
    eng.set_listen(b.id, True)
    assert rig.source.opens == 1  # 2 つ目では開き直さない
    eng.set_listen(a.id, False)
    assert rig.source.is_open
    eng.set_listen(b.id, False)
    assert not rig.source.is_open and rig.source.closes == 1
    assert eng.status()["mic_open"] is False


def test_disconnect_drops_listen_and_closes_mic(cfg, home):
    rig = Rig(cfg, home).ready()
    eng = rig.engine
    a = eng.connect("tool-a")
    eng.set_listen(a.id, True)
    assert rig.source.is_open
    eng.disconnect(a.id)
    assert not rig.source.is_open
    assert eng.status()["listeners"] == [] and eng.status()["clients"] == []
    try:
        eng.set_listen(a.id, True)
        raise AssertionError("切れた接続の listen は受けない")
    except KeyError:
        pass
    assert eng.idle_since() is not None


def test_utterance_goes_to_listeners_and_monitors_only(cfg, home):
    rig = Rig(cfg, home, texts=["一番 8.45"]).ready()
    eng = rig.engine
    listener = eng.connect("fit-lab")
    idle = eng.connect("other")
    monitor = eng.connect("status-page", monitor=True)
    eng.set_listen(listener.id, True)
    for c in (listener, idle, monitor):
        drain(c)
    rig.run(mark=0.5)
    rig.run(mark=1.0)
    got = events(listener, "utterance")
    assert [u["text"] for u in got] == ["一番 8.45"]
    assert set(got[0]) == {"id", "text", "duration_s", "cut", "t"} and got[0]["cut"] is False
    assert events(idle, "utterance") == []
    assert [u["text"] for u in events(monitor, "utterance")] == ["一番 8.45"]
    assert eng.recent()[-1]["clients"] == ["fit-lab"]


def test_speech_events(cfg, home):
    rig = Rig(cfg, home, texts=["はい"]).ready()
    eng = rig.engine
    a = eng.connect("a")
    eng.set_listen(a.id, True)
    drain(a)
    rig.run(mark=0.5)
    rig.run(mark=1.0)
    assert kinds(drain(a), "speech") == [{"on": True}, {"on": False}]


def test_phantom_phrase_is_not_sent(cfg, home):
    rig = Rig(cfg, home, texts=["ご視聴ありがとうございました", ""]).ready()
    eng = rig.engine
    a = eng.connect("a")
    eng.set_listen(a.id, True)
    rig.run(mark=1.0)
    rig.run(mark=1.0)
    assert events(a, "utterance") == []


def test_mic_audio_is_dropped_while_speaking_and_echo_tail(cfg, home):
    rig = Rig(cfg, home, texts=["自分の声", "次の命令"], speak_seconds=1.0).ready()
    eng = rig.engine
    a = eng.connect("a")
    eng.set_listen(a.id, True)
    drain(a)
    sid = eng.speak("記録しました", client="a")
    evts = drain(a)
    assert kinds(evts, "speak_start") == [{"id": sid, "text": "記録しました", "client": "a"}]
    assert eng.status()["speaking"] is True
    rig.run(0.3)
    rig.run(mark=1.0)          # 鳴らしている間の発話は捨てる
    rig.run(0.8)               # 1.0 秒の読み上げが終わり、echo_tail（0.4 秒）の途中
    rig.run(mark=1.0)          # echo_tail の間の発話も捨てる
    evts = drain(a)
    assert kinds(evts, "utterance") == []
    assert kinds(evts, "spoken") == []
    rig.run(0.5)               # echo_tail が過ぎた
    evts = drain(a)
    assert kinds(evts, "spoken") == [{"id": sid, "interrupted": False}]
    rig.run(mark=1.0)
    texts = [u["text"] for u in events(a, "utterance")]
    # 捨てた発話は文字起こしにも回らないので、最初の文が次の発話に出る
    assert texts == ["自分の声"]
    assert eng.status()["speaking"] is False
    assert rig.player.played and abs(rig.player.played[0][1] - 1.0) < 0.01


def test_speak_queue_plays_in_order(cfg, home):
    rig = Rig(cfg, home, speak_seconds=0.5).ready()
    eng = rig.engine
    a = eng.connect("a")
    drain(a)
    first = eng.speak("一つ目")
    second = eng.speak("二つ目")
    assert [d["id"] for d in events(a, "speak_start")] == [first]
    rig.run(0.6)
    evts = drain(a)
    assert kinds(evts, "spoken") == [{"id": first, "interrupted": False}]
    assert [d["id"] for d in kinds(evts, "speak_start")] == [second]
    rig.run(1.0)
    assert kinds(drain(a), "spoken") == [{"id": second, "interrupted": False}]
    assert rig.tts.texts == ["一つ目", "二つ目"]


def test_interrupt_clears_queue_and_stops_playback(cfg, home):
    rig = Rig(cfg, home, speak_seconds=2.0).ready()
    eng = rig.engine
    a = eng.connect("a")
    first = eng.speak("長い読み上げ")
    queued = eng.speak("待っている読み上げ")
    drain(a)
    new = eng.speak("割り込み", interrupt=True)
    evts = drain(a)
    assert kinds(evts, "spoken") == [{"id": first, "interrupted": True}, {"id": queued, "interrupted": True}]
    assert [d["id"] for d in kinds(evts, "speak_start")] == [new]
    assert rig.player.stops == 1
    assert "待っている読み上げ" not in rig.tts.texts


def test_stop_speaking_keeps_echo_tail(cfg, home):
    rig = Rig(cfg, home, texts=["響き", "あとの命令"], speak_seconds=2.0).ready()
    eng = rig.engine
    a = eng.connect("a")
    eng.set_listen(a.id, True)
    sid = eng.speak("止める読み上げ")
    drain(a)
    eng.stop_speaking()
    assert kinds(drain(a), "spoken") == [{"id": sid, "interrupted": True}]
    assert eng.status()["speaking"] is False
    rig.run(mark=1.0)          # 止めた直後の echo_tail の間は捨てる
    assert events(a, "utterance") == []
    rig.run(0.5)
    rig.run(mark=1.0)
    assert [u["text"] for u in events(a, "utterance")] == ["響き"]


def test_end_silence_is_max_of_listeners(cfg, home):
    rig = Rig(cfg, home).ready()
    eng = rig.engine
    a = eng.connect("a")
    b = eng.connect("b")
    eng.set_listen(a.id, True, end_silence_ms=500)
    assert rig.segmenter.mode == (500.0, 20.0)
    eng.set_listen(b.id, True, end_silence_ms=1200, max_s=30)
    assert rig.segmenter.mode == (1200.0, 30.0)
    eng.set_listen(b.id, True)  # 求めの無い接続は既定（700 ms）として数える
    assert rig.segmenter.mode == (700.0, 20.0)
    eng.set_listen(b.id, False)
    assert rig.segmenter.mode == (500.0, 20.0)
    listeners = eng.status()["listeners"]
    assert listeners == [{"conn": a.id, "client": "a", "end_silence_ms": 500.0, "max_s": 20.0, "prompt": None, "tone": False}]


def test_level_only_to_level_connections(cfg, home):
    rig = Rig(cfg, home).ready()
    eng = rig.engine
    meter = eng.connect("page", level=True)
    plain = eng.connect("tool")
    eng.set_listen(plain.id, True)
    drain(meter)
    drain(plain)
    rig.run(0.5)
    assert len(events(meter, "level")) >= 3
    assert events(plain, "level") == []


def test_hello_and_status_events(cfg, home):
    rig = Rig(cfg, home)
    eng = rig.engine
    a = eng.connect("a")
    hello = events(a, "hello")
    assert hello and hello[0]["conn"] == a.id and hello[0]["status"]["state"] == STARTING
    rig.ready()
    statuses = events(a, "status")
    assert statuses and statuses[-1]["state"] == READY and statuses[-1]["title"] == "voice-io test"


def test_update_config_reopens_mic_and_persists(cfg, home):
    rig = Rig(cfg, home).ready()
    eng = rig.engine
    a = eng.connect("a")
    eng.set_listen(a.id, True)
    eng.update_config(input_device="USB", voice="Ayumi")
    assert rig.source.device == 7 and rig.source.opens == 2 and rig.source.closes == 1
    assert rig.tts.voice_hint == "Ayumi"
    assert rig.persisted == [{"audio": {"input_device": "USB"}, "tts": {"voice": "Ayumi"}}]
    assert eng.status()["input_setting"] == "USB"


def test_fail_reports_error(cfg, home):
    rig = Rig(cfg, home)
    eng = rig.engine
    a = eng.connect("a")
    eng.set_listen(a.id, True)
    drain(a)
    eng.fail("モデルがありません")
    evts = drain(a)
    assert kinds(evts, "error") == [{"message": "モデルがありません"}]
    assert eng.status()["state"] == "error" and not rig.source.is_open


def test_listener_prompts_are_joined_for_transcription(cfg, home):
    rig = Rig(cfg, home, texts=["a", "b", "c"]).ready()
    eng = rig.engine
    fit = eng.connect("fit-lab")
    sec = eng.connect("voice-secretary")
    eng.set_listen(fit.id, True, prompt="1番 8.45。V2。")
    eng.set_listen(sec.id, True)
    rig.run(mark=0.5)
    rig.run(mark=1.0)
    eng.set_listen(sec.id, True, prompt="クロード")
    rig.run(mark=0.5)
    rig.run(mark=1.0)
    eng.set_listen(fit.id, False)
    eng.set_listen(sec.id, True)
    rig.run(mark=0.5)
    rig.run(mark=1.0)
    assert rig.transcriber.prompts == ["1番 8.45。V2。", "1番 8.45。V2。 クロード", None]
    assert eng.status()["listeners"][0]["prompt"] is None


def test_prompt_echo_is_dropped(cfg, home):
    from voiceio.engine import prompt_echo

    p = "1番 8.45。V2。取り消し。次。12番。13番。"
    assert prompt_echo("13番。12番。12番。12番。13番。13番。13番。 curated。", p)
    assert prompt_echo("6番。12番。13番。", p)
    assert not prompt_echo("8番。V1。", p)
    assert not prompt_echo("1番 8.45。", p)
    assert not prompt_echo("明日の予定を教えて。それとメールも見て。以上。", None)
    rig = Rig(cfg, home, texts=["12番。13番。12番。", "8番。V1。"]).ready()
    eng = rig.engine
    c = eng.connect("fit-lab")
    eng.set_listen(c.id, True, prompt=p)
    rig.run(mark=0.5)
    rig.run(mark=1.0)
    rig.run(mark=0.5)
    rig.run(mark=1.0)
    assert [u["text"] for u in events(c, "utterance")] == ["8番。V1。"]


def test_tone_only_while_a_tone_listener_hears(cfg, home):
    rig = Rig(cfg, home)
    eng = rig.engine
    a = eng.connect("secretary")
    b = eng.connect("fit-lab")
    eng.set_listen(a.id, True, tone=True)
    assert rig.tone.changes == []  # 準備中はマイクが開かないので鳴らさない
    rig.ready()
    assert rig.tone.on and eng.status()["tone"] is True
    assert eng.status()["listeners"][0]["tone"] is True
    eng.set_listen(b.id, True)  # tone を求めない接続が増えても鳴らしたまま
    assert rig.tone.changes == [True]
    eng.set_listen(a.id, True)  # 同じ接続が tone なしで聞き直したら止める（マイクは開いたまま）
    assert rig.tone.changes == [True, False] and rig.source.is_open
    eng.set_listen(a.id, True, tone=True)
    eng.disconnect(a.id)        # 接続が切れたら止める
    assert rig.tone.changes == [True, False, True, False]


def test_tone_stops_while_speaking_and_echo_tail(cfg, home):
    rig = Rig(cfg, home, speak_seconds=1.0).ready()
    eng = rig.engine
    a = eng.connect("secretary")
    eng.set_listen(a.id, True, tone=True)
    assert rig.tone.on
    eng.speak("はい", client="secretary")
    assert not rig.tone.on      # 読み上げの前に止める
    rig.run(1.2)                # 1.0 秒の読み上げが終わり、echo_tail（0.4 秒）の途中
    assert not rig.tone.on
    rig.run(0.3)                # echo_tail が過ぎたら鳴らし直す
    assert rig.tone.on
    eng.set_listen(a.id, False)
    assert not rig.tone.on and not rig.source.is_open
    assert rig.tone.changes == [True, False, True, False]


def test_tone_follows_output_device_change(cfg, home):
    rig = Rig(cfg, home).ready()
    eng = rig.engine
    a = eng.connect("secretary")
    eng.set_listen(a.id, True, tone=True)
    eng.player.device = None
    eng.update_config(output_device="2")
    assert rig.tone.device is None or rig.tone.device == eng.player.device
    assert rig.tone.closed == 1 and rig.tone.on  # 閉じて、新しい機器で鳴らし直す
    eng.shutdown()
    assert rig.tone.closed == 2
