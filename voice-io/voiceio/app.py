"""常駐のプロセス（python -m voiceio）。

起動の順: 依存の確かめ → HTTP（ポートが使えなければ二重起動とみなして終わる）
→ モデルの読み込みと温め（別のスレッド。その間も接続と listen を受ける。state は starting）→ ready。
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
import threading
import time
from pathlib import Path

from .config import data_dir, load_config, update_config_file
from .version import TOOL_ROOT

REQ_HASH_FILE = ".vio-req-hash"


def ensure_requirements(root: Path = TOOL_ROOT) -> None:
    """requirements.txt の hash を .venv\\.vio-req-hash と比べ、違えば pip install -r してから進む。"""
    venv = root / ".venv"
    req = root / "requirements.txt"
    if not req.exists() or Path(sys.prefix).resolve() != venv.resolve():
        return
    digest = hashlib.sha256(req.read_bytes()).hexdigest()
    stamp = venv / REQ_HASH_FILE
    if stamp.exists() and stamp.read_text(encoding="utf-8").strip() == digest:
        return
    python = venv / "Scripts" / "python.exe"
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    subprocess.run([str(python if python.exists() else sys.executable), "-m", "pip", "install", "-q",
                    "-r", str(req)], check=True, creationflags=flags)
    stamp.write_text(digest, encoding="utf-8")


def load_models(engine, cfg: dict) -> None:
    """文字起こしと声の区切りのモデルを読み、温めてから ready にする（別のスレッドで呼ぶ）。"""
    from .asr import ModelNotFound, Transcriber, find_asr_model, find_vad_model
    from .vad import Segmenter, SileroVad

    try:
        asr_path = find_asr_model(cfg["asr"]["model"])
        vad_path = find_vad_model(cfg["vad"]["model"])
        transcriber = Transcriber(asr_path, cfg["asr"]["language"], prompt=cfg["asr"].get("prompt") or None)
        transcriber.warm_up()
        segmenter = Segmenter(SileroVad(str(vad_path)), cfg["vad"])
    except ModelNotFound as e:
        engine.fail(str(e))
        return
    except Exception as e:
        engine.fail(f"起動に失敗しました: {e}")
        return
    engine.attach(transcriber, segmenter)
    engine.ready()


def _say(text: str) -> None:
    # pythonw では標準出力が無い
    if sys.stdout is not None:
        print(text, flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voiceio", description="voice-io（声のエンジン）")
    ap.add_argument("--home", help="データの置き場（既定 %%USERPROFILE%%\\.voice-io、環境変数 VOICE_IO_HOME）")
    ap.add_argument("--port", type=int, help="待ち受けのポート（既定は config.json の server.port。0 で空きのポート）")
    ap.add_argument("--exit-when-idle", type=float, metavar="MIN",
                    help="つないでいるツールが無いまま、この分数たったら終わる")
    ap.add_argument("--source", default="mic", help="mic（既定）か wav:<file>（16 kHz mono。試験用）")
    ap.add_argument("--player", default="sound", choices=["sound", "null"], help="null は鳴らさない（試験用）")
    ap.add_argument("--no-deps-check", action="store_true", help="requirements.txt の確かめを飛ばす")
    args = ap.parse_args(argv)

    if not args.no_deps_check:
        ensure_requirements()

    from .audio import MicSource, WavStreamSource, list_devices, resolve_device
    from .engine import Engine
    from .logbook import LogBook
    from .server import VoiceServer
    from .tone import NullTone, SoundDeviceTone
    from .tts import NullPlayer, SoundDevicePlayer, Speaker, VoiceChooser
    from .version import VersionWatch

    home = data_dir(args.home)
    cfg = load_config(home)
    log = LogBook(home)

    def safe_devices() -> dict:
        try:
            return list_devices()
        except Exception:
            return {"inputs": [], "outputs": []}

    def resolve_input(value):
        return resolve_device(value, safe_devices()["inputs"])

    def resolve_output(value):
        return resolve_device(value, safe_devices()["outputs"])

    notices: list[str] = []
    if args.source.startswith("wav:"):
        source = WavStreamSource.from_file(args.source[4:])
    elif args.source == "mic":
        try:
            source = MicSource(resolve_input(cfg["audio"]["input_device"]))
        except ValueError as e:
            source = MicSource(None)
            notices.append(f"{e}。Windows の既定のマイクを使います。")
    else:
        ap.error("--source は mic か wav:<file> にしてください")
        return 2

    if args.player == "null":
        player = NullPlayer()
    else:
        try:
            player = SoundDevicePlayer(resolve_output(cfg["audio"]["output_device"]))
        except ValueError as e:
            player = SoundDevicePlayer(None)
            notices.append(f"{e}。Windows の既定のスピーカーを使います。")
    if args.player == "null":
        tone = NullTone()
    else:
        tone = SoundDeviceTone(player.device, cfg["tone"]["frequency"], cfg["tone"]["volume"])

    watch = VersionWatch()
    voices = VoiceChooser(cfg["tts"], log=lambda kind, text: log.write(kind, text))
    engine = Engine(cfg, source, Speaker(voices, home / "cache"), player, log,
                    meta=watch.meta, devices=safe_devices,
                    persist=lambda changes: update_config_file(home, changes),
                    resolve_input=resolve_input, resolve_output=resolve_output, tone=tone)
    engine.notice = " ".join(notices) or None

    stop = threading.Event()
    port = int(cfg["server"]["port"]) if args.port is None else args.port
    try:
        server = VoiceServer(engine, port, on_shutdown=stop.set)
    except OSError:
        _say(f"ポート {port} が使われています。すでに動いているとみなして終わります。")
        return 0
    server.start()
    url = f"http://127.0.0.1:{server.port}/"
    log.write("起動", f"{watch.meta()['title']} 状態のページ {url}")
    _say(f"voice-io: {url}")

    threading.Thread(target=load_models, args=(engine, cfg), daemon=True).start()

    def watch_voices() -> None:
        # VOICEVOX を確かめる（起動時と、その後 60 秒ごと。入れた・起動したら切り替える）
        while not stop.is_set():
            voices.check()
            engine.set_tts_notice(voices.notice)
            stop.wait(60)

    threading.Thread(target=watch_voices, daemon=True).start()
    reader = threading.Thread(target=engine.run, args=(stop,), daemon=True)
    reader.start()

    try:
        while not stop.wait(0.5):
            if args.exit_when_idle is not None:
                since = engine.idle_since()
                if since is not None and time.monotonic() - since >= args.exit_when_idle * 60:
                    log.write("終了", "つないでいるツールが無いので終わります")
                    break
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        reader.join(timeout=2)
        engine.shutdown()
        voices.close()
        server.stop()
        log.write("終了", "止めました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
