# Text Editor — tool-local notes

<!-- O3-pointer -->
> **Start here:** repo rules `../CLAUDE.md` (hard rules + task→file table) · where things live in this tool: `./KNOWLEDGE_MAP.md` · what was done last / what is left: `../docs/roadmap/ROADMAP.md` Handoff log. Do not change anything outside this tool's folder unless the task says so.


Part of the Toolbox monorepo — see `../CLAUDE.md` for repo-wide architecture and `../KNOWLEDGE_MAP.md` for the
symptom→file map.

## What this tool is

A Notepad++-style editor for messy text when Notepad++ isn't at hand (owner request, 2026-10-28): tabs, line
numbers, regex find/replace, multi-cursor editing, validate (JSON / JSON Lines / XML / CSV, every problem with its
line) and format/minify (JSON / XML / HTML), format Python and SQL, **Mask**, **Visualize** and **Convert** (below), line tools (sort, dedupe, trim, case, SQL IN quoting, join/split…),
regex line tools (keep/remove matching lines, extract matches → new tab, count) and a split **compare** view with
the differences highlighted. **Client-side only (tier 1):** the server serves the page and one JS bundle; no text is
ever sent to it.

## Where things live

| Concern | File |
|---|---|
| Serving the page + the bundle (`/vendor/editor-bundle.js`, cached immutable — the page asks for `?v=N`) | `server.py` |
| Everything else (tabs, validation, formatters, line/regex tools, compare, persistence) | `ui/index.html` |
| The bundle (CodeMirror 6 + lang-json/xml/html/python/sql + lint + merge + js-beautify + sql-formatter + ruff loader) and its entry file | `ui/vendor/editor-bundle.js`, `ui/vendor/entry.js` |
| Compare's diff (line diff first, characters only inside changed lines; ignore spaces / case) | `ui/linediff.js` (served no-cache; tested in node by `../tests/unit/text_editor_linediff_cases.js`) |
| The Python formatter engine (ruff compiled to WebAssembly, fetched only on first Format of Python) | `ui/vendor/ruff_fmt_bg.wasm` |
| **Convert** logic (pure functions: detect, read every data format into one shared shape, write it out) | `ui/convert.js` (loaded on first Convert click; tested in node by `../tests/unit/text_editor_convert_cases.js`) |
| The Convert libraries (papaparse, lossless-json, fast-xml-parser, yaml, marked, turndown + GFM plugin) and their entry file | `ui/vendor/convert-bundle.js`, `ui/vendor/convert-entry.js` |
| Word: the docx library (making .docx, fetched only on a DOCX download) and mammoth (opening .docx, fetched only then) | `ui/vendor/docx-bundle.js` + `docx-entry.js`, `ui/vendor/mammoth-bundle.js` + `mammoth-entry.js` |
| The optional AI name model + transformers.js (served from `/models/ner`, installed by `scripts/get-ner-model.sh`) | `server.py` `/ner/…`, `../scripts/get-ner-model.sh` |

## Things that will bite you

- **Big texts:** CodeMirror only draws the visible lines, so 50k+ lines (tested with 200k) edit smoothly; nothing
  needs batching on a server. Live validation stops above 8 MB (`LIVE_LIMIT`; the button still works). Tabs are kept
  in localStorage up to 4 MB in total (`KEEP_LIMIT`); a bigger tab comes back empty, marked "(too big to keep)".
- **JSON is checked by our own scanner (`jsonError`), not JSON.parse** — exact line/column and a plain message on
  every browser (V8's wording/positions differ by version), and JSON Lines is recognised (each line checked on its
  own, every bad line listed). **Format/Minify never parse values** (`formatJson`/`minifyJson` walk the characters),
  so 20-digit ids and `1.10` stay exactly as written — JSON.stringify(JSON.parse()) would round them.
- **XML** is checked with the browser's DOMParser (line/column taken from Chromium's or Firefox's error text);
  `formatXml` is a token-based indenter (keeps CDATA/comments; `<a>text</a>` stays on one line). HTML has no strict
  check; Format uses js-beautify.
