// Text Editor — Compare's diff. A LINE diff first (like git: patience anchors, exact LCS on small gaps, rare-line anchors on big
// ones), then a character diff only inside the lines that changed. Pure functions; the page passes it to MergeView as
// diffConfig.override, tests/unit/text_editor_linediff_cases.js runs it in node.
//
// Why not MergeView's own diff: it diffs CHARACTERS over the whole text. With a scanLimit (needed so very different texts do
// not freeze the tab) a 50k-line file with 4 small edits came out as ONE change covering the whole file; without one, a file
// with every 3rd line edited ran for minutes (its timeout is not checked everywhere). A line diff is fast whatever the input
// (every step is bounded: LCS only when lines × lines ≤ LCS_CELLS) and is what people expect from "compare".

const LCS_CELLS = 2_000_000;    // exact LCS only below this many cells (a 1414 × 1414 gap); bigger gaps are split at rare lines first
const REFINE_CHARS = 8_000_000; // character highlights inside a changed block up to this size (the page's refine is bounded by
                                // scanLimit 500: a 1.3 MB minified line with one change is pinpointed in ~1 ms; many scattered
                                // changes in one huge line come back as one rough block — "As data" is the tool for that)
const WINDOW = 1000;            // fallback window (lines) for huge gaps made of a few repeated lines
const RARE = 32;                // a "rare" line occurs at most this often (both sides together); more common lines are no anchor

// key of a line for matching: "ws" = ignore spaces/tabs entirely ("a  b" = "ab" = " a b "), "case" = ignore upper/lower case
function lineKey(s, o) {
  if (o.ignoreWs) s = s.replace(/[ \t\f\v 　]+/g, "");
  if (o.ignoreCase) s = s.toLowerCase();
  return s;
}

// text → { starts: offset of each line (plus one past the end), ids: one integer per line (equal lines = equal ids) }
function linesOf(text, o, ids) {
  const starts = [0], keys = [];
  let at = 0;
  for (;;) {
    const nl = text.indexOf("\n", at);
    if (nl === -1) { if (at < text.length) { keys.push(lineKey(text.slice(at), o) + "\u0000end"); starts.push(text.length); } break; }   // last line without "\n" ≠ the same line with one
    keys.push(lineKey(text.slice(at, nl), o)); at = nl + 1; starts.push(at);
  }
  return { starts, ids: keys.map((k) => { let v = ids.get(k); if (v === undefined) ids.set(k, v = ids.size); return v; }) };
}

// The line diff: returns [aFrom, aTo, bFrom, bTo] ranges of changed lines, in order. Works on a stack (no deep recursion).
export function diffLineIds(A, B) {
  const out = [], stack = [[0, A.length, 0, B.length]];
  while (stack.length) {
    let [a0, a1, b0, b1] = stack.pop();
    while (a0 < a1 && b0 < b1 && A[a0] === B[b0]) { a0++; b0++; }               // same start
    while (a1 > a0 && b1 > b0 && A[a1 - 1] === B[b1 - 1]) { a1--; b1--; }      // same end
    if (a0 === a1 || b0 === b1) { if (a0 < a1 || b0 < b1) out.push([a0, a1, b0, b1]); continue; }
    const anchors = patience(A, a0, a1, B, b0, b1) || ((a1 - a0) * (b1 - b0) <= LCS_CELLS ? null : rareAnchor(A, a0, a1, B, b0, b1));
    if (anchors && anchors.length) {   // equal lines that split the gap: diff the pieces between them (pushed in reverse = done in order)
      let pa = a1, pb = b1;
      for (let k = anchors.length - 1; k >= 0; k--) { const [x, y] = anchors[k]; stack.push([x + 1, pa, y + 1, pb]); pa = x; pb = y; }
      stack.push([a0, pa, b0, pb]);
      continue;
    }
    if ((a1 - a0) * (b1 - b0) <= LCS_CELLS) { lcs(A, a0, a1, B, b0, b1, out); continue; }
    if (anchors && !anchors.length) {   // big, few distinct lines (e.g. 20k lines of "a"/"b"/"c"): cut both sides into
      const n = a1 - a0, m = b1 - b0, k = Math.ceil(Math.max(n, m) / WINDOW);   // matching windows, each small enough for exact LCS
      for (let i = k - 1; i >= 0; i--) stack.push([a0 + Math.floor(i * n / k), a0 + Math.floor((i + 1) * n / k), b0 + Math.floor(i * m / k), b0 + Math.floor((i + 1) * m / k)]);
      continue;
    }
    out.push([a0, a1, b0, b1]);   // nothing in common at all: one block
  }
  out.sort((x, y) => x[0] - y[0] || x[2] - y[2]);
  const merged = [];   // touching blocks become one
  for (const r of out) { const l = merged[merged.length - 1]; if (l && l[1] === r[0] && l[3] === r[2]) { l[1] = r[1]; l[3] = r[3]; } else merged.push(r.slice()); }
  return merged;
}

