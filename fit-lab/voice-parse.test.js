// Run: node --test fit-lab/voice-parse.test.js
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const { parse, parseAlternatives, plausible } = require("./voice-parse.js");

const pick = (r) => {
  const o = { type: r.type };
  for (const k of ["no", "value", "variant", "col", "dir"]) if (r[k] !== undefined) o[k] = r[k];
  return o;
};
const cases = [
  ["8行1列", { type: "cursor", no: 8, col: 1 }],
  ["8行目、2列目。", { type: "cursor", no: 8, col: 2 }],
  ["はちぎょういちれつ", { type: "cursor", no: 8, col: 1 }],
  ["8の1", { type: "cursor", no: 8, col: 1 }],
  ["8×4", { type: "cursor", no: 8, col: 4 }],
  ["8かける3", { type: "cursor", no: 8, col: 3 }],
  ["8行1列3", { type: "set", no: 8, col: 1, value: 3 }],
  ["8行1列、3番。", { type: "set", no: 8, col: 1, value: 3 }],
  ["12行2列 5.5", { type: "set", no: 12, col: 2, value: 5.5 }],
  ["8行2列 5.5ミリ", { type: "set", no: 8, col: 2, value: 5.5 }],
  ["上", { type: "move", dir: "up" }],
  ["右へ", { type: "move", dir: "right" }],
  ["ひだり", { type: "move", dir: "left" }],
  ["下。", { type: "move", dir: "down" }],
  ["8番。V1。", { type: "cursor", no: 8, variant: 1 }],
  ["8番 ブイ1", { type: "cursor", no: 8, variant: 1 }],
  ["はちばんのぶいに", { type: "cursor", no: 8, variant: 2 }],
  ["12番V3", { type: "cursor", no: 12, variant: 3 }],

  // item number + value
  ["スキップ", { type: "skip" }],
  ["すきっぷ", { type: "skip" }],
  ["1番8.45", { type: "set", no: 1, value: 8.45 }],
  ["1番 8.45", { type: "set", no: 1, value: 8.45 }],
  ["3番 2.3", { type: "set", no: 3, value: 2.3 }],
  ["いちばん はってんよんご", { type: "set", no: 1, value: 8.45 }],
  ["イチバン ハッテンヨンゴ", { type: "set", no: 1, value: 8.45 }],
  ["一番八点四五", { type: "set", no: 1, value: 8.45 }],
  ["１番　８．４５", { type: "set", no: 1, value: 8.45 }],
  ["じゅうにばん にじゅうろくてんななはち", { type: "set", no: 12, value: 26.78 }],
  ["12番目 26.70", { type: "set", no: 12, value: 26.7 }],
  ["5番は8.2", { type: "set", no: 5, value: 8.2 }],
  ["2番に4.21", { type: "set", no: 2, value: 4.21 }],
  ["3番、8点2ミリ", { type: "set", no: 3, value: 8.2 }],
  ["さんばん にてんさん", { type: "set", no: 3, value: 2.3 }],
  // value alone → cursor row
  ["8.45", { type: "set", value: 8.45 }],
  ["はちてんよんご", { type: "set", value: 8.45 }],
  ["れいてんいちに", { type: "set", value: 0.12 }],
  ["ゼロ点ニ", { type: "set", value: 0.2 }],
  ["てんよんご", { type: "set", value: 0.45 }],
  ["えーと 8.3", { type: "set", value: 8.3 }],
  ["8.45mm", { type: "set", value: 8.45 }],
  ["はってん", { type: "set", value: 8 }],
  ["2番 はち", { type: "set", no: 2, value: 8 }],
  ["きゅうてんきゅう", { type: "set", value: 9.9 }],
  ["ろくてんごー", { type: "set", value: 6.5 }],
  ["しちてんなな", { type: "set", value: 7.7 }],
  // cursor moves
  ["5番", { type: "cursor", no: 5 }],
  ["ごばん", { type: "cursor", no: 5 }],
  ["次", { type: "next" }],
  ["つぎ", { type: "next" }],
  ["前", { type: "prev" }],
  ["まえ", { type: "prev" }],
  // variants
  ["ブイ1", { type: "variant", variant: 1 }],
  ["V2", { type: "variant", variant: 2 }],
  ["ｖ３", { type: "variant", variant: 3 }],
  ["バリアント2", { type: "variant", variant: 2 }],
  ["ブイいち", { type: "variant", variant: 1 }],
  ["共通", { type: "variant", variant: "*" }],
  // commands
  ["取り消し", { type: "undo" }],
  ["とりけし", { type: "undo" }],
  ["戻して", { type: "undo" }],
  ["保存", { type: "save" }],
  ["保存して", { type: "save" }],
  ["はい", { type: "confirm" }],
  ["OK", { type: "confirm" }],
  ["オッケー", { type: "confirm" }],
  // the voice engine's transcripts (whisper): Latin "V", full stop at the end
  ["V2。", { type: "variant", variant: 2 }],
  ["Ｖ２。", { type: "variant", variant: 2 }],
  ["v3", { type: "variant", variant: 3 }],
  ["V 1。", { type: "variant", variant: 1 }],
  ["1番 8.45。", { type: "set", no: 1, value: 8.45 }],
  ["2番、12.3。", { type: "set", no: 2, value: 12.3 }],
  ["8.45。", { type: "set", value: 8.45 }],
  ["5番。", { type: "cursor", no: 5 }],
  ["次。", { type: "next" }],
  ["前。", { type: "prev" }],
  ["取り消し。", { type: "undo" }],
  ["保存。", { type: "save" }],
  ["はい。", { type: "confirm" }],
  ["OK。", { type: "confirm" }],
  // rejected
  ["こんにちは", { type: "unknown" }],
  ["1番 8.4.5", { type: "unknown" }],
  ["", { type: "unknown" }],
  ["ブイ", { type: "unknown" }],
];