- **SQL Format** = `sql-formatter` 15.9.0, the same library and options as SQL Studio (`postgresql`, upper-case keywords,
  2 blank lines between statements) — SQL Studio's extra `$$ … $$` body re-formatting is NOT copied. **Python Format** =
  `@wasm-fmt/ruff_fmt` (Black-compatible, 4 spaces — or tabs when the indent box says tabs; the 2-space default is
  ignored for Python because PEP 8 says 4). The `.wasm` is loaded lazily from `./vendor/ruff_fmt_bg.wasm`; a syntax
  error is reported as line/col (ruff gives UTF-8 byte offsets, `pyWhere` converts) and the cursor jumps there.
  Everything stays in the browser. Auto-detect guesses SQL/Python from the first statement/`def`/`import` line.
- **Mask** (`🛡`, Ctrl+Shift+M): `scanSensitive` runs `DETECTORS` (most specific first, a character is claimed once) plus
  a key=value pass (`"password": "x"`, `PASSWORD=x`, `name: Jane` — `keyCategory` decides from the key) and a
  "long key-looking token" pass. The result is a JSON `{ "original": "[EMAIL_1]" }` in a second CodeMirror: the user edits,
  adds or deletes rows. **Mask text** replaces by exact text, longest key first, in one pass (a mask is never masked
  again; substring match, no word boundaries — "John" also hits "Johnson"), on the selection if there is one, else
  everything, one undo step. **Restore text** applies the JSON backwards (refused when two originals share a mask).
  Download / Load JSON move the mapping in and out; it is also remembered per tab for the session (`t.maskMap`), and
  **Scan** only ADDS entries (counters continue from the existing `[CAT_n]`). Heuristics are deliberately loose — cards
  need Luhn, IBANs mod 97, bare 10-digit phones only as Indian mobiles. **Aadhaar:** 4-4-4 groups with space or hyphen, any
  spacing right after the word aadhaar/aadhar/uid, or 12 bare digits only when the Verhoeff checksum holds (an order id
  of 12 digits is left alone — add it by hand if it is real). **Names/addresses/dates of birth** are found through their
  field: the key may be several words ("Customer Name:", "Date of Birth:") and `keyCategory` knows longer names
  (`applicant_name`, `aadhaar_number`, `mobile_no` … ; "…name" counts as a person unless the word before it is a thing —
  `NOT_PERSON`: hostname, filename …), through the HEADER of a CSV / TSV / `|` / `;` table (`scanTable`: every cell under a
  Name/Phone/Aadhaar … column), after "Mr./Dr./Shri …", "Dear/Hi/Hello …" or "by / Cc:" ("reviewed by Priya Sharma"), and under
  person fields such as Created By / Submitted By / Assigned To / Approver. A name found once is also masked in its other
  letter cases (`asha verma`, `ASHA VERMA`) with the SAME mask (`maskScan`, `nameMask`). A name that appears only inside
  running text and never after a label is not found by the rules — use **🧠 Find names (AI)** in the Mask dialog.
  **Find names (AI)** (`aiNames`/`loadNer`): `bert-base-NER` (quantised, 105 MB) run by transformers.js 3.5.2 (onnxruntime-web,
  WebAssembly, 1 thread) IN THE BROWSER, lazily on first click; the text is cut into ≤1000-char pieces, the model's person
  tokens are grouped into names (a run counts when its average score ≥ 0.6 — the tail of a long name is often 0.4), and each
  name's real spelling is looked up in the text (`\p{L}*` after it, because the model may stop a few letters short). Names it
  finds are fed to `maskScan` like any detector hit (same case-variant / one-mask-per-person logic). It misses lowercase / ALL-CAPS
  names on its own (those come from the case-variant pass once the proper spelling is found). **Files are NOT in git or the
  image:** `scripts/get-ner-model.sh` downloads them into `./models/ner` (127 MB, git-ignored), compose mounts `./models` at
  `/models` in `rt-light`, and `server.py` serves `/ner/<path>` from there (path-checked, 404 with the install hint when
  missing). Re-run the script after a fresh clone, then `docker-compose up -d --force-recreate rt-light`. Speed ≈ 0.1–0.3 s
  per 1000 characters after the model has loaded (~1–3 s).
