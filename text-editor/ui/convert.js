// Text Editor — Convert (data formats, documents, PDF, Word). Pure functions apart from DOMParser: the page (index.html, "convert" section) draws the window,
// tests/unit/text_editor_convert_cases.js runs these same functions in node. Loaded only on the first Convert click.
//
// Every reader turns its text into ONE shared shape: plain objects / arrays / strings / booleans / null, and numbers as
// LosslessNumber (the digits exactly as written — a 20-digit id or 1.10 never goes through a JS float). Every writer takes
// that shape. So any input × any output works, and CSV ⇄ JSON ⇄ XML ⇄ YAML round-trips keep numbers exact.
import {
  Papa, ljParse, ljStringify, LosslessNumber, isLosslessNumber, XMLParser, XMLBuilder, XMLValidator, yamlParseAll, yamlStringify,
  marked, TurndownService, turndownGfm,
} from "./vendor/convert-bundle.js?v=2";

export const FORMATS = {
  csv:   { label: "CSV",        ext: "csv",   kind: "data", mode: "csv" },
  tsv:   { label: "TSV",        ext: "tsv",   kind: "data", mode: "csv" },
  json:  { label: "JSON",       ext: "json",  kind: "data", mode: "json" },
  jsonl: { label: "JSON Lines", ext: "jsonl", kind: "data", mode: "json" },
  xml:   { label: "XML",        ext: "xml",   kind: "data", mode: "xml" },
  yaml:  { label: "YAML",       ext: "yaml",  kind: "data", mode: "plain" },
  md:    { label: "Markdown",   ext: "md",    kind: "doc",  mode: "plain" },
  html:  { label: "HTML",       ext: "html",  kind: "doc",  mode: "html" },
  text:  { label: "Plain text", ext: "txt",   kind: "doc",  mode: "plain" },
  pdf:   { label: "PDF",        ext: "pdf",   kind: "doc",  mode: null, outputOnly: true },   // made by the browser's print → "Save as PDF"
  docx:  { label: "Word (DOCX)", ext: "docx", kind: "doc",  mode: null, outputOnly: true },   // made by htmlToDocx (docx library) when downloaded; .docx files open via docxToMarkdown
};
export const DEFAULTS = {
  csvDelim: "auto", csvHeader: true, typed: true, unflatten: false,           // reading CSV / TSV (typed also for XML)
  outDelim: ",", outHeader: true, arrays: "json",                            // writing CSV / TSV
  jsonIndent: "2", xmlRoot: "root", xmlRow: "row", xmlIndent: "2", yamlIndent: "2",
  mdBreaks: false, textBreaks: true,                                         // reading Markdown / plain text
  htmlFull: true, mdHeading: "atx", mdBullet: "-",                           // writing HTML / Markdown
  pdfSize: "A4", pdfOrient: "portrait", pdfMargin: "18",                     // PDF page
  title: "",                                                                 // the page passes the tab's name (HTML / PDF <title>)
};

export class ConvertError extends Error {
  constructor(message, line, col) { super(message); this.line = line || 0; this.col = col || 0; }
}

// ------------------------------------------------------------------------------------------------ detection
const NUM = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/;      // exactly JSON's number grammar ("007", "+1", "1." stay text)
const quoteSplit = (line, d) => Papa.parse(line, { delimiter: d, quoteChar: '"' }).data[0] || [];

