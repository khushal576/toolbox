// Text Editor → Compare's diff (text-editor/ui/linediff.js, the file the page loads), run in node with the character diff from the
// page's own bundle. tests/unit/test_text_editor_convert.py runs this; prints "OK <n>" or the first failure.
// Every result is checked to be CORRECT (outside the changes both sides are equal, and applying the changes to the left gives
// the right), small cases for the exact answer, and messy / huge cases for speed.
const path = require("path");
const { pathToFileURL } = require("url");
let n = 0;
const check = (c, m, extra) => { n++; if (!c) { console.error("FAIL: " + m + (extra !== undefined ? "\n--- got:\n" + extra : "")); process.exit(1); } };
const UI = path.join(__dirname, "..", "..", "text-editor", "ui");

(async () => {
  const { lineDiff } = await import(pathToFileURL(path.join(UI, "linediff.js")).href);
  const { presentableDiff } = await import(pathToFileURL(process.env.EDITOR_BUNDLE || path.join(UI, "vendor", "editor-bundle.js")).href);
  const refine = (a, b) => presentableDiff(a, b, { scanLimit: 500 });
  const sound = (a, b, ch, o) => {   // outside the changes: equal (or equal after ignoring ws/case); applying them gives b
    let pa = 0, pb = 0, rebuilt = "";
    const norm = (s) => { if (o && o.ignoreWs) s = s.replace(/[ \t\f\v 　]+/g, ""); if (o && o.ignoreCase) s = s.toLowerCase(); return s; };
    for (const c of ch) {
      if (c.fromA < pa || c.fromB < pb || c.toA < c.fromA || c.toB < c.fromB) return "out of order";
      if (norm(a.slice(pa, c.fromA)) !== norm(b.slice(pb, c.fromB))) return `unequal before ${c.fromA}/${c.fromB}`;
      rebuilt += b.slice(pb, c.fromB) + b.slice(c.fromB, c.toB); pa = c.toA; pb = c.toB;
    }
    if (norm(a.slice(pa)) !== norm(b.slice(pb))) return "unequal tail";
    rebuilt += b.slice(pb);
    return rebuilt === b ? null : "does not rebuild b";
  };
  const lines = (ch, text, side) => new Set(ch.map((c) => text.slice(0, side === "a" ? c.fromA : c.fromB).split("\n").length));
  const run = (a, b, o) => { const ch = lineDiff(a, b, o || {}, refine); const s = sound(a, b, ch, o); check(!s, "sound: " + s, JSON.stringify(ch).slice(0, 300)); return ch; };

  // ---- exact small answers
  check(run("a\nb\nc\n", "a\nb\nc\n").length === 0, "identical → no changes");
  let ch = run("a\nb\nc\nd\n", "a\nB\nc\nd\ne\n");
  check(ch.length === 2 && [...lines(ch, "a\nb\nc\nd\n", "a")].join() === "2,5", "one changed line + one added at the end", JSON.stringify(ch));
  check(run("x\n", "x").length === 1, "only the final newline differs → one change");
  check(run("", "a\nb\n").length === 1 && run("a\nb\n", "").length === 1, "empty vs text");
  ch = run("one\ntwo\nthree\n", "one\nthree\n"); check(ch.length === 1 && ch[0].fromB === ch[0].toB, "a removed line is a pure deletion", JSON.stringify(ch));
  ch = run("price: 10\n", "price: 12\n"); check(ch.length === 1 && ch[0].toA - ch[0].fromA <= 2, "character highlight inside a changed line", JSON.stringify(ch));
  // whitespace / case ignored
  check(run("a  b\n\tc\nD\n", "a b \n    c\nD\n", { ignoreWs: true }).length === 0, "ignore whitespace: spaces / tabs / trailing");
  check(run("Hello\nWORLD\n", "hello\nworld\n", { ignoreCase: true }).length === 0, "ignore case");
  check(run("a b\n", "ab\n", { ignoreWs: true }).length === 0 && run("a b\n", "ab\n").length === 1, "'a b' vs 'ab': equal only when whitespace is ignored");
  check(run("x\nkeep\n", "x \nkeep\nnew\n", { ignoreWs: true }).length === 1, "ignore whitespace still finds a real added line");
  // repeated lines (no unique anchors) and moved blocks
  ch = run(Array(3000).fill("same").join("\n"), Array(2999).fill("same").join("\n")); check(ch.length === 1, "3000 equal lines vs 2999");
  const L = Array.from({ length: 3000 }, (_, i) => `line ${i}`);
  ch = run(L.join("\n"), [...L.slice(0, 1000), ...L.slice(2000, 2500), ...L.slice(1000, 2000), ...L.slice(2500)].join("\n"));
  check(ch.length <= 2, "a moved block of 500 lines = at most 2 changes", ch.length);
  // unicode
  run("naïve café — 日本語 😀👍🏽\nשלום\nzero​width\n", "﻿naïve café — 日本語 😀👍🏿\nשלום\nzerowidth\n");

  // ---- random fuzz: correctness on 300 random pairs
  let seed = 11; const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  for (let t = 0; t < 300; t++) {
    const pool = ["a", "b", "c", "a b", " a", "x\ty", "", "long line here", "B", "A"];
    const mk = () => Array.from({ length: Math.floor(rnd() * 40) }, () => pool[Math.floor(rnd() * pool.length)]).join("\n") + (rnd() < 0.5 ? "\n" : "");
    const a = mk(), b = mk(), o = [{}, { ignoreWs: true }, { ignoreCase: true }, { ignoreWs: true, ignoreCase: true }][t % 4];
    run(a, b, o);
  }

  // ---- big and messy: correct AND quick (each under 3 s here; typically well under 1 s)
  const big = Array.from({ length: 50000 }, (_, i) => `{"id": ${i}, "name": "Customer ${i}", "email": "c${i}@example.com", "note": "x"}`);
  const timed = (name, a, b, want) => {
    const t0 = Date.now(), c = run(a, b), ms = Date.now() - t0;
    check(ms < 3000, `${name}: ${ms} ms`);
    if (want !== undefined) check(c.length === want, `${name}: ${c.length} changes, expected ${want}`);
    return ms;
  };
  const e4 = big.slice(); e4[10] = e4[10].replace("Customer 10", "Customer TEN"); e4.splice(20000, 1); e4.splice(30000, 0, '{"id": "new"}'); e4[49999] += " ";
  const times = [];
  times.push(timed("50k lines, 4 scattered edits", big.join("\n"), e4.join("\n"), 4));
  times.push(timed("50k lines, every 100th edited", big.join("\n"), big.map((l, i) => i % 100 ? l : l.replace('"x"', '"y"')).join("\n"), 500));
  times.push(timed("50k lines, every 3rd edited", big.join("\n"), big.map((l, i) => i % 3 ? l : l.replace('"x"', '"y"')).join("\n"), 16667));
  times.push(timed("50k lines, 1 added at the top", big.join("\n"), "header\n" + big.join("\n"), 1));
  const sh = big.slice(); for (let i = sh.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [sh[i], sh[j]] = [sh[j], sh[i]]; }
  times.push(timed("50k lines vs the same shuffled", big.join("\n"), sh.join("\n")));
  const rl = (k) => Array.from({ length: k }, () => Array.from({ length: 60 }, () => "abcdef "[Math.floor(rnd() * 7)]).join("")).join("\n");
  times.push(timed("30k random lines vs 30k other random", rl(30000), rl(30000)));
  const rep = (k, w) => Array.from({ length: k }, () => w[Math.floor(rnd() * w.length)]).join("\n");
  times.push(timed("20k lines from 3 values vs 20k other", rep(20000, ["a", "b", "c"]), rep(20000, ["a", "b", "c"])));
  const one = JSON.stringify(Array.from({ length: 40000 }, (_, i) => ({ id: i, v: "abc" })));
  times.push(timed("1.3 MB single line, 1 char changed", one, one.replace('"id":20000,', '"id":20001,'), 1));
  ch = lineDiff(one, one.replace('"id":20000,', '"id":20001,'), {}, refine);
  check(ch[0].toA - ch[0].fromA === 1, "…and the one character is pinpointed, not the whole 1.3 MB line", JSON.stringify(ch));
  console.log(`OK ${n} checks (big cases: ${times.join(" / ")} ms)`);
})().catch((e) => { console.error("FAIL: crashed: " + e.stack); process.exit(1); });