- **Visualize** (`👁`, Ctrl+Shift+P, HTML or Markdown tabs): Markdown = a tab named `.md`/`.markdown`, or an Auto tab detected as plain text that looks like Markdown (`MD_HINT`); it is rendered through convert.js (`md → html`, `htmlFull`), loaded on first use. A live (300 ms debounce) `srcdoc` iframe beside the editor. The
  sandbox is EMPTY by default; "run scripts" adds `allow-scripts` only — never `allow-same-origin` (with scripts it would
  let a pasted page reach the Toolbox origin), and there is deliberately no "open in new tab" (a blob URL would be
  same-origin). It follows the active tab; closing/opening Compare switches it off.
- **Convert** (`🔄`, Ctrl+Shift+E — NOT Ctrl+Shift+K, that is CodeMirror's delete-line): a two-pane window (`#convDlg`).
  Left = the tab's text (or the selection), read-only, with **From** (guessed by `detectFormat`, changeable); right = the result
  in an editable CodeMirror with **To** + options; Download (tab name + new extension), Copy, Open in new tab. Data (CSV, TSV,
  JSON, JSON Lines, XML, YAML) convert any → any; documents (Markdown, HTML, plain text → those + PDF + Word) any → any; data → a
  document = a TABLE (below); the To list greys out only document → data (never possible). The page
  only draws; `ui/convert.js` does the work and loads with its bundle on the first click (`?v=` on both imports — bump on change).
  **Numbers are never JS floats:** every reader produces `LosslessNumber` (digits as written), so 20-digit ids and `1.10`
  survive any route; CSV/XML "numbers as values" only types text that matches JSON's number grammar (`007`, `+1` stay text).
  **CSV out:** `toRecords` finds the list inside wrappers (`{root:{row:[…]}}`), columns are the union of all keys in first-seen
  order, nested objects flatten to `a.b`, lists as JSON / joined / `tags.0` columns; "a.b headers → nested" reverses it.
  **XML:** attributes are `@name` keys (put first), text beside children is `#text`; output wraps lists in root/row elements and
  makes invalid names valid (`first name` → `first_name`, `2nd` → `_2nd`). **YAML:** read as 1.2 (`yes` is text), written as 1.1
  so `yes/no/on/off/y/n` are quoted and old readers (PyYAML) agree; several `---` documents become a list; duplicate keys refused.
  Errors show line/column; clicking the red bar selects that line on the left. Above 2 MB (`CONV_LIVE`) the result is made only
  on ▶ Convert. Options + last "To" are kept in localStorage `te_conv_v1`.
  **Documents** (`convertDoc`): Markdown → HTML = marked (GFM, tables); HTML → Markdown = turndown + `@joplin/turndown-plugin-gfm`
  with two own rules (`listItem`: "- item" with one space, nested lists indented to the text; `barePre`: `<pre>` without `<code>`
  is still fenced); HTML → text = own walker (`htmlToText`: lists "- " / "1. ", table cells tab-separated, links "text (url)",
  `<pre>` kept exactly); text → Markdown escapes Markdown characters and keeps line breaks as `\` hard breaks (option).
  Reading HTML needs the browser's DOMParser, so those routes are tested in `../tests/smoke/test_text_editor_convert_browser.py`,
  not in node. `<script>/<style>/<head>` are dropped when reading HTML. HTML output is a full page with `DOC_CSS` (option: body only).
  **Preview** (`convShowRight`, `#convFrame`): HTML and PDF results show rendered, with a "</> Source" switch for HTML (the
  source is editable; switching back re-renders it). The frame's sandbox is `allow-same-origin allow-modals` and **must never get
  `allow-scripts`**: without scripts nothing in the converted page can run, and same-origin lets this page call `print()` on it.
  **PDF** = `pdfPage`: the HTML plus `@page { size; margin }` (A4/Letter/Legal/A5, portrait/landscape, margin) and a paper-sheet
  look on screen only; "🖨 Save as PDF…" opens the browser's print window (choose "Save as PDF"): real selectable text, no PDF
  library, nothing leaves the computer. A full HTML page keeps its own styles (only `@page` + the sheet class are added). The
  preview sheet is zoomed down to fit the pane by a `media="screen"` style (`convFrame.onload`), so the printed size stays exact. fast-xml-parser must stay ≥ 5.12.1 (older versions
  have two slow-input advisories).
  **Data as a table** (`dataToDoc`): the same rows/columns CSV gets (`toTable`: nested keys `a.b`, the "lists" option, columns =
  union of all keys), as a GFM Markdown table (`|` escaped, line breaks → `<br>`), an aligned plain-text table, or `<table class="data">`
  → HTML page / PDF / Word. A column whose every filled cell is a number is right-aligned (`---:` in Markdown, class `num` in HTML,
  right-aligned paragraphs in Word). No header row (CSV without header) → "Column 1, 2 …". For data → document the To options are
  `CONV_TABLE_OPTS` (lists + the target's own, no Markdown heading/bullet choices). 50k rows: every table ≈0.15 s; the Word file ≈6 s.
  Word tables: header row repeats on every page, column widths follow the text (first 200 rows, 4–40 chars), compact rows.
  **Word out** (`htmlToDocx`, `walkDocx`): the same HTML as PDF, walked element by element into docx-library objects — headings
  (Heading1–6), bold/italic/underline/strike/sub/sup/mark, links (`ExternalHyperlink`, only http/mailto), nested lists (own "ul"/"ol"
  numbering; every list gets its own `instance` so it counts from 1, `<ol start>` gets an "ol-N" config), tables (colspan/rowspan,
  grey bold header row, widths in twips across the text width), code blocks (one "Code" paragraph per line), quotes ("Quote" style +
  left border), `<hr>` (bottom border). Images become "[image: alt]". Page size/orientation/margin reuse the PDF options. The preview
  is the PDF paper sheet (`preview: "docx"`); the `.docx` is made only when "⬇ Download .docx" is pressed (`convLast.html`).
  **Named styles on purpose** (`DOCX_STYLES`: "Code", "Quote", "Inline Code"): Word users get real styles, and mammoth maps them back.
  **Never write `tableHeader: false`** — the docx library then writes `<w:tblHeader w:val="off"/>`, which mammoth reads as a header
  row (every row became `<th>`); pass `tableHeader` only when true.
  **Opening a .docx** (`openDocx` in the page → `docxToMarkdown`): opening or dropping a `.docx` reads it with mammoth into HTML, then
  `htmlToMd`, into a new `<name>.md` tab. `DOCX_IN_STYLES` maps Word/LibreOffice style names for code, quotes and emphasis (mammoth
  knows only headings/lists/bold/italic by itself). **Do not map plain paragraph styles** ("Body Text" …): a style rule wins over
  mammoth's own list detection and LibreOffice files lost all their lists. "Unrecognised style" warnings are not counted (only a
  style name is lost). Pictures become "[image: alt]" (base64 images would be megabytes of text). `ignoreEmptyParagraphs: false`
  keeps blank lines inside code. turndown's `barePre` rule takes the whole `<pre>` text (a Word code paragraph arrives as several
  `<code>` pieces; turndown's own rule keeps only the first). Old binary `.doc` files are not supported (clear message).
