// 状態のページ。自分も client.js で 1 本の接続を持ち（monitor で聞き取った文をすべて受ける）、
// 「試しに聞く」でその接続の listen を切り替える。
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const STATE = { starting: "準備中", ready: "準備完了", error: "エラー" };
  let listening = false;
  let lastStatus = null;

  function banner(id, text, kind) {
    const el = $(id);
    el.textContent = text || "";
    el.className = "banner" + (text ? " " + kind : "");
  }

  function pill(id, on, onText, offText) {
    const el = $(id);
    el.textContent = on ? onText : offText;
    el.classList.toggle("on", !!on);
  }

  function render(s) {
    if (!s) return;
    lastStatus = s;
    document.title = s.title;
    $("title").textContent = s.title;
    $("dirty").classList.toggle("on", !!s.dirty);
    $("state").textContent = STATE[s.state] || s.state;
    pill("mic", s.mic_open, "マイク: 開", "マイク: 閉");
    pill("speaking", s.speaking, "読み上げ: 中", "読み上げ: なし");
    banner("stale", s.stale ? "新しいコードがあります。voice-io を開き直してください。" : "", "warn");
    banner("notice", s.notice, "warn");
    banner("error", s.error ? "エラー: " + s.error : "", "err");
    selectValue("input", s.input_setting);
    selectValue("output", s.output_setting);
    const ul = $("clients");
    const items = (s.clients || []).map((c) => {
      const li = document.createElement("li");
      const mine = vio && c.conn === vio.conn ? "（このページ）" : "";
      li.textContent = c.client + mine + (c.listening ? "　聞いている" : "");
      return li;
    });
    if (!items.length) {
      const li = document.createElement("li");
      li.className = "empty";
      li.textContent = "（つないでいるツールはありません）";
      items.push(li);
    }
    ul.replaceChildren(...items);
  }

  function selectValue(id, value) {
    const sel = $(id);
    if (document.activeElement === sel) return;
    const v = value == null ? "" : String(value);
    if ([...sel.options].some((o) => o.value === v)) sel.value = v;
  }

  function addUtterance(u, prepend) {
    const ul = $("history");
    const empty = ul.querySelector(".empty");
    if (empty) empty.remove();
    const li = document.createElement("li");
    const t = document.createElement("div");
    t.className = "t";
    const time = (u.t || "").replace(/^.*T/, "").replace(/[+-]\d\d:\d\d$/, "");
    t.textContent = time + "　" + u.duration_s + " 秒" + (u.cut ? "（長さの上限で切った）" : "");
    const x = document.createElement("div");
    x.textContent = u.text;
    li.append(t, x);
    if (prepend) ul.prepend(li); else ul.append(li);
    while (ul.children.length > 50) ul.lastChild.remove();
  }

  async function loadHistory() {
    try {
      const data = await (await fetch("/api/history")).json();
      $("history").replaceChildren();
      const list = data.utterances || [];
      if (!list.length) {
        const li = document.createElement("li");
        li.className = "empty";
        li.textContent = "（まだありません）";
        $("history").append(li);
      }
      list.slice().reverse().forEach((u) => addUtterance(u, false));
    } catch (e) { /* つながったときに読み直す */ }
  }

  async function loadDevices() {
    try {
      const d = await (await fetch("/api/devices")).json();
      fill("input", d.inputs || []);
      fill("output", d.outputs || []);
      if (lastStatus) render(lastStatus);
    } catch (e) { /* つながったときに読み直す */ }
  }

  function fill(id, list) {
    const sel = $(id);
    const opts = [new Option("Windows の既定", "")];
    list.forEach((d) => opts.push(new Option(d.name, d.name)));
    sel.replaceChildren(...opts);
  }

  async function setConfig(key, value) {
    try {
      const res = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-VoiceIO": "1" },
        body: JSON.stringify({ [key]: value }),
      });
      const data = await res.json();
      if (!res.ok) banner("error", "エラー: " + (data.error || res.status), "err");
      else render(data);
    } catch (e) {
      banner("error", "エラー: " + e.message, "err");
    }
  }

  function setListening(on) {
    listening = on;
    const b = $("listen");
    b.textContent = on ? "聞くのを停止" : "試しに聞く";
    b.classList.toggle("active", on);
    vio.listen(on);
  }

  const vio = VoiceIO.connect({
    client: "status-page",
    level: true,
    monitor: true,
    onStatus: render,
    onUtterance: (u) => addUtterance(u, true),
    onSpeech: (on) => pill("speech", on, "声: 聞き取り中", "声: なし"),
    onLevel: (db) => {
      const pct = Math.max(0, Math.min(100, (db + 60) / 60 * 100));
      $("meter").style.width = pct + "%";
      $("db").textContent = db.toFixed(0) + " dB";
    },
    onConnection: (ok) => {
      if (ok) { loadDevices(); loadHistory(); }
      else { $("state").textContent = "つながりません"; }
    },
    onError: (msg) => banner("error", "エラー: " + msg, "err"),
  });

  $("listen").onclick = () => setListening(!listening);
  $("say").onclick = () => {
    const text = $("sayText").value.trim();
    if (text) vio.speak(text, { interrupt: true }).catch((e) => banner("error", "エラー: " + e.message, "err"));
  };
  $("stopSay").onclick = () => vio.stopSpeaking();
  $("input").onchange = (e) => setConfig("input_device", e.target.value);
  $("output").onchange = (e) => setConfig("output_device", e.target.value);
  setInterval(() => {
    // マイクが閉じたらレベルのバーを戻す
    if (lastStatus && !lastStatus.mic_open) { $("meter").style.width = "0"; $("db").textContent = "-- dB"; }
  }, 500);
})();
