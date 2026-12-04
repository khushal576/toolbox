<!-- Split out of the root KNOWLEDGE_MAP.md by roadmap session O3 (2026-11-10), text unchanged. -->
<!-- Repo-wide map: ../KNOWLEDGE_MAP.md · Rules: ../CLAUDE.md · This tool's own notes: ./CLAUDE.md -->

## Tool: Text Editor — mounted at `/tools/text-editor/`

Notepad++-style editor for messy text, entirely in the browser (tier 1, runtime light): tabs, regex find/replace,
multi-cursor, validate + format JSON / JSON Lines / XML / HTML / CSV with line numbers, format Python (ruff wasm) and SQL
(sql-formatter, PostgreSQL style), line tools, regex line tools, split compare, Mask (sensitive data → editable
original→masked JSON → masked text), Visualize (live sandboxed HTML/CSS preview) and Convert
(CSV / TSV / JSON / JSON Lines / XML / YAML into each other; Markdown / HTML / text into each other and PDF; side by side, then download). Read `text-editor/CLAUDE.md` first.

| If you need to change... | Go to |
|---|---|
| Serving the page, the editor bundle and the ruff `.wasm` (cache headers, `?v=`) | `text-editor/server.py` |
| JSON / JSON Lines check (positions, messages) | `text-editor/ui/index.html` `jsonError`, `validateJson` |
| XML / CSV checks | `validateXml` (DOMParser), `validateCsv` (`splitCsv`) |
| Format / Minify (JSON never parsed — big numbers stay exact; XML indenter; HTML = js-beautify; SQL = sql-formatter; Python = ruff wasm) | `formatJson`, `minifyJson`, `formatXml`, `doFormat`, `pyWhere` |
| Mask: what counts as sensitive, the mapping JSON, applying / restoring | `DETECTORS`, `keyCategory`, `scanSensitive`, `openMask`, `maskReplace` (`#maskDlg`) |
| Mask → 🧠 Find names (AI): the browser-side name model, its files, the `/ner/…` route, chunking / grouping tokens into names | `aiNames`, `loadNer` (`#maskAI`); `text-editor/server.py` `serve_ner`; `scripts/get-ner-model.sh` (files in git-ignored `./models/ner`) |
| Visualize (live HTML preview, sandbox, page width) | `togglePreview`, `renderPreview` (`#preview`) |
| Convert window (two panes, From/To, options, download / copy / new tab, Ctrl+Shift+E) | `openConvert`, `convRun`, `CONV_FROM_OPTS` / `CONV_TO_OPTS` (`#convDlg`) in `ui/index.html` |
| Convert documents: Markdown ⇄ HTML ⇄ text, PDF page (`@page`, sheet look) | `text-editor/ui/convert.js` (`convertDoc`, `mdToHtml`, `htmlToMd`, `htmlToText`, `textToMd`, `pdfPage`, `DOC_CSS`); browser tests `tests/smoke/test_text_editor_convert_browser.py` |
| Convert data → a document = a table (Markdown / aligned text / HTML / PDF / Word), number columns right-aligned | `text-editor/ui/convert.js` (`dataToDoc`, uses `toTable`); options `CONV_TABLE_OPTS` in `ui/index.html` |
| Convert → Word (.docx): HTML walked into docx objects, named styles Code / Quote / Inline Code, page options | `text-editor/ui/convert.js` (`htmlToDocx`, `walkDocx`, `DOCX_STYLES`); library `ui/vendor/docx-bundle.js`; download in `convDown` handler (`ui/index.html`) |
| Opening a .docx file as a Markdown tab (mammoth, style map, images → alt text) | `openDocx` in `ui/index.html` (called from `openFiles`); `docxToHtml` / `docxToMarkdown` / `DOCX_IN_STYLES` in `ui/convert.js`; library `ui/vendor/mammoth-bundle.js` |
| Convert preview (rendered HTML / Source switch, print → Save as PDF, sheet zoom) | `convShowRight`, `#convFrame` (sandbox: never `allow-scripts`), `convDown` handler in `ui/index.html` |
| Convert logic: format guess, CSV/TSV/JSON/JSON Lines/XML/YAML readers + writers, exact numbers, flattening | `text-editor/ui/convert.js` (`detectFormat`, `readData`, `writeData`, `toRecords`, `toTable`); tests `tests/unit/text_editor_convert_cases.js` |
| Line tools (sort, dedupe, trim, case, SQL IN, join/split…) | `LINE_OPS`, `applyLines` |
| Regex keep/remove/extract/count | the `#regexBar` handler (`getRx`) |
| Split compare | `openCompare`, `buildMerge` (`MergeView`, `diffConfig.override`), `syncBack`, ignore switches `cmpOpts`, "As data" `#cmpData` handler |
| Compare's diff: lines first (patience / LCS / windows), characters inside changed lines, ignore spaces / case | `text-editor/ui/linediff.js` (`lineDiff`, `diffLineIds`); tests `tests/unit/text_editor_linediff_cases.js`, `tests/smoke/test_text_editor_compare_browser.py` |
| Compare "As data": any data → sorted-key JSON | `canonicalData` in `text-editor/ui/convert.js` |
| Convert download file name (box, extension, title) | `convFileName`, `convTyped`, `convShowExt`, `#convName` in `ui/index.html` |
| Keyboard shortcuts | `extraKeys` (+ CodeMirror defaults) |
| Tabs kept between visits (4 MB) | `persist`, `KEEP_LIMIT` |
| The bundle's contents / rebuild | `text-editor/ui/vendor/entry.js` + `text-editor/CLAUDE.md` |