- **Multi-cursor:** Ctrl+Alt+↑/↓ is CodeMirror's default; Shift+Alt+↑/↓ is bound too because some Linux desktops take
  Ctrl+Alt+arrows for switching workspaces. Alt+drag = box selection, Ctrl+D = next occurrence, Ctrl+click = cursor.
- **Line tools act on the selected lines, else on everything**, as one undo step; a final newline is kept at the end.
- **Compare** builds a `MergeView` from the current tab (left) and another tab (right; an empty tab is made if there
  is only one); edits made there are written back to both tabs when it closes. **The diff is ours** (`ui/linediff.js`,
  passed as `diffConfig.override`, needs @codemirror/merge ≥ 6.13): lines first (patience anchors on lines unique to both
  sides, exact LCS on gaps ≤ 2M cells, rare-line anchors / 1000-line windows on bigger ones — every step bounded), then
  `presentableDiff` with scanLimit 500 only inside changed blocks for the character highlights. **Why:** MergeView's own
  character diff with the old `scanLimit: 20000` turned 4 edits in a 50k-line file into ONE whole-file change, and without
  a scanLimit a file with every 3rd line edited ran for minutes (its timeout is not checked everywhere). Now 50k lines take
  ≈0.1–0.5 s in every case tested (scattered edits, every 3rd line, shuffled, random, few repeated values, 1.3 MB single
  line). The override must return merge's own `Change` objects (plain objects crash with "offset is not a function").
  **Ignore spaces / ignore case** change only how lines are MATCHED (key = line without spaces/tabs, lower-cased); a line
  that still differs is highlighted with its real characters. CRLF vs LF never shows (CodeMirror turns CRLF into LF on
  open). **🔣 As data** (`canonicalData` in convert.js): both sides read with any data reader (JSON / JSON Lines / YAML /
  XML / CSV), object keys sorted, as formatted JSON in two NEW tabs that are then compared — key order, minified vs pretty,
  YAML vs JSON stop mattering; numbers stay exact. Lines moved around still show as removed + added (no "moved" detection).