// patience: lines that occur exactly once on each side, kept in the longest order both sides agree on
function patience(A, a0, a1, B, b0, b1) {
  const ca = new Map(), cb = new Map();
  for (let i = a0; i < a1; i++) { const v = ca.get(A[i]); ca.set(A[i], v === undefined ? i : -1); }
  for (let j = b0; j < b1; j++) { const v = cb.get(B[j]); cb.set(B[j], v === undefined ? j : -1); }
  const pairs = [];
  for (let i = a0; i < a1; i++) { if (ca.get(A[i]) !== i) continue; const j = cb.get(A[i]); if (j !== undefined && j >= 0) pairs.push([i, j]); }
  if (!pairs.length) return null;
  const tails = [], prev = new Array(pairs.length);   // longest increasing run of B positions (O(n log n))
  pairs.forEach(([, j], k) => {
    let lo = 0, hi = tails.length;
    while (lo < hi) { const m = (lo + hi) >> 1; if (pairs[tails[m]][1] < j) lo = m + 1; else hi = m; }
    prev[k] = lo ? tails[lo - 1] : -1; tails[lo] = k;
  });
  const res = []; for (let k = tails[tails.length - 1]; k !== -1; k = prev[k]) res.push(pairs[k]);
  return res.reverse();
}

// a big gap with no unique lines: split at the rarest line both sides share (first place it occurs on each side)
function rareAnchor(A, a0, a1, B, b0, b1) {
  const cb = new Map();
  for (let j = b0; j < b1; j++) { const e = cb.get(B[j]); if (e) e.n++; else cb.set(B[j], { n: 1, at: j }); }
  const ca = new Map();
  for (let i = a0; i < a1; i++) { const e = ca.get(A[i]); if (e) e.n++; else ca.set(A[i], { n: 1, at: i }); }
  let best = null, bestN = Infinity;
  for (const [id, e] of ca) { const f = cb.get(id); if (f && e.n + f.n < bestN) { bestN = e.n + f.n; best = [e.at, f.at]; } }
  return best && bestN <= RARE ? [best] : best ? [] : null;   // [] = there are common lines, but none rare enough to split at
}

// exact longest common subsequence on a small gap (lines × lines ≤ LCS_CELLS)
function lcs(A, a0, a1, B, b0, b1, out) {
  const n = a1 - a0, m = b1 - b0, w = m + 1, L = new Uint32Array((n + 1) * w);
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    L[i * w + j] = A[a0 + i] === B[b0 + j] ? L[(i + 1) * w + j + 1] + 1 : Math.max(L[(i + 1) * w + j], L[i * w + j + 1]);
  let i = 0, j = 0, si = 0, sj = 0;
  const flush = () => { if (i > si || j > sj) out.push([a0 + si, a0 + i, b0 + sj, b0 + j]); };
  while (i < n && j < m) {
    if (A[a0 + i] === B[b0 + j]) { flush(); i++; j++; si = i; sj = j; }
    else if (L[(i + 1) * w + j] >= L[i * w + j + 1]) i++; else j++;
  }
  i = n; j = m; flush();
}

// The whole diff, as MergeView wants it: [{fromA, toA, fromB, toB}] in characters. refine(a, b) = a character diff for one
// changed block (the page passes @codemirror/merge's presentableDiff); without it, changed lines are marked as wholes.
// o: { ignoreWs, ignoreCase }. When lines are equal only because whitespace / case is ignored, they are not marked at all.
export function lineDiff(a, b, o = {}, refine = null) {
  const ids = new Map(), LA = linesOf(a, o, ids), LB = linesOf(b, o, ids);
  const changes = [];
  for (const [a0, a1, b0, b1] of diffLineIds(LA.ids, LB.ids)) {
    const fromA = LA.starts[a0], toA = LA.starts[a1], fromB = LB.starts[b0], toB = LB.starts[b1];
    if (refine && toA > fromA && toB > fromB && toA - fromA + toB - fromB <= REFINE_CHARS) {
      for (const c of refine(a.slice(fromA, toA), b.slice(fromB, toB)))
        changes.push({ fromA: fromA + c.fromA, toA: fromA + c.toA, fromB: fromB + c.fromB, toB: fromB + c.toB });
    } else changes.push({ fromA, toA, fromB, toB });
  }
  return changes;
}