for (const [text, want] of cases) {
  test(`parse ${JSON.stringify(text)}`, () => assert.deepEqual(pick(parse(text)), want));
}

test("parse keeps the normalised text", () => {
  assert.equal(parse("１番　８．４５").norm, "1番8.45");
});

test("parseAlternatives picks the first known alternative", () => {
  const r = parseAlternatives(["こんにちは", "1番8.45", "8.45"]);
  assert.equal(r.type, "set");
  assert.equal(r.no, 1);
  assert.equal(r.raw, "1番8.45");
  assert.equal(parseAlternatives(["あいう"]).type, "unknown");
});

test("plausible: within max(1.0 mm, 15 % of CAD)", () => {
  assert.equal(plausible(8.45, 8.3), true);
  assert.equal(plausible(9.29, 8.3), true);     // Δ 0.99
  assert.equal(plausible(84.5, 8.3), false);    // missing decimal point
  assert.equal(plausible(845, 8.3), false);
  assert.equal(plausible(26.7, 26.78), true);
  assert.equal(plausible(30.5, 26.78), true);   // Δ 3.72 < 15 % (4.02)
  assert.equal(plausible(31.0, 26.78), false);  // Δ 4.22 > 4.02
  assert.equal(plausible(0.12, 0.2), true);     // small CAD: 1.0 mm floor
  assert.equal(plausible(1.5, 0.2), false);
  assert.equal(plausible(8.3, null), false);    // no CAD → always confirm
});

test("plausible: an item range overrides the CAD rule", () => {
  assert.equal(plausible(1, null, [1, 5]), true);     // score, no CAD
  assert.equal(plausible(5, null, [1, 5]), true);
  assert.equal(plausible(6, null, [1, 5]), false);
  assert.equal(plausible(0, null, [0, 2]), true);
  assert.equal(plausible(72.5, null, [10, 150]), true); // length in cm
  assert.equal(plausible(725, null, [10, 150]), false); // missing decimal point
  assert.equal(plausible(3, 8.3, [1, 5]), true);      // range wins over CAD
  assert.equal(plausible(8.3, 8.3, [1, 5]), false);
  assert.equal(plausible(8.45, 8.3, null), true);     // no range → CAD rule
  assert.equal(plausible(NaN, null, [1, 5]), false);
});
