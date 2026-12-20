"""聞き取り中の音の作り（鳴らさない。render で波形だけ作る）。"""
import numpy as np

from voiceio.tone import AMPLITUDE_LIMIT, FADE_S, SAMPLE_RATE, SoundDeviceTone, loudness_boost, tone_amplitude


def test_amplitude_is_small_and_boosts_low_pitches():
    assert tone_amplitude(392.0, 0.0) == 0.0
    a = tone_amplitude(392.0, 0.08)
    assert 0.001 < a < 0.01                      # -40 dBFS より小さい
    assert loudness_boost(1000.0) == 1.0         # 1 kHz は足さない
    assert loudness_boost(100.0) > loudness_boost(392.0) > 1.0
    assert tone_amplitude(20.0, 1.0) <= AMPLITUDE_LIMIT


def test_render_fades_in_holds_and_fades_out():
    tone = SoundDeviceTone(frequency=392.0, volume=0.08)
    full = tone_amplitude(392.0, 0.08)
    tone._target = full                          # set は出力ストリームを開くので、試験では目標だけ入れる
    fade = int(FADE_S * SAMPLE_RATE)
    head = tone.render(fade // 2)
    assert np.max(np.abs(head)) < full * 0.6     # フェードの途中
    body = tone.render(SAMPLE_RATE // 10)
    assert abs(np.max(np.abs(body)) - full) < full * 0.01
    tone._target = 0.0
    tail = tone.render(fade + 100)
    assert np.max(np.abs(tail[-100:])) == 0.0    # フェードアウトして無音
    # 区切りの間で位相がつながる（ぷつっと鳴らない）
    joined = np.concatenate([head, body])
    assert np.max(np.abs(np.diff(joined))) < full * 2 * np.pi * 392.0 / SAMPLE_RATE * 1.5