- **Convert download name:** the `#convName` box starts as the tab's name; the To format's extension is added unless it
  was typed (`convFileName`); characters no file system accepts become `_`; Enter downloads. The same name is the HTML
  `<title>`, the Word title and what the PDF print window suggests as the file name.

## Rebuilding the convert bundle

In an empty temp dir: `npm i papaparse@5.7.1 lossless-json@4.3.4 fast-xml-parser@5.12.1 yaml@2.9.1 marked@18.4.0 turndown@7.2.5
@joplin/turndown-plugin-gfm@1.0.71 esbuild@0.25.0`, copy
`ui/vendor/convert-entry.js` there, run `npx esbuild convert-entry.js --bundle --format=esm --minify --target=es2022
--outfile=convert-bundle.js` (≈270 KB), copy it to `ui/vendor/`, **bump `?v=` in `ui/convert.js`'s import**, and run
`node tests/unit/text_editor_convert_cases.js`.
The Word bundles are built the same way, each alone so they load only when needed: `npm i docx@9.16.2 mammoth@1.13.0`, copy
`ui/vendor/docx-entry.js` and `mammoth-entry.js`, run the same esbuild line with `--outfile=docx-bundle.js` (≈230 KB) /
`--outfile=mammoth-bundle.js` (≈300 KB), copy them to `ui/vendor/`, and bump `?v=` in `ui/convert.js`'s `import("./vendor/docx-bundle.js?v=…")`
/ `mammoth-bundle.js?v=…`. Check Word output with LibreOffice (`soffice --headless --convert-to pdf x.docx`).

## Rebuilding the bundle

In an empty temp dir: `npm i codemirror@6.0.2 @codemirror/state@6 @codemirror/view@6 @codemirror/commands@6
@codemirror/search@6 @codemirror/language@6 @codemirror/lang-json@6 @codemirror/lang-xml@6 @codemirror/lang-html@6
@codemirror/lint@6 @codemirror/merge@6.13.0 js-beautify@1.15.4 esbuild@0.25.0`, copy `ui/vendor/entry.js` there, run
`npx esbuild entry.js --bundle --format=esm --minify --target=es2022 --outfile=editor-bundle.js`, copy it to
`ui/vendor/` and **bump `?v=` in the page's import**. Built with state 6.7.6, view 6.43.15, commands 6.11.1, search
6.7.2, **merge 6.13.0** (2026-12-04, for `diffConfig.override`; entry.js also exports `presentableDiff` and `Change`), lint 6.9.7, lang-python 6.2.1, lang-sql 6.10.0, sql-formatter 15.9.0, @wasm-fmt/ruff_fmt 0.15.20
(1.09 MB bundle + 1.2 MB wasm). The install line above also needs `@codemirror/lang-python@6 @codemirror/lang-sql@6.10.0
sql-formatter@15.9.0 @wasm-fmt/ruff_fmt@0.15.20`; copy `node_modules/@wasm-fmt/ruff_fmt/ruff_fmt_bg.wasm` to `ui/vendor/`
too (and bump the `?v=` on its URL in `doFormat`).
- **DOCX line spacing:** every `spacing.line` must carry `lineRule: "auto"` — without it LibreOffice / some viewers read 276 as an EXACT 13.8pt line and wrapped headings overlap (fixed 2026-12-23).
