/* fit-lab voice command parser (Japanese). Pure functions; works in the browser (window.FitVoice) and in Node (require). */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.FitVoice = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  /**
   * Full-width ASCII → half-width, katakana → hiragana, lower case, drop spaces and punctuation.
   * The voice engine's transcripts (「V2」「1番 8.45。」: Latin V, full stop at the end) come out the
   * same as the browser's (「ブイ2」「1番8.45」), so both go through the same rules below.
   */
  function basicNormalize(text) {
    return String(text || "")
      .replace(/[！-～]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0))
      .replace(/[ァ-ヶ]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0x60))
      .replace(/　/g, " ")
      .toLowerCase()
      .replace(/[\s、。,，!！?？「」『』・:：]/g, "");
  }

  // numeral words → token characters (0-9, X = 十, H = 百, "." = 点). Longest match first.
  const NUM_WORDS = [
    ["ぜろ", "0"], ["れい", "0"], ["まる", "0"], ["零", "0"], ["〇", "0"],
    ["いち", "1"], ["いっ", "1"], ["一", "1"],
    ["にー", "2"], ["にい", "2"], ["に", "2"], ["二", "2"],
    ["さん", "3"], ["三", "3"],
    ["よん", "4"], ["よー", "4"], ["四", "4"],
    ["ごー", "5"], ["ごう", "5"], ["ご", "5"], ["五", "5"],
    ["ろく", "6"], ["ろっ", "6"], ["六", "6"],
    ["なな", "7"], ["しち", "7"], ["七", "7"],
    ["はち", "8"], ["はっ", "8"], ["八", "8"],
    ["きゅう", "9"], ["きゅー", "9"], ["きゅ", "9"], ["九", "9"],
    ["じゅう", "X"], ["じゅっ", "X"], ["じっ", "X"], ["じゅ", "X"], ["十", "X"],
    ["ひゃく", "H"], ["びゃく", "H"], ["ぴゃく", "H"], ["百", "H"],
    ["てん", "."], ["点", "."], ["ぽいんと", "."],
  ];
  const NUM_RE = new RegExp(NUM_WORDS.map((w) => w[0]).sort((a, b) => b.length - a.length).join("|"), "g");
  const NUM_MAP = Object.fromEntries(NUM_WORDS);

  /** Integer from tokens like "12", "X2" (12), "2X" (20), "1H5" (105). NaN if malformed. */
  function evalInt(s) {
    if (s === "") return NaN;
    if (!/[XH]/.test(s)) return /^\d+$/.test(s) ? parseInt(s, 10) : NaN;
    const m = s.match(/^(?:(\d)?H)?(?:(\d)?X)?(\d)?$/);
    if (!m) return NaN;
    let v = 0;
    if (s.includes("H")) v += (m[1] ? +m[1] : 1) * 100;
    if (s.includes("X")) v += (m[2] ? +m[2] : 1) * 10;
    if (m[3]) v += +m[3];
    return v;
  }

  /** Replace numeral words with digits and evaluate 十/百 groups: "はってんよんご" → "8.45", "じゅうにばん" → "12ばん". */
  function numeralize(s) {
    const tok = s.replace(NUM_RE, (w) => NUM_MAP[w]);
    return tok.replace(/[0-9XH]+/g, (run) => {
      if (!/[XH]/.test(run)) return run;
      const v = evalInt(run);
      return Number.isNaN(v) ? run : String(v);
    });
  }

  const MOVE_DIRS = { 上: "up", うえ: "up", 下: "down", した: "down", 右: "right", みぎ: "right", 左: "left", ひだり: "left" };
  const FILLER_RE = /(えーと|えっと|えー|あー|うーん|みり|mm|ー|[はのがをでねっ])/g;
  const VALUE_RE = /^(\d+(?:\.\d*)?|\.\d+)$/;   // "8." (はってん) = 8

  function toValue(s) {
    if (!VALUE_RE.test(s)) return null;
    const v = parseFloat(s.startsWith(".") ? "0" + s : s);
    return Number.isFinite(v) ? v : null;
  }

  /**
   * Parse one final transcript.
   * Returns {type, ...} with type one of:
   *   set {no?, value}   value for item `no`, or for the cursor row when `no` is absent
   *   cursor {no}        move the cursor to item `no`
   *   next | prev | undo | save | confirm | skip   (skip: score tables, "not worth trying")
   *   variant {variant}  1-based variant number, or "*" for 共通
   *   unknown
   * Every result carries `norm`, the normalised text, for logging.
   */
  function parse(text) {
    const pre = basicNormalize(text);
    const out = (o) => Object.assign(o, { norm: pre });
    if (!pre) return out({ type: "unknown" });

    if (/^(はい|ok|okay|おっけー|おけー|おーけー|了解|りょうかい|確定|かくてい)$/.test(pre)) return out({ type: "confirm" });
    if (/(取り?消|とりけし|もどして|戻して|きゃんせる|やりなおし|やり直し)/.test(pre)) return out({ type: "undo" });
    if (/(保存|ほぞん|せーぶ)/.test(pre)) return out({ type: "save" });
    if (/^(すきっぷ|すきぷ|skip)$/.test(pre)) return out({ type: "skip" });
    if (/^(次|つぎ|ねくすと)(へ|に)?$/.test(pre)) return out({ type: "next" });
    if (/^(前|まえ|もどる|戻る)(へ|に)?$/.test(pre)) return out({ type: "prev" });
    if (/^(共通|きょうつう|ぜんぶ|全部)$/.test(pre)) return out({ type: "variant", variant: "*" });
    // one cell up / down / right / left
    const mv = pre.match(/^(上|うえ|下|した|右|みぎ|左|ひだり)(へ|に)?$/);
    if (mv) return out({ type: "move", dir: MOVE_DIRS[mv[1]] });

    // grid: "8行1列" / "8行目1列目" (optionally followed by a value: "8行1列 3", "8行1列3番", "8行2列 5.5"),
    // or "8の1" / "8×1" / "8かける1" (no value). Rows are item numbers, columns count from 1 (left to right).
    const digits = (t) => { const n = numeralize(t).replace(FILLER_RE, ""); return /^\d+$/.test(n) ? parseInt(n, 10) : null; };
    const gm = pre.match(/^(.+?)(?:行目|行|ぎょうめ|ぎょう)(.+?)(?:列目|列|れつめ|れつ)(.*)$/);
    if (gm) {
      const no = digits(gm[1]), col = digits(gm[2]);
      if (no != null && col != null) {
        if (gm[3] === "") return out({ type: "cursor", no, col });
        const rest = numeralize(gm[3]).replace(FILLER_RE, "").replace(/(番|ばん)$/, "");
        const value = /[^0-9.]/.test(rest) ? null : toValue(rest);
        return value == null ? out({ type: "unknown" }) : out({ type: "set", no, col, value });
      }
    }
    const gx = pre.match(/^([^のx×]+)(?:の|x|×|かける)([^のx×]+)$/);
    if (gx) {
      const no = digits(gx[1]), col = digits(gx[2]);
      if (no != null && col != null) return out({ type: "cursor", no, col });
    }

    // "8番 ブイ1" / "8番のV1": move the cursor and switch the column in one go
    const cv = pre.match(/^(.+?)(?:番目|ばんめ|番|ばん)(?:の)?(?:v|ぶい|ゔい)(.+)$/);
    if (cv) {
      const no = numeralize(cv[1]).replace(FILLER_RE, "");
      const vn = numeralize(cv[2]).replace(FILLER_RE, "");
      if (/^\d+$/.test(no) && /^\d+$/.test(vn)) return out({ type: "cursor", no: parseInt(no, 10), variant: parseInt(vn, 10) });
    }
    const vm = pre.match(/^(?:v|ぶい|ゔい|ばりあんと|へんしゅ)(.+)$/);
    if (vm) {
      const n = numeralize(vm[1]).replace(FILLER_RE, "");
      if (/^\d+$/.test(n)) return out({ type: "variant", variant: parseInt(n, 10) });
      return out({ type: "unknown" });
    }

    let s = pre
      .replace(/ばんめ|番目|ばん/g, "番")
      .replace(/番(に|は|の|が)(?=[0-9])/g, "番");   // particle only before written digits: "2番に4.21", but "3番にてんさん" = 2.3
    s = numeralize(s).replace(FILLER_RE, "");
    if (/[^0-9.番]/.test(s)) return out({ type: "unknown" });

    const m = s.match(/^(\d+)番(.*)$/);
    if (m) {
      const no = parseInt(m[1], 10);
      if (m[2] === "") return out({ type: "cursor", no });
      const value = toValue(m[2]);
      return value == null ? out({ type: "unknown" }) : out({ type: "set", no, value });
    }
    const value = toValue(s);
    return value == null ? out({ type: "unknown" }) : out({ type: "set", value });
  }

  /**
   * A value is plausible when it lies in the item's `range` [min, max] (when the
   * item has one, e.g. a 1–5 score or a length with no CAD), otherwise when CAD
   * is known and |value − CAD| ≤ max(1.0, 15 % of CAD).
   */
  function plausible(value, cad, range) {
    if (!Number.isFinite(value)) return false;
    if (Array.isArray(range) && range.length === 2 && range.every(Number.isFinite)) {
      return value >= Math.min(range[0], range[1]) && value <= Math.max(range[0], range[1]);
    }
    if (typeof cad !== "number" || !Number.isFinite(cad)) return false;
    return Math.abs(value - cad) <= Math.max(1.0, Math.abs(cad) * 0.15);
  }

  /** Pick the first alternative transcript that parses to something known. */
  function parseAlternatives(texts) {
    let first = null;
    for (const t of texts) {
      const r = parse(t);
      r.raw = t;
      if (!first) first = r;
      if (r.type !== "unknown") return r;
    }
    return first || { type: "unknown", raw: "", norm: "" };
  }

  return { parse, parseAlternatives, plausible, numeralize, basicNormalize };
});