export function detectFormat(text) {
  const head = text.slice(0, 8000).replace(/^﻿/, "").trimStart();
  if (!head) return "text";
  const lines = head.split(/\r?\n/).filter((l) => l.trim());
  if (head[0] === "{" || head[0] === "[") {
    // JSON Lines: several lines, each one a whole JSON value on its own
    if (lines.length > 1 && lines.slice(0, 5).every((l) => { try { ljParse(l); return true; } catch (e) { return false; } })) return "jsonl";
    return "json";
  }
  if (head[0] === "<") {
    if (/^<!doctype html|^<html[\s>]|^<(head|body|div|p|span|table|h[1-6]|ul|ol|section|article|main|style|script|a|img)[\s>/]/i.test(head)) return "html";
    return "xml";
  }
  if (/^---\s*$/m.test(lines[0] || "") && lines.length > 1) return "yaml";
  const sample = lines.slice(0, 8);
  if (sample.length >= 2) {
    for (const [d, f] of [["\t", "tsv"], [",", "csv"], [";", "csv"], ["|", "csv"]]) {
      const n = quoteSplit(sample[0], d).length;
      if (n > 1 && sample.every((l) => quoteSplit(l, d).length === n)) return f;
    }
  }
  const md = /^(#{1,6}\s|\s*[-*+]\s+\S|\s*\d+\.\s+\S|```|>\s|\|.*\|\s*$)|\*\*\S|\[[^\]]+\]\([^)]+\)/m;
  const body = lines.filter((l) => !/^\s*#/.test(l)).slice(0, 20);
  const yamlLine = /^\s*(?:-\s+\S|-\s*$|[\w"'][\w .'"/-]*:(?:\s|$))/;
  if (body.length && body.filter((l) => yamlLine.test(l)).length / body.length >= 0.8 && body.some((l) => /:(\s|$)/.test(l))
      && !/^#{1,6}\s/m.test(head)) return "yaml";
  if (md.test(head)) return "md";
  return "text";
}

// ------------------------------------------------------------------------------------------------ helpers
const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v) && !isLosslessNumber(v);
const typedValue = (s) => s === "true" ? true : s === "false" ? false : s === "null" ? null : NUM.test(s) ? new LosslessNumber(s) : s;
function lineCol(text, pos) {
  let line = 1, last = -1;
  for (let i = 0; i < pos && i < text.length; i++) if (text.charCodeAt(i) === 10) { line++; last = i; }
  return [line, pos - last];
}
// anything a reader produced that is not already the shared shape (JS numbers from YAML hex/octal, …) is normalised here
function normalize(v) {
  if (typeof v === "number") return Number.isFinite(v) ? new LosslessNumber(String(v)) : String(v);
  if (typeof v === "bigint") return new LosslessNumber(v.toString());
  if (v instanceof Date) return v.toISOString();
  if (Array.isArray(v)) return v.map(normalize);
  if (isObj(v)) { const o = {}; for (const k of Object.keys(v)) o[k] = normalize(v[k]); return o; }
  return v === undefined ? null : v;
}
const indentOf = (v) => v === "tab" ? "\t" : v === "min" ? "" : " ".repeat(+v || 2);

// ------------------------------------------------------------------------------------------------ readers
function readJson(text) {
  try { return ljParse(text.replace(/^﻿/, "")); }
  catch (e) {
    const m = /position (\d+)/.exec(e.message), [l, c] = m ? lineCol(text, +m[1]) : [0, 0];
    throw new ConvertError("JSON: " + e.message.replace(/ at position \d+/, ""), l, c);
  }
}
function readJsonl(text) {
  const out = [], lines = text.replace(/^﻿/, "").split(/\r?\n/);
  lines.forEach((l, i) => {
    if (!l.trim()) return;
    try { out.push(ljParse(l)); }
    catch (e) { const m = /position (\d+)/.exec(e.message); throw new ConvertError("JSON Lines: " + e.message.replace(/ at position \d+/, ""), i + 1, m ? +m[1] + 1 : 1); }
  });
  return out;
}
function setPath(o, parts, v) {
  let cur = o;
  for (let i = 0; i < parts.length - 1; i++) { if (!isObj(cur[parts[i]])) cur[parts[i]] = {}; cur = cur[parts[i]]; }
  cur[parts[parts.length - 1]] = v;
}
function arraysBack(v) {   // objects whose keys are exactly 0..n-1 (made by "tags.0, tags.1" columns) become arrays again
  if (!isObj(v)) return v;
  const keys = Object.keys(v);
  for (const k of keys) v[k] = arraysBack(v[k]);
  return keys.length && keys.every((k, i) => k === String(i)) ? keys.map((k) => v[k]) : v;
}
function readCsv(text, o, tsv) {
  const delimiter = tsv ? "\t" : o.csvDelim === "auto" ? "" : o.csvDelim === "tab" ? "\t" : o.csvDelim;
  const r = Papa.parse(text.replace(/^﻿/, ""), { delimiter, skipEmptyLines: "greedy" });
  const bad = r.errors.find((e) => e.type !== "Delimiter");   // "could not guess the delimiter" = one column, which is fine
  if (bad) throw new ConvertError(`${tsv ? "TSV" : "CSV"}: ${bad.message}`, (bad.row ?? 0) + 1, 1);
  const rows = r.data, val = (s) => o.typed ? typedValue(s) : s;
  if (!rows.length) return [];
  if (!o.csvHeader) return rows.map((row) => row.map(val));
  const head = rows[0].map((h, i) => h.trim() || `column${i + 1}`), seen = {};
  const names = head.map((h) => { seen[h] = (seen[h] || 0) + 1; return seen[h] > 1 ? `${h}_${seen[h]}` : h; });
  return rows.slice(1).map((row) => {
    const rec = {};
    names.forEach((n, i) => { const v = val(row[i] ?? ""); if (o.unflatten && n.includes(".")) setPath(rec, n.split("."), v); else rec[n] = v; });
    if (row.length > names.length) rec._extra = row.slice(names.length).map(val);   // more cells than headers: kept, not dropped
    return o.unflatten ? arraysBack(rec) : rec;
  });
}
function readXml(text, o) {
  const v = XMLValidator.validate(text.replace(/^﻿/, ""));
  if (v !== true) throw new ConvertError("XML: " + v.err.msg, v.err.line, v.err.col);
  const p = new XMLParser({ ignoreAttributes: false, attributeNamePrefix: "@", textNodeName: "#text", parseTagValue: false,
    parseAttributeValue: false, ignoreDeclaration: true, ignorePiTags: true, trimValues: true });
  const walk = (x) => {
    if (Array.isArray(x)) return x.map(walk);
    if (isObj(x)) {   // attributes first (the parser puts them last), so they come out as the first columns / keys
      const out = {}, keys = Object.keys(x);
      for (const k of keys.filter((k) => k[0] === "@")) out[k] = walk(x[k]);
      for (const k of keys.filter((k) => k[0] !== "@")) out[k] = walk(x[k]);
      return out;
    }
    return typeof x === "string" && o.typed ? typedValue(x) : x;
  };
  return walk(p.parse(text.replace(/^﻿/, "")));
}
function yamlTags(tags) {   // YAML 1.2 core schema, but decimal ints / floats are kept as their exact digits
  return tags.map((t) => (t.tag === "tag:yaml.org,2002:int" || t.tag === "tag:yaml.org,2002:float") && t.resolve
    ? { ...t, resolve: (s, ...r) => NUM.test(s) ? new LosslessNumber(s) : t.resolve(s, ...r) } : t);
}
function readYaml(text) {
  const docs = yamlParseAll(text, { customTags: yamlTags, uniqueKeys: true });
  const list = Array.isArray(docs) ? docs : [docs];
  for (const d of list) {
    if (d.errors && d.errors.length) {
      const e = d.errors[0], p = e.linePos && e.linePos[0];
      throw new ConvertError("YAML: " + e.message.split("\n")[0].replace(/ at line \d+, column \d+:?$/, ""), p ? p.line : 0, p ? p.col : 0);
    }
  }
  const vals = list.map((d) => d.toJS({ maxAliasCount: 1000 }));
  return vals.length === 1 ? vals[0] : vals;   // several "---" documents → an array of them
}

export function readData(text, fmt, opts) {
  const o = { ...DEFAULTS, ...opts };
  const v = fmt === "json" ? readJson(text) : fmt === "jsonl" ? readJsonl(text) : fmt === "csv" ? readCsv(text, o, false)
    : fmt === "tsv" ? readCsv(text, o, true) : fmt === "xml" ? readXml(text, o) : fmt === "yaml" ? readYaml(text) : null;
  if (v === null && !["json", "yaml"].includes(fmt)) throw new ConvertError(`Reading ${FORMATS[fmt]?.label || fmt} as data is not supported.`);
  return normalize(v);
}

// ------------------------------------------------------------------------------------------------ table shape (CSV / TSV / JSON Lines)
// Find the list of records inside any value: an array as is; {root: {row: [...]}} (XML-style wrappers with ONE key) is
// opened until a list appears; any other object is one record; a bare value is one record {value}.
export function toRecords(v) {
  if (Array.isArray(v)) return v;
  let cur = v;
  while (isObj(cur)) {
    const keys = Object.keys(cur);
    if (keys.length !== 1) break;
    const inner = cur[keys[0]];
    if (Array.isArray(inner)) return inner;
    if (!isObj(inner)) break;
    cur = inner;
  }
  return isObj(cur) ? [cur] : [{ value: cur }];
}
const cellText = (v) => v === null || v === undefined ? "" : isLosslessNumber(v) ? v.value : typeof v === "string" ? v
  : typeof v === "boolean" ? String(v) : ljStringify(v);
function flatten(v, arrays, prefix, out) {
  if (isObj(v)) {
    const keys = Object.keys(v);
    if (!keys.length && prefix) out[prefix] = "";
    for (const k of keys) flatten(v[k], arrays, prefix ? prefix + "." + k : k, out);
  } else if (Array.isArray(v) && arrays === "index") {
    if (!v.length) out[prefix] = "";
    v.forEach((x, i) => flatten(x, arrays, prefix + "." + i, out));
  } else if (Array.isArray(v) && arrays === "join" && v.every((x) => !isObj(x) && !Array.isArray(x))) {
    out[prefix] = v.map(cellText).join("; ");
  } else out[prefix || "value"] = cellText(v);
  return out;
}
// → { header: [...] | null, rows: [[...]] } — columns in first-seen order across ALL records (a key only row 500 has still gets a column)
export function toTable(v, arrays = "json") {
  const recs = toRecords(v);
  if (recs.length && recs.every(Array.isArray) && recs.every((r) => r.every((x) => !isObj(x) && !Array.isArray(x))))
    return { header: null, rows: recs.map((r) => r.map(cellText)) };   // a list of plain rows (CSV read without a header)
  const flat = recs.map((r) => isObj(r) ? flatten(r, arrays, "", {}) : { value: cellText(r) });
  const cols = [], seen = new Set();
  for (const f of flat) for (const k of Object.keys(f)) if (!seen.has(k)) { seen.add(k); cols.push(k); }
  return { header: cols, rows: flat.map((f) => cols.map((c) => f[c] ?? "")) };
}

// ------------------------------------------------------------------------------------------------ writers
function writeCsv(v, o, tsv) {
  const { header, rows } = toTable(v, o.arrays);
  const delimiter = tsv ? "\t" : o.outDelim === "tab" ? "\t" : o.outDelim;
  const data = header && o.outHeader ? [header, ...rows] : rows;
  if (!data.length) return "";
  return Papa.unparse(data, { delimiter, newline: "\n", quotes: false, escapeFormulae: false }) + "\n";
}
function writeJson(v, o) {
  const ind = o.jsonIndent === "min" ? undefined : indentOf(o.jsonIndent);
  return ljStringify(v, null, ind) + "\n";
}
function writeJsonl(v) { return toRecords(v).map((r) => ljStringify(r)).join("\n") + "\n"; }

const XML_NAME = /^[A-Za-z_][\w.-]*$/;
function xmlName(k, fallback) {
  let n = String(k).trim().replace(/[^\w.-]+/g, "_");
  if (!n) return fallback;
  if (!/^[A-Za-z_]/.test(n)) n = "_" + n;
  if (/^xml/i.test(n)) n = "_" + n;      // names starting with "xml" are reserved
  return n;
}
function xmlPrep(v, row) {   // shared shape → fast-xml-parser builder input (names made valid, values as text)
  if (Array.isArray(v)) return v.map((x) => Array.isArray(x) ? { [row]: xmlPrep(x, row) } : xmlPrep(x, row));
  if (isObj(v)) {
    const out = {};
    for (const k of Object.keys(v)) {
      const val = v[k];
      if (k === "#text") { out[k] = cellText(val); continue; }
      if (k[0] === "@" && !isObj(val) && !Array.isArray(val)) { out["@" + xmlName(k.slice(1), "attr")] = cellText(val); continue; }
      const name = xmlName(k[0] === "@" ? k.slice(1) : k, "item");
      out[name] = xmlPrep(val, row);
    }
    return out;
  }
  return cellText(v);
}
function writeXml(v, o) {
  const root = XML_NAME.test(o.xmlRoot) ? o.xmlRoot : "root", row = XML_NAME.test(o.xmlRow) ? o.xmlRow : "row";
  let tree;
  const keys = isObj(v) ? Object.keys(v).filter((k) => k[0] !== "@" && k !== "#text") : [];
  if (isObj(v) && keys.length === 1 && Object.keys(v).length === 1 && isObj(v[keys[0]])) tree = xmlPrep(v, row);   // already has one root element
  else if (Array.isArray(v)) tree = { [root]: { [row]: xmlPrep(v, row) } };
  else tree = { [root]: xmlPrep(v, row) };
  const b = new XMLBuilder({ ignoreAttributes: false, attributeNamePrefix: "@", textNodeName: "#text", format: true,
    indentBy: indentOf(o.xmlIndent), suppressEmptyNode: false });
  return '<?xml version="1.0" encoding="UTF-8"?>\n' + b.build(tree).replace(/^\n+/, "");
}
const yamlNumberTag = { identify: (x) => isLosslessNumber(x), tag: "tag:yaml.org,2002:float", default: true,
  resolve: (s) => new LosslessNumber(s), stringify: (item) => item.value.value };
function writeYaml(v, o) {
  // written as YAML 1.1 so strings such as yes / no / on / 007 are quoted — then old readers (PyYAML) read them as text too
  return yamlStringify(v, { version: "1.1", indent: +o.yamlIndent || 2, lineWidth: 0, customTags: [yamlNumberTag], aliasDuplicateObjects: false });
}

export function writeData(v, fmt, opts) {
  const o = { ...DEFAULTS, ...opts };
  switch (fmt) {
    case "csv": return writeCsv(v, o, false);
    case "tsv": return writeCsv(v, o, true);
    case "json": return writeJson(v, o);
    case "jsonl": return writeJsonl(v);
    case "xml": return writeXml(v, o);
    case "yaml": return writeYaml(v, o);
    default: throw new ConvertError(`Writing ${FORMATS[fmt]?.label || fmt} is not supported yet.`);
  }
}

// Compare → "As data": any data text as formatted JSON with object keys sorted (lists keep their order), numbers exact.
export function canonicalData(text, fmt, opts) {
  const sortKeys = (v) => Array.isArray(v) ? v.map(sortKeys)
    : isObj(v) ? Object.fromEntries(Object.keys(v).sort().map((k) => [k, sortKeys(v[k])])) : v;
  return ljStringify(sortKeys(readData(text, fmt, { ...DEFAULTS, ...opts })), null, 2) + "\n";
}

// One call for the page: text in one format → text in another. Returns { text, info }.
export function convert(text, from, to, opts) {
  const fromKind = FORMATS[from]?.kind, toKind = FORMATS[to]?.kind, F = (f) => FORMATS[f]?.label || f;
  if (!fromKind || !toKind || FORMATS[from].outputOnly) throw new ConvertError(`${F(from)} → ${F(to)} is not supported.`);
  if (fromKind === "doc" && toKind === "data")
    throw new ConvertError(`A document (${F(from)}) cannot be turned into data — choose Markdown, HTML, Plain text or PDF.`);
  if (fromKind === "data" && toKind === "doc") return dataToDoc(readData(text, from, opts), to, { ...DEFAULTS, ...opts });
  if (fromKind === "doc") return convertDoc(text, from, to, { ...DEFAULTS, ...opts });
  const value = readData(text, from, opts);
  const out = writeData(value, to, opts);
  const recs = ["csv", "tsv", "jsonl"].includes(to) ? toRecords(value).length : null;
  return { text: out, info: recs !== null ? `${recs.toLocaleString()} row(s)` : "" };
}

// ================================================================================================ documents (Markdown / HTML / text / PDF)
// Markdown → HTML and text → HTML / Markdown are plain string work (run in node too). Anything that has to READ HTML
// (HTML → Markdown / text, Markdown → text) needs the browser's DOMParser. PDF = a print-ready HTML page; the page shows it
// in a script-less frame and the browser's print dialog saves it as PDF (real, selectable text; no PDF library).
const escHtml = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const isFullHtml = (h) => /<!doctype html|<html[\s>]|<body[\s>]/i.test(h.slice(0, 2000));
function needDom() {
  if (typeof DOMParser === "undefined") throw new ConvertError("Reading HTML needs the browser (DOMParser).");
  return new DOMParser();
}

export const DOC_CSS = `
  body { font-family: "Segoe UI", system-ui, -apple-system, Roboto, Arial, sans-serif; font-size: 15px; line-height: 1.55; color: #1c2035; }
  h1, h2, h3, h4, h5, h6 { line-height: 1.25; margin: 1.3em 0 0.5em; } h1 { font-size: 1.9em; } h2 { font-size: 1.45em; } h3 { font-size: 1.2em; }
  h1:first-child, h2:first-child, h3:first-child { margin-top: 0; }
  p, ul, ol, pre, table, blockquote { margin: 0 0 0.9em; } ul, ol { padding-left: 1.6em; } li { margin: 0.15em 0; }
  a { color: #3343c9; } img { max-width: 100%; } hr { border: 0; border-top: 1px solid #d5d9e6; margin: 1.4em 0; }
  code { font-family: "Cascadia Code", Consolas, Menlo, monospace; font-size: 0.9em; background: #f1f3f9; padding: 0.1em 0.35em; border-radius: 4px; }
  pre { background: #f1f3f9; padding: 10px 12px; border-radius: 6px; overflow-x: auto; white-space: pre-wrap; } pre code { background: none; padding: 0; }
  blockquote { border-left: 4px solid #c9cfe3; padding: 0.1em 1em; color: #4a5068; }
  table { border-collapse: collapse; } th, td { border: 1px solid #cfd4e2; padding: 5px 9px; text-align: left; vertical-align: top; } th { background: #f1f3f9; }
  table.data { font-size: 0.9em; } table.data td, table.data th { padding: 4px 8px; } table.data .num { text-align: right; }`;

function textToHtml(text, o) {
  const paras = text.replace(/\r\n?/g, "\n").split(/\n[ \t]*\n+/).map((p) => p.replace(/^\n+|\n+$/g, "")).filter((p) => p.trim());
  return paras.map((p) => "<p>" + escHtml(p).split("\n").join(o.textBreaks ? "<br>\n" : "\n") + "</p>").join("\n") + "\n";
}
function textToMd(text, o) {
  const escLine = (l) => l
    .replace(/([\\`*_[\]<>|~])/g, "\\$1")                         // characters that mean something inside a line
    .replace(/^(\s*)([#>+=-])/, "$1\\$2")                          // a line that would become a heading / quote / list / rule
    .replace(/^(\s*\d+)([.)])(\s|$)/, "$1\\$2$3");                 // "1. " would become a numbered list
  const paras = text.replace(/\r\n?/g, "\n").split(/\n[ \t]*\n+/).map((p) => p.replace(/^\n+|\n+$/g, "")).filter((p) => p.trim());
  return paras.map((p) => p.split("\n").map(escLine).join(o.textBreaks ? "\\\n" : "\n")).join("\n\n") + "\n";
}
function mdToHtml(text, o) { return marked.parse(text, { gfm: true, breaks: !!o.mdBreaks, async: false }); }

function htmlToMd(html, o) {
  const doc = needDom().parseFromString(html, "text/html");
  doc.querySelectorAll("script, style, noscript, template, head").forEach((e) => e.remove());
  const td = new TurndownService({ headingStyle: o.mdHeading === "setext" ? "setext" : "atx", bulletListMarker: o.mdBullet === "*" ? "*" : "-",
    codeBlockStyle: "fenced", emDelimiter: "*", hr: "---" });
  td.use(turndownGfm);
  // "- item" / "1. item" with ONE space (turndown's default pads to "-   item"); nested lists indented to the text column
  td.addRule("listItem", { filter: "li", replacement(content, node, opt) {
    const parent = node.parentNode, start = parent.getAttribute && parent.getAttribute("start");
    const prefix = parent.nodeName === "OL" ? `${(start ? +start : 1) + [...parent.children].indexOf(node)}. ` : opt.bulletListMarker + " ";
    content = content.replace(/^\n+/, "").replace(/\n+$/, "\n").replace(/\n/gm, "\n" + " ".repeat(prefix.length));
    return prefix + content + (node.nextSibling && !/\n$/.test(content) ? "\n" : "");
  } });
  // a <pre> that is not exactly one <code> is still one code block (turndown only fences <pre><code>, and then only that first
  // <code>'s text: a Word file's code paragraphs arrive as <pre>text<code>…</code>…<br></pre>)
  td.addRule("barePre", { filter: (n) => n.nodeName === "PRE" && !(n.childNodes.length === 1 && n.firstChild.nodeName === "CODE"),
    replacement: (_, n) => {
      const c = n.cloneNode(true); c.querySelectorAll("br").forEach((b) => b.replaceWith("\n"));
      const t = c.textContent.replace(/\n$/, ""), f = /```/.test(t) ? "~~~" : "```";
      return `\n\n${f}\n${t}\n${f}\n\n`;
    } });
  return td.turndown(doc.body).replace(/\n{3,}/g, "\n\n").trim() + "\n";
}
// HTML → readable plain text: blocks on their own lines, lists with "- " / "1. ", table cells tab-separated, links as "text (url)"
const BLOCKS = new Set(["p", "div", "section", "article", "header", "footer", "main", "nav", "aside", "h1", "h2", "h3", "h4", "h5", "h6",
  "ul", "ol", "table", "blockquote", "figure", "figcaption", "form", "fieldset", "address", "dl", "dt", "dd", "details", "summary"]);
function htmlToText(html) {
  const doc = needDom().parseFromString(html, "text/html");
  doc.querySelectorAll("script, style, noscript, template, head").forEach((e) => e.remove());
  const keep = [];   // <pre> text is put back untouched after whitespace clean-up
  const walk = (n, depth) => {
    if (n.nodeType === 3) return n.nodeValue.replace(/\s+/g, " ");
    if (n.nodeType !== 1) return "";
    const tag = n.tagName.toLowerCase(), kids = () => [...n.childNodes].map((c) => walk(c, depth)).join("");
    switch (tag) {
      case "br": return "\n";
      case "hr": return "\n\n";
      case "img": return n.getAttribute("alt") ? `[${n.getAttribute("alt")}]` : "";
      case "pre": keep.push(n.textContent.replace(/\n$/, "")); return `\n\n\u0000${keep.length - 1}\u0000\n\n`;
      case "a": { const t = kids(), h = n.getAttribute("href") || ""; return /^https?:|^mailto:/i.test(h) && h.replace(/^mailto:/i, "") !== t.trim() ? `${t} (${h})` : t; }
      case "ul": case "ol": {
        let i = 0;
        const items = [...n.children].filter((c) => c.tagName.toLowerCase() === "li").map((li) => {
          i++;
          const body = [...li.childNodes].map((c) => walk(c, depth + 1)).join("").trim().replace(/\n{2,}/g, "\n");
          return "\n" + "\u0001".repeat(depth) + (tag === "ol" ? `${i}. ` : "- ") + body;
        }).join("");
        return depth ? items : "\n\n" + items + "\n\n";
      }
      case "tr": return "\n" + [...n.children].map((c) => walk(c, depth).trim()).join("\t");
      case "td": case "th": return kids();
      default: return BLOCKS.has(tag) ? "\n\n" + kids() + "\n\n" : kids();
    }
  };
  let t = walk(doc.body, 0);
  t = t.replace(/ *\n */g, "\n").replace(/ {2,}/g, " ").replace(/\n{3,}/g, "\n\n").replace(/^\n+|\s+$/g, "");   // tabs (table cells) stay
  t = t.replace(/\u0001/g, "  ").replace(/\u0000(\d+)\u0000/g, (_, i) => keep[+i]);
  return t + "\n";
}

function htmlPage(body, title, extraCss) {
  return `<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n` +
    `<title>${escHtml(title || "Document")}</title>\n<style>${DOC_CSS}\n  body { max-width: 860px; margin: 2em auto; padding: 0 1.2em; }${extraCss || ""}\n</style>\n</head>\n<body>\n${body.trim()}\n</body>\n</html>\n`;
}
// The print-ready page for "Save as PDF". On screen it looks like sheets of paper; when printed, @page sets size and margins.
export function pdfPage(html, o) {
  const sizes = { A4: [210, 297], Letter: [215.9, 279.4], Legal: [215.9, 355.6], A5: [148, 210] };
  let [w, h] = sizes[o.pdfSize] || sizes.A4; if (o.pdfOrient === "landscape") [w, h] = [h, w];
  const m = Math.min(Math.max(+o.pdfMargin || 18, 0), 50);
  const page = `@page { size: ${w}mm ${h}mm; margin: ${m}mm; }
  @media screen { html { background: #e4e7f1; } body.sheet { box-sizing: border-box; width: ${w}mm; min-height: ${h}mm; margin: 16px auto; padding: ${m}mm;
                  background: #fff; box-shadow: 0 2px 14px rgba(0,0,0,0.18); } }
  @media print { body.sheet { margin: 0; padding: 0; } }
  h1, h2, h3, h4 { break-after: avoid; } pre, blockquote, tr, img, figure { break-inside: avoid; }`;
  if (isFullHtml(html)) {   // the user's own page: keep its styles, add only the page size / margins and the sheet look
    const style = `<style>${page}</style>`;
    let out = /<\/head>/i.test(html) ? html.replace(/<\/head>/i, style + "\n</head>") : html.replace(/<body/i, style + "\n<body");
    out = out.replace(/<body([^>]*)>/i, (m0, attrs) => /class\s*=/.test(attrs) ? m0.replace(/class\s*=\s*(["'])/, 'class=$1sheet ') : `<body${attrs} class="sheet">`);
    return out;
  }
  return `<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="UTF-8">\n<title>${escHtml(o.title || "Document")}</title>\n<style>${DOC_CSS}\n  ${page}\n</style>\n</head>\n<body class="sheet">\n${html.trim()}\n</body>\n</html>\n`;
}
const words = (html) => { const t = html.replace(/<style[\s\S]*?<\/style>|<script[\s\S]*?<\/script>|<[^>]+>/gi, " ").replace(/&\w+;|&#\d+;/g, " "); return (t.match(/[\p{L}\p{N}]+/gu) || []).length; };

// Data → a document: the same rows / columns CSV would get (toTable: nested keys as a.b, lists per the "lists" option), as a
// Markdown table, an aligned plain-text table, or an HTML table (→ HTML page / PDF / Word). Columns whose every filled cell is a
// number are right-aligned (class "num"; Word gets right-aligned paragraphs too).
const mdCell = (s) => s.replace(/\\/g, "\\\\").replace(/\|/g, "\\|").replace(/\r?\n/g, "<br>").trim();
function dataToDoc(v, to, o) {
  const { header, rows } = toTable(v, o.arrays);
  const cols = Math.max(header ? header.length : 0, ...rows.map((r) => r.length), 0);
  const head = header || Array.from({ length: cols }, (_, i) => `Column ${i + 1}`);
  const num = head.map((_, c) => rows.some((r) => (r[c] ?? "") !== "") && rows.every((r) => (r[c] ?? "") === "" || NUM.test(r[c])));
  const info = `${rows.length.toLocaleString()} row(s) × ${cols} column(s)`;
  if (!cols) return { text: "", info: "no rows", preview: null };
  if (to === "md") {
    const line = (cells) => "| " + head.map((_, c) => mdCell(cells[c] ?? "")).join(" | ") + " |";
    const rule = "| " + head.map((_, c) => num[c] ? "---:" : "---").join(" | ") + " |";
    return { text: [line(head), rule, ...rows.map(line)].join("\n") + "\n", info, preview: null };
  }
  if (to === "text") {   // columns lined up with spaces; a cell's line breaks become spaces
    const flat = (x) => String(x ?? "").replace(/\s*\r?\n\s*/g, " ");
    const all = [head, ...rows].map((r) => head.map((_, c) => flat(r[c])));
    const w = head.map((_, c) => Math.max(...all.map((r) => [...r[c]].length)));
    const pad = (x, c) => num[c] ? x.padStart(w[c]) : x.padEnd(w[c]);
    const line = (r) => r.map(pad).join("  ").replace(/\s+$/, "");
    return { text: [line(all[0]), w.map((n) => "-".repeat(n)).join("  "), ...all.slice(1).map(line)].join("\n") + "\n", info, preview: null };
  }
  const cell = (tag, x, c) => `<${tag}${num[c] ? ' class="num"' : ""}>${escHtml(x ?? "").replace(/\r?\n/g, "<br>")}</${tag}>`;
  const html = `<table class="data">\n<thead><tr>${head.map((h, c) => cell("th", h, c)).join("")}</tr></thead>\n<tbody>\n` +
    rows.map((r) => `<tr>${head.map((_, c) => cell("td", r[c], c)).join("")}</tr>`).join("\n") + "\n</tbody>\n</table>\n";
  if (to === "html") return { text: o.htmlFull ? htmlPage(html, o.title) : html, info, preview: "html" };
  if (to === "docx") return { text: pdfPage(html, o), html, info: `${info} · ${o.pdfSize} ${o.pdfOrient}`, preview: "docx" };
  return { text: pdfPage(html, o), info: `${info} · ${o.pdfSize} ${o.pdfOrient}`, preview: "pdf" };
}

function convertDoc(text, from, to, o) {
  if (to === from && to !== "html") return { text, info: "same format — nothing to change", preview: null };
  if (from === "html" && to === "html") {   // tidy only: a fragment can become a full page
    const out = o.htmlFull && !isFullHtml(text) ? htmlPage(text, o.title) : text;
    return { text: out, info: `${words(out).toLocaleString()} words`, preview: "html" };
  }
  if (to === "text") { const t = htmlToText(from === "md" ? mdToHtml(text, o) : text); return { text: t, info: `${words(escHtml(t)).toLocaleString()} words`, preview: null }; }
  if (to === "md") { const m = from === "text" ? textToMd(text, o) : htmlToMd(text, o); return { text: m, info: "", preview: null }; }
  const html = from === "md" ? mdToHtml(text, o) : from === "text" ? textToHtml(text, o) : text;   // to html / pdf
  if (to === "html") {
    const out = o.htmlFull ? htmlPage(html, o.title) : html;
    return { text: out, info: `${words(html).toLocaleString()} words`, preview: "html" };
  }
  // DOCX: the preview is the same paper-sheet page as PDF; the Word file itself is made from `html` by htmlToDocx on Download
  if (to === "docx") return { text: pdfPage(html, o), html, info: `${words(html).toLocaleString()} words · ${o.pdfSize} ${o.pdfOrient}`, preview: "docx" };
  return { text: pdfPage(html, o), info: `${words(html).toLocaleString()} words · ${o.pdfSize} ${o.pdfOrient}`, preview: "pdf" };
}

// ================================================================================================ Word (.docx out, .docx in)
// DOCX out: the same HTML the PDF uses, walked element by element into the docx library's objects (headings, paragraphs,
// bold / italic / underline / strike / code, links, nested lists, tables, code blocks, quotes, rules). Images become
// "[image: alt text]". The library (vendor/docx-bundle.js, ~230 KB) is fetched only when a .docx is actually made.
// DOCX in: mammoth (vendor/mammoth-bundle.js, ~300 KB) reads the file into HTML, fetched only when a .docx is opened.
let DX = null;
const loadDocx = async () => DX || (DX = await import("./vendor/docx-bundle.js?v=1"));
const TWIP = 1440 / 25.4;   // twentieths of a point per millimetre
const MONO = "Consolas";

export const DOCX_STYLES = {   // Word styles: the same look as DOC_CSS (sizes are half-points)
  default: {
    document: { run: { font: "Calibri", size: 22, color: "1C2035" }, paragraph: { spacing: { after: 140, line: 276, lineRule: "auto" } } },
    heading1: { run: { font: "Calibri", size: 38, bold: true, color: "1C2035" }, paragraph: { spacing: { before: 360, after: 140 }, keepNext: true } },
    heading2: { run: { font: "Calibri", size: 30, bold: true, color: "1C2035" }, paragraph: { spacing: { before: 300, after: 120 }, keepNext: true } },
    heading3: { run: { font: "Calibri", size: 26, bold: true, color: "1C2035" }, paragraph: { spacing: { before: 240, after: 100 }, keepNext: true } },
    heading4: { run: { font: "Calibri", size: 23, bold: true, color: "1C2035" }, paragraph: { spacing: { before: 200, after: 80 }, keepNext: true } },
    heading5: { run: { font: "Calibri", size: 22, bold: true, italics: true, color: "1C2035" }, paragraph: { spacing: { before: 200, after: 80 }, keepNext: true } },
    heading6: { run: { font: "Calibri", size: 22, italics: true, color: "4A5068" }, paragraph: { spacing: { before: 200, after: 80 }, keepNext: true } },
    hyperlink: { run: { color: "3343C9", underline: { type: "single" } } },
  },
  // named styles, so Word users see "Code" / "Quote" in the style list, and so docxToHtml can turn them back into code / quotes
  paragraphStyles: [
    { id: "Code", name: "Code", basedOn: "Normal", quickFormat: true,
      run: { font: MONO, size: 19 }, paragraph: { spacing: { after: 0, line: 240, lineRule: "auto" }, shading: { type: "clear", fill: "F1F3F9", color: "auto" } } },
    { id: "Quote", name: "Quote", basedOn: "Normal", quickFormat: true, run: { color: "4A5068" } },
  ],
  characterStyles: [{ id: "InlineCode", name: "Inline Code", basedOn: "DefaultParagraphFont", run: { font: MONO, size: 20, shading: { type: "clear", fill: "F1F3F9", color: "auto" } } }],
};

// HTML (fragment or full page) → a Blob holding the .docx. o: pdfSize / pdfOrient / pdfMargin / title (shared with PDF).
export async function htmlToDocx(html, o) {
  o = { ...DEFAULTS, ...o };
  const D = await loadDocx();
  const doc = needDom().parseFromString(html, "text/html");
  doc.querySelectorAll("script, style, noscript, template, head").forEach((e) => e.remove());
  const sizes = { A4: [210, 297], Letter: [215.9, 279.4], Legal: [215.9, 355.6], A5: [148, 210] };
  const [pw, ph] = sizes[o.pdfSize] || sizes.A4, land = o.pdfOrient === "landscape";
  const margin = Math.round(Math.min(Math.max(+o.pdfMargin || 18, 0), 50) * TWIP);
  const textWidth = Math.round((land ? ph : pw) * TWIP) - 2 * margin;   // twips between the margins (for table columns)
  const body = walkDocx(D, doc.body, textWidth);
  const lvls = (fmt) => Array.from({ length: 9 }, (_, l) => ({ level: l, format: fmt === "ul" ? D.LevelFormat.BULLET : [D.LevelFormat.DECIMAL, D.LevelFormat.LOWER_LETTER, D.LevelFormat.LOWER_ROMAN][l % 3],
    text: fmt === "ul" ? ["•", "◦", "▪"][l % 3] : `%${l + 1}.`, alignment: D.AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 400 * (l + 1) + 160, hanging: 300 } }, ...(fmt === "ul" ? { run: { font: "Calibri" } } : {}) } }));
  const document = new D.Document({
    creator: "Toolbox Text Editor", title: o.title || "Document", styles: DOCX_STYLES,
    numbering: { config: [{ reference: "ul", levels: lvls("ul") }, { reference: "ol", levels: lvls("ol") },
      ...body.starts.map((s) => ({ reference: "ol-" + s, levels: lvls("ol").map((l) => ({ ...l, start: s })) }))] },
    sections: [{ properties: { page: { size: { width: Math.round(pw * TWIP), height: Math.round(ph * TWIP), orientation: land ? D.PageOrientation.LANDSCAPE : D.PageOrientation.PORTRAIT },
      margin: { top: margin, right: margin, bottom: margin, left: margin } } }, children: body.children.length ? body.children : [new D.Paragraph({})] }],
  });
  return D.Packer.toBlob(document);
}

const DX_BLOCK = new Set([...BLOCKS, "li", "pre", "hr", "tr", "td", "th", "thead", "tbody", "tfoot", "caption", "body"]);
function walkDocx(D, root, textWidth) {
  const children = [], starts = new Set();
  let listInstance = 0;
  // ---- inline: collect {text, f (format), link} pieces, then fix whitespace across them, then make runs
  const inlinePieces = (node, f, link, out) => {
    for (const n of node.childNodes) {
      if (n.nodeType === 3) { out.push({ text: f.pre ? n.nodeValue : n.nodeValue.replace(/\s+/g, " "), f, link }); continue; }
      if (n.nodeType !== 1) continue;
      const tag = n.tagName.toLowerCase();
      if (DX_BLOCK.has(tag) || tag === "ul" || tag === "ol" || tag === "table") continue;   // handled by the block walker
      if (tag === "br") { out.push({ br: true, f, link }); continue; }
      if (tag === "img") { const alt = (n.getAttribute("alt") || "").trim(); out.push({ text: alt ? `[image: ${alt}]` : "[image]", f: { ...f, italics: true, color: "6B7088" }, link }); continue; }
      const g = { ...f };
      if (tag === "strong" || tag === "b") g.bold = true;
      else if (tag === "em" || tag === "i" || tag === "cite" || tag === "dfn") g.italics = true;
      else if (tag === "u" || tag === "ins") g.underline = true;
      else if (tag === "s" || tag === "del" || tag === "strike") g.strike = true;
      else if (tag === "code" || tag === "kbd" || tag === "samp" || tag === "tt") g.code = true;
      else if (tag === "sup") g.sup = true;
      else if (tag === "sub") g.sub = true;
      else if (tag === "mark") g.mark = true;
      let l = link;
      if (tag === "a") { const h = (n.getAttribute("href") || "").trim(); if (/^(https?:|mailto:)/i.test(h)) l = { href: h }; }
      inlinePieces(n, g, l, out);
    }
    return out;
  };
  const tidy = (pieces) => {   // HTML whitespace: one space between words, none at the start / end of a paragraph or line
    let prevSpace = true;
    for (const p of pieces) {
      if (p.br) { prevSpace = true; continue; }
      if (p.f.pre) { prevSpace = false; continue; }
      if (prevSpace) p.text = p.text.replace(/^ /, "");
      if (p.text) prevSpace = p.text.endsWith(" ");
    }
    for (let i = pieces.length - 1; i >= 0; i--) {   // trailing spaces before a line break / the end
      const p = pieces[i]; if (p.f.pre) break;
      if (p.br) continue;
      p.text = p.text.replace(/ +$/, ""); if (p.text) break;
    }
    return pieces.filter((p) => p.br || p.text);
  };
  const run = (p, extra) => {
    const f = p.f, opts = { text: p.text, bold: f.bold, italics: f.italics, strike: f.strike, color: f.color, ...extra };
    if (p.br) return new D.TextRun({ break: 1 });
    if (f.underline) opts.underline = {};
    if (f.code) opts.style = "InlineCode";
    if (f.sup) opts.superScript = true;
    if (f.sub) opts.subScript = true;
    if (f.mark) opts.highlight = "yellow";
    if (p.link) opts.style = "Hyperlink";
    return new D.TextRun(opts);
  };
  const runs = (pieces) => {
    const out = [];
    for (let i = 0; i < pieces.length; i++) {
      const p = pieces[i];
      if (!p.link) { out.push(run(p)); continue; }
      const group = [];
      while (i < pieces.length && pieces[i].link === p.link) group.push(run(pieces[i++]));
      i--;
      out.push(new D.ExternalHyperlink({ link: p.link.href, children: group }));
    }
    return out;
  };
  // ---- blocks: ctx = { level (list depth, -1 = none), quote (depth), sink (array to add to), first (list numbering for the next paragraph) }
  const para = (pieces, ctx, props) => {
    pieces = tidy(pieces);
    if (!pieces.length) return;
    if (ctx.bold) pieces = pieces.map((x) => ({ ...x, f: { ...x.f, bold: true } }));
    const p = { children: runs(pieces), ...props };
    if (ctx.right) p.alignment = D.AlignmentType.RIGHT;
    if (ctx.cell) p.spacing = { after: 40, line: 252, lineRule: "auto" };   // table cells: compact rows
    if (ctx.first) { p.numbering = ctx.first; ctx.first = null; }
    else if (ctx.level >= 0) p.indent = { left: 400 * (ctx.level + 1) + 160 };   // a second paragraph inside a list item: lined up with its text
    if (ctx.level >= 0 && !p.heading) p.spacing = { after: 60 };   // list items sit closer together than paragraphs
    if (ctx.quote) {
      if (!p.heading) p.style = "Quote";
      p.indent = { left: (p.indent?.left || 0) + 360 * ctx.quote };
      p.border = { left: { style: D.BorderStyle.SINGLE, size: 18, color: "C9CFE3", space: 10 } };
    }
    ctx.sink.push(new D.Paragraph(p));
  };
  const container = (node, ctx) => {   // a mix of inline content and blocks: inline runs between blocks become paragraphs
    let pending = [];
    const flush = () => { if (pending.length) { para(pending, ctx); pending = []; } };
    for (const n of node.childNodes) {
      const tag = n.nodeType === 1 ? n.tagName.toLowerCase() : null;
      if (tag && (DX_BLOCK.has(tag) || tag === "ul" || tag === "ol" || tag === "table")) { flush(); block(n, tag, ctx); }
      else if (tag === "br") pending.push({ br: true, f: {} });
      else if (n.nodeType === 3 || n.nodeType === 1) inlinePieces({ childNodes: [n] }, {}, null, pending);
    }
    flush();
  };
  const block = (n, tag, ctx) => {
    const h = /^h([1-6])$/.exec(tag);
    if (h) { para(inlinePieces(n, {}, null, []), ctx, { heading: D.HeadingLevel["HEADING_" + h[1]] }); return; }
    switch (tag) {
      case "p": case "caption": case "figcaption": case "summary": case "dt":
        para(inlinePieces(n, tag === "dt" ? { bold: true } : tag === "figcaption" || tag === "caption" ? { italics: true } : {}, null, []), ctx);
        // a <p> rarely holds blocks, but if it does (bad HTML) they are not lost
        n.querySelectorAll(":scope > ul, :scope > ol, :scope > table, :scope > pre").forEach((b) => block(b, b.tagName.toLowerCase(), ctx));
        return;
      case "pre": {   // one "Code" paragraph per line (how Word itself holds code); the same border on each joins them into one box
        const lines = n.textContent.replace(/\n$/, "").split("\n");
        const border = Object.fromEntries(["top", "bottom", "left", "right"].map((s) => [s, { style: D.BorderStyle.SINGLE, size: 4, color: "F1F3F9", space: 4 }]));
        if (ctx.first) { ctx.sink.push(new D.Paragraph({ children: [], numbering: ctx.first })); ctx.first = null; }
        lines.forEach((l, i) => ctx.sink.push(new D.Paragraph({ style: "Code", border, children: l ? [new D.TextRun({ text: l })] : [],
          ...(ctx.level >= 0 || ctx.quote ? { indent: { left: (ctx.level >= 0 ? 400 * (ctx.level + 1) + 160 : 0) + 360 * ctx.quote } } : {}),
          ...(i === lines.length - 1 ? { spacing: { after: 140 } } : {}) })));
        return;
      }
      case "hr": ctx.sink.push(new D.Paragraph({ children: [], border: { bottom: { style: D.BorderStyle.SINGLE, size: 6, color: "D5D9E6", space: 1 } } })); return;
      case "ul": case "ol": {
        if (ctx.first) { ctx.sink.push(new D.Paragraph({ children: [], numbering: ctx.first })); ctx.first = null; }   // "<li><ul>…" : the outer bullet first
        const level = Math.min(ctx.level + 1, 8);
        const start = tag === "ol" ? parseInt(n.getAttribute("start") || "1", 10) || 1 : 1;
        if (start !== 1) starts.add(start);
        const reference = tag === "ul" ? "ul" : start !== 1 ? "ol-" + start : "ol", instance = ++listInstance;   // every list counts from its own start
        for (const li of n.children) {
          if (li.tagName.toLowerCase() !== "li") continue;
          const c = { level, quote: ctx.quote, sink: ctx.sink, first: { reference, level, instance } };
          container(li, c);
          if (c.first) ctx.sink.push(new D.Paragraph({ children: [], numbering: c.first }));   // an empty item still shows its bullet
        }
        return;
      }
      case "blockquote": container(n, { ...ctx, quote: ctx.quote + 1, first: null }); return;
      case "dd": container(n, { ...ctx, level: ctx.level + 1, first: null }); return;
      case "table": table(n, ctx); return;
      default: container(n, ctx);   // div, section, article, li (stray), td outside a table…: their contents
    }
  };
  const table = (t, ctx) => {
    if (ctx.first) { ctx.sink.push(new D.Paragraph({ children: [], numbering: ctx.first })); ctx.first = null; }
    const trs = [...t.querySelectorAll(":scope > tr, :scope > thead > tr, :scope > tbody > tr, :scope > tfoot > tr")];
    if (!trs.length) return;
    const cap = t.querySelector(":scope > caption"); if (cap) block(cap, "caption", ctx);
    const cols = Math.max(...trs.map((tr) => [...tr.children].reduce((s, c) => s + (parseInt(c.getAttribute("colspan") || "1", 10) || 1), 0)), 1);
    const width = Math.max(textWidth - (ctx.level >= 0 ? 400 * (ctx.level + 1) + 160 : 0) - 360 * ctx.quote, 1440);
    // column widths follow the text in them (first 200 rows; 4–40 characters), so an "id" column is narrow and a "note" column wide
    const want = Array(cols).fill(4);
    trs.slice(0, 200).forEach((tr) => { let c = 0; for (const td of tr.children) { const span = parseInt(td.getAttribute("colspan") || "1", 10) || 1;
      if (span === 1 && c < cols) want[c] = Math.max(want[c], Math.min(40, td.textContent.trim().length + 2)); c += span; } });
    const total = want.reduce((a, b) => a + b, 0), colWs = want.map((w) => Math.floor(width * w / total));
    const spanW = (start, span) => colWs.slice(start, start + span).reduce((a, b) => a + b, 0);
    // tableHeader only when true: mammoth (and some readers) treat <w:tblHeader w:val="off"/> as a header row too
    const rows = trs.map((tr, ri) => { let at = 0; return new D.TableRow({ ...(ri === 0 && tr.parentElement.tagName.toLowerCase() === "thead" ? { tableHeader: true } : {}),
      children: [...tr.children].filter((c) => /^t[dh]$/i.test(c.tagName)).map((c) => {
        const kids = [], head = c.tagName.toLowerCase() === "th";
        const right = c.classList.contains("num") || /right/i.test(c.getAttribute("align") || c.style.textAlign || "");
        container(c, { level: -1, quote: 0, sink: kids, first: null, bold: head, right, cell: true });   // header cells: bold text on a grey fill
        const span = parseInt(c.getAttribute("colspan") || "1", 10) || 1, rspan = parseInt(c.getAttribute("rowspan") || "1", 10) || 1;
        return new D.TableCell({ children: kids.length ? kids : [new D.Paragraph({ spacing: { after: 40, line: 252, lineRule: "auto" } })], columnSpan: span > 1 ? span : undefined, rowSpan: rspan > 1 ? rspan : undefined,
          width: { size: spanW((at += span) - span, span) || colWs[0], type: D.WidthType.DXA }, margins: { top: 50, bottom: 30, left: 110, right: 110 },
          shading: head ? { type: D.ShadingType.CLEAR, fill: "F1F3F9", color: "auto" } : undefined });
      }) }); });
    ctx.sink.push(new D.Table({ rows, width: { size: width, type: D.WidthType.DXA }, columnWidths: colWs,
      borders: Object.fromEntries(["top", "bottom", "left", "right", "insideHorizontal", "insideVertical"].map((s) => [s, { style: D.BorderStyle.SINGLE, size: 4, color: "CFD4E2" }])) }));
    ctx.sink.push(new D.Paragraph({ children: [], spacing: { after: 60 } }));   // Word joins two tables that touch; a small gap keeps them apart
  };
  container(root, { level: -1, quote: 0, sink: children, first: null });
  return { children, starts: [...starts] };
}

// .docx file → HTML (mammoth: headings, lists, tables, bold / italic, links). Pictures are not kept (they would be
// megabytes of base64 text in the editor): each becomes "[image: alt text]". Returns { html, warnings }.
let MM = null;
// Word / LibreOffice style names that mean code, quotes or emphasis (mammoth knows only headings and lists by itself);
// An unknown style name only loses that name (the text and its bold / lists / tables stay), so it is not counted as a warning.
const DOCX_IN_STYLES = [
  "p[style-name='Code'] => pre:separator('\\n')", "p[style-name='Preformatted Text'] => pre:separator('\\n')",
  "p[style-name='HTML Preformatted'] => pre:separator('\\n')", "p[style-name='Source Code'] => pre:separator('\\n')",
  "p[style-name='Quote'] => blockquote > p:fresh", "p[style-name='Intense Quote'] => blockquote > p:fresh", "p[style-name='Quotations'] => blockquote > p:fresh",
  "r[style-name='Inline Code'] => code", "r[style-name='Source Text'] => code", "r[style-name='HTML Code'] => code", "r[style-name='Verbatim Char'] => code",
  "r[style-name='Strong'] => strong", "r[style-name='Strong Emphasis'] => strong", "r[style-name='Emphasis'] => em", "r[style-name='del'] => s",
];   // (no rules for plain paragraph styles such as "Body Text": a rule would win over mammoth's own list detection)
export async function docxToHtml(arrayBuffer) {
  const { mammoth } = MM || (MM = await import("./vendor/mammoth-bundle.js?v=1"));
  let r;
  try { r = await mammoth.convertToHtml({ arrayBuffer }, { styleMap: DOCX_IN_STYLES, ignoreEmptyParagraphs: false,   // (empty lines inside code blocks)
    convertImage: mammoth.images.imgElement(async () => ({ src: "" })) }); }
  catch (e) { throw new ConvertError("This is not a Word .docx file that can be read (" + (e.message || e) + "). Old .doc files are not supported."); }
  let html = r.value;
  if (typeof DOMParser !== "undefined") {
    const doc = new DOMParser().parseFromString(html, "text/html");
    doc.querySelectorAll("img").forEach((img) => { const alt = (img.getAttribute("alt") || "").trim(); img.replaceWith(doc.createTextNode(alt ? `[image: ${alt}]` : "[image]")); });
    html = doc.body.innerHTML;
  }
  return { html, warnings: r.messages.filter((m) => m.type === "warning" && !/^Unrecognised (paragraph|run|table) style/.test(m.message)).map((m) => m.message) };
}
export async function docxToMarkdown(arrayBuffer) {
  const { html, warnings } = await docxToHtml(arrayBuffer);
  return { text: htmlToMd(html, DEFAULTS), warnings };
}
