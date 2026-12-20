// voice-io のクライアント（GET /client.js で配る）。
// <script src="http://127.0.0.1:47840/client.js"></script> で読み、VoiceIO.connect({...}) でつなぐ。
// EventSource は切れると自分でつなぎ直し、つなぎ直すたびに求めた listen を送り直す。
(function () {
  "use strict";

  function scriptOrigin() {
    try {
      const src = document.currentScript && document.currentScript.src;
      if (src) return new URL(src).origin;
    } catch (e) { /* 既定へ */ }
    return "http://127.0.0.1:47840";
  }

  const VoiceIO = {
    base: scriptOrigin(),
    connect: connect,
  };

  function call(cb, ...args) {
    if (typeof cb !== "function") return;
    try { cb(...args); } catch (e) { console.error("[voice-io]", e); }
  }

  async function post(path, body) {
    const res = await fetch(VoiceIO.base + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-VoiceIO": "1" },
      body: JSON.stringify(body || {}),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
    return data;
  }

  // opts: client, level, monitor, onUtterance, onSpeech, onSpeak, onStatus, onLevel, onConnection, onError
  function connect(opts) {
    opts = opts || {};
    const want = { on: false, endSilenceMs: undefined, maxS: undefined, prompt: undefined, tone: false };
    let es = null;
    let conn = null;
    let connected = false;
    let closed = false;
    let retryTimer = null;

    function setConnected(ok) {
      if (ok === connected) return;
      connected = ok;
      call(opts.onConnection, ok);
    }

    function sendListen() {
      if (conn == null) return Promise.resolve();
      const body = { conn: conn, on: want.on };
      if (want.on && want.endSilenceMs != null) body.end_silence_ms = want.endSilenceMs;
      if (want.on && want.maxS != null) body.max_s = want.maxS;
      if (want.on && want.prompt) body.prompt = want.prompt;
      if (want.on && want.tone) body.tone = true;
      return post("/api/listen", body).catch((e) => call(opts.onError, e.message));
    }

    function on(name, handler) {
      es.addEventListener(name, (ev) => {
        let data = null;
        try { data = JSON.parse(ev.data); } catch (e) { return; }
        handler(data);
      });
    }

    function open() {
      if (closed) return;
      let url = VoiceIO.base + "/api/events?client=" + encodeURIComponent(opts.client || "unknown");
      if (opts.level) url += "&level=1";
      if (opts.monitor) url += "&monitor=1";
      es = new EventSource(url);
      on("hello", (d) => {
        conn = d.conn;
        setConnected(true);
        call(opts.onStatus, d.status);
        if (want.on) sendListen();
      });
      on("status", (d) => call(opts.onStatus, d));
      on("utterance", (d) => call(opts.onUtterance, d));
      on("speech", (d) => call(opts.onSpeech, !!d.on));
      on("speak_start", (d) => call(opts.onSpeak, Object.assign({ type: "start" }, d)));
      on("spoken", (d) => call(opts.onSpeak, Object.assign({ type: "end" }, d)));
      on("level", (d) => call(opts.onLevel, d.db));
      on("error", (d) => { if (d && d.message) call(opts.onError, d.message); });
      es.onerror = (ev) => {
        // サーバーが送る出来事 error（MessageEvent。data がある）は、つながりの切れではない
        if (ev && typeof ev.data === "string") return;
        conn = null;
        setConnected(false);
        // EventSource は自分でつなぎ直すが、閉じてしまったり、つなぎ直しを諦めたまま CONNECTING で
        // 止まったりする実装がある（node の EventSource で確認）。3 秒たってもつながらなければ開き直す
        if (!closed && retryTimer == null) {
          retryTimer = setTimeout(() => {
            retryTimer = null;
            if (closed || connected) return;
            es.close();
            open();
          }, 3000);
        }
      };
    }

    open();

    return {
      get conn() { return conn; },
      get connected() { return connected; },
      listen(onFlag, options) {
        options = options || {};
        want.on = !!onFlag;
        want.endSilenceMs = options.endSilenceMs;
        want.maxS = options.maxS;
        want.prompt = options.prompt;
        want.tone = !!options.tone;
        return sendListen();
      },
      async speak(text, options) {
        options = options || {};
        const data = await post("/api/speak", {
          text: text, client: opts.client || undefined, interrupt: !!options.interrupt,
        });
        return data.id;
      },
      stopSpeaking() { return post("/api/stop-speaking", {}); },
      prepare(texts) { return post("/api/prepare", { texts: texts }); },
      close() {
        closed = true;
        if (retryTimer != null) { clearTimeout(retryTimer); retryTimer = null; }
        if (es) es.close();
        conn = null;
        setConnected(false);
      },
    };
  }

  window.VoiceIO = VoiceIO;
})();
