// Text Editor → Convert (data formats, documents, Word): runs text-editor/ui/convert.js (the same file the page loads) in node.
// tests/unit/test_text_editor_convert.py runs this; prints "OK <n>" or the first failure.
const path = require("path");
const { pathToFileURL } = require("url");

let n = 0;
const check = (c, m, extra) => { n++; if (!c) { console.error("FAIL: " + m + (extra !== undefined ? "\n--- got:\n" + extra : "")); process.exit(1); } };
const throwsAt = (fn, line, re, m) => {
  try { fn(); } catch (e) { check(e.line === line && re.test(e.message), m, `line ${e.line}: ${e.message}`); return; }
  check(false, m + " (did not throw)");
};

(async () => {
  const C = await import(pathToFileURL(path.join(__dirname, "..", "..", "text-editor", "ui", "convert.js")).href);
  const cv = (text, from, to, o) => C.convert(text, from, to, o || {}).text;

  // ---- detection
  const D = C.detectFormat;
  check(D('{"a":1}') === "json" && D('[1,2]') === "json", "json detected");
  check(D('{"a":1}\n{"a":2}\n') === "jsonl", "json lines detected");
  check(D('{\n  "a": 1\n}') === "json", "pretty JSON is not JSON Lines");
  check(D('<?xml version="1.0"?><a/>') === "xml" && D("<root><x>1</x></root>") === "xml", "xml detected");
  check(D("<!DOCTYPE html><p>x</p>") === "html" && D("<div>hi</div>") === "html", "html detected");
  check(D("a,b,c\n1,2,3\n4,5,6") === "csv" && D("a;b\n1;2") === "csv", "csv detected");
  check(D("a\tb\n1\t2") === "tsv", "tsv detected");
  check(D('name,note\nx,"has, comma"\ny,plain') === "csv", "quoted comma does not break csv detection");
  check(D("name: x\nitems:\n  - a\n  - b\n") === "yaml" && D("---\na: 1\n") === "yaml", "yaml detected");
  check(D("# Title\n\nSome **bold** text\n- item") === "md", "markdown detected");
  check(D("just some words\non two lines") === "text" && D("") === "text", "plain text detected");

  // ---- exact numbers through every format
  const big = '{"id": 12345678901234567890, "price": 1.10, "zip": "007", "ok": true, "none": null}';
  check(cv(big, "json", "json") === '{\n  "id": 12345678901234567890,\n  "price": 1.10,\n  "zip": "007",\n  "ok": true,\n  "none": null\n}\n', "json → json keeps digits", cv(big, "json", "json"));
  const y = cv(big, "json", "yaml");
  check(y.includes("id: 12345678901234567890") && y.includes("price: 1.10") && y.includes('zip: "007"'), "json → yaml keeps digits and quotes 007", y);
  check(cv(y, "yaml", "json") === cv(big, "json", "json"), "yaml → json round-trips exactly", cv(y, "yaml", "json"));
  const c = cv(big, "json", "csv");
  check(c === "id,price,zip,ok,none\n12345678901234567890,1.10,007,true,\n", "json → csv", c);
  check(cv(c, "csv", "json", { typed: true }).includes('"id": 12345678901234567890') && cv(c, "csv", "json").includes('"zip": "007"'),
    "csv → json: numbers exact, 007 stays text", cv(c, "csv", "json"));
  check(cv(c, "csv", "json", { typed: false }).includes('"id": "12345678901234567890"'), "csv → json untyped keeps everything as text");
  const x = cv(big, "json", "xml");
  check(x.startsWith('<?xml version="1.0" encoding="UTF-8"?>\n<root>') && x.includes("<id>12345678901234567890</id>") && x.includes("<price>1.10</price>"), "json → xml", x);
  check(cv(x, "xml", "json").includes('"price": 1.10'), "xml → json typed", cv(x, "xml", "json"));

  // ---- CSV in
  const csv = 'name,city,note\nAsha,Pune,"likes ""tea"", and coffee"\nRavi,"New\nDelhi",\n';
  const j = JSON.parse(cv(csv, "csv", "json"));
  check(j.length === 2 && j[0].note === 'likes "tea", and coffee' && j[1].city === "New\nDelhi" && j[1].note === "", "quotes, commas and newlines in cells", JSON.stringify(j));
  check(cv(csv, "csv", "csv") === 'name,city,note\nAsha,Pune,"likes ""tea"", and coffee"\nRavi,"New\nDelhi",\n', "csv → csv round trip", cv(csv, "csv", "csv"));
  check(JSON.parse(cv("a;b\n1;2", "csv", "json"))[0].b === 2, "auto delimiter ;");
  check(JSON.parse(cv("a|b\n1|2", "csv", "json", { csvDelim: "|" }))[0].b === 2, "chosen delimiter |");
  check(cv("a,b\n1,2", "csv", "json", { csvHeader: false }) === '[\n  [\n    "a",\n    "b"\n  ],\n  [\n    1,\n    2\n  ]\n]\n', "no header → arrays");
  check(cv(cv("a,b\n1,2", "csv", "json", { csvHeader: false }), "json", "csv") === "a,b\n1,2\n", "arrays of rows → csv without an invented header");
  const dup = JSON.parse(cv("a,a,\n1,2,3", "csv", "json"));
  check(dup[0].a === 1 && dup[0].a_2 === 2 && dup[0].column3 === 3, "duplicate / empty headers get names", JSON.stringify(dup));
  check(JSON.parse(cv("a,b\n1,2,3", "csv", "json"))[0]._extra[0] === 3, "extra cells are kept, not lost");
  const un = JSON.parse(cv("id,address.city,tags.0,tags.1\n1,Pune,x,y", "csv", "json", { unflatten: true }));
  check(un[0].address.city === "Pune" && Array.isArray(un[0].tags) && un[0].tags[1] === "y", "dotted headers rebuild nesting", JSON.stringify(un));
  check(cv("a\tb\n1\t2", "tsv", "csv") === "a,b\n1,2\n" && cv("a,b\n1,2", "csv", "tsv") === "a\tb\n1\t2\n", "tsv ⇄ csv");

  // ---- nested JSON → CSV (flatten)
  const nested = '[{"id":1,"address":{"city":"Pune","pin":"411001"},"tags":["a","b"]},{"id":2,"extra":"only here"}]';
  check(cv(nested, "json", "csv") === 'id,address.city,address.pin,tags,extra\n1,Pune,411001,"[""a"",""b""]",\n2,,,,only here\n', "flatten, arrays as JSON, late column kept", cv(nested, "json", "csv"));
  check(cv(nested, "json", "csv", { arrays: "join" }).split("\n")[1] === "1,Pune,411001,a; b,", "arrays joined", cv(nested, "json", "csv", { arrays: "join" }));
  check(cv(nested, "json", "csv", { arrays: "index" }).split("\n")[0] === "id,address.city,address.pin,tags.0,tags.1,extra", "arrays as columns");
  check(cv(cv(nested, "json", "csv", { arrays: "index" }), "csv", "json", { unflatten: true }).includes('"tags": [\n      "a",'), "index columns round-trip to arrays");
  check(cv('{"data":{"items":[{"a":1},{"a":2}]}}', "json", "csv") === "a\n1\n2\n", "the record list is found inside wrappers");
  check(cv('["x","y"]', "json", "csv") === "value\nx\ny\n", "list of plain values → value column");
  check(cv("a,b\n1,2", "csv", "csv", { outDelim: ";", outHeader: false }) === "1;2\n", "output delimiter and no header");
  check(cv('[{"f":"=1+1"}]', "json", "csv") === "f\n=1+1\n", "cell text is not altered");

  // ---- JSON Lines
  check(cv('[{"a":1},{"a":12345678901234567890}]', "json", "jsonl") === '{"a":1}\n{"a":12345678901234567890}\n', "json → jsonl");
  check(JSON.parse(cv('{"a":1}\n\n{"a":2}\n', "jsonl", "json")).length === 2, "jsonl → json skips blank lines");
  throwsAt(() => cv('{"a":1}\n{"a":}\n', "jsonl", "json"), 2, /JSON Lines/, "bad jsonl line reported with its line");

  // ---- XML
  const xml = '<?xml version="1.0"?>\n<!-- c -->\n<orders><order id="7"><item>Tea &amp; cake</item><qty>2</qty></order><order id="8"><item>Coffee</item><qty>1</qty></order></orders>';
  const xj = JSON.parse(cv(xml, "xml", "json"));
  check(xj.orders.order.length === 2 && xj.orders.order[0]["@id"] === 7 && xj.orders.order[0].item === "Tea & cake", "xml → json (attributes, entities)", JSON.stringify(xj));
  check(Object.keys(xj.orders.order[0])[0] === "@id", "attributes come first");
  check(cv(xml, "xml", "csv") === "@id,item,qty\n7,Tea & cake,2\n8,Coffee,1\n", "xml → csv", cv(xml, "xml", "csv"));
  const back = cv(cv(xml, "xml", "json"), "json", "xml");
  check(back.includes('<order id="7">') && back.includes("<item>Tea &amp; cake</item>") && back.includes("<orders>"), "xml → json → xml keeps root, attributes, escaping", back);
  const rowsXml = cv('[{"first name":"A","2nd":"<b>"}]', "json", "xml", { xmlRoot: "people", xmlRow: "person" });
  check(rowsXml.includes("<people>\n  <person>\n    <first_name>A</first_name>\n    <_2nd>&lt;b&gt;</_2nd>"), "array → root/row, names made valid, text escaped", rowsXml);
  check(cv('{"a":1}', "json", "xml", { xmlIndent: "4" }).includes("<root>\n    <a>1</a>"), "xml indent");
  throwsAt(() => cv("<a>\n<b></a>", "xml", "json"), 2, /XML: Expected closing tag/, "bad xml reported with its line");

  // ---- YAML
  const yaml = "# config\nname: shop\nyes_word: yes\nport: 8080\nlist:\n  - a\n  - b\nwhen: 2024-01-02\nhex: 0x1F\n";
  const yj = JSON.parse(cv(yaml, "yaml", "json"));
  check(yj.yes_word === "yes" && yj.port === 8080 && yj.list.length === 2 && yj.when === "2024-01-02" && yj.hex === 31, "yaml 1.2 values", JSON.stringify(yj));
  check(JSON.parse(cv("a: 1\n---\na: 2\n", "yaml", "json")).length === 2, "several yaml documents → a list");
  check(cv('{"s":"yes","t":"on","n":"1.0","m":"two\\nlines"}', "json", "yaml", { yamlIndent: "2" }) === 's: "yes"\nt: "on"\n"n": "1.0"\nm: |-\n  two\n  lines\n', "yaml output quotes ambiguous text", cv('{"s":"yes","t":"on","n":"1.0","m":"two\\nlines"}', "json", "yaml"));
  check(cv('{"a":{"b":1}}', "json", "yaml", { yamlIndent: "4" }) === "a:\n    b: 1\n", "yaml indent");
  throwsAt(() => cv("a: 1\nb: c: d\n", "yaml", "json"), 2, /YAML/, "bad yaml reported with its line");
  throwsAt(() => cv("a: 1\na: 2\n", "yaml", "json"), 2, /YAML/, "duplicate yaml key refused");

  // ---- JSON errors and options
  throwsAt(() => cv('{\n  "a": 1,\n  "b": x\n}', "json", "csv"), 3, /JSON:/, "bad json reported with its line");
  throwsAt(() => cv('{"a":1,"a":2}', "json", "csv"), 1, /Duplicate key/, "duplicate json key refused");
  check(cv('{"a":[1,2]}', "json", "json", { jsonIndent: "min" }) === '{"a":[1,2]}\n' && cv('{"a":1}', "json", "json", { jsonIndent: "tab" }) === '{\n\t"a": 1\n}\n', "json indent / minified");

  // ---- routes that are refused
  throwsAt(() => cv("# hi", "md", "json"), 0, /cannot be turned into data/, "document → data refused");
  throwsAt(() => cv("x", "pdf", "md"), 0, /not supported/, "PDF is output only");

  // ---- documents (Phase 2) — the parts that need no browser; HTML reading is checked in tests/smoke/test_text_editor_convert_browser.py
  const md = "# Title\n\nSome **bold** and *italic* with `code` and a [link](https://example.com).\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n```js\nlet x = 1 < 2;\n```\n";
  const frag = C.convert(md, "md", "html", { htmlFull: false });
  check(frag.preview === "html" && frag.text.includes("<h1>Title</h1>") && frag.text.includes("<strong>bold</strong>") && frag.text.includes("<em>italic</em>")
    && frag.text.includes('<a href="https://example.com">link</a>') && frag.text.includes("<li>one</li>") && frag.text.includes("<table>")
    && frag.text.includes("let x = 1 &lt; 2;") && !frag.text.includes("<!DOCTYPE"), "markdown → html fragment (GFM table, code escaped)", frag.text);
  const full = C.convert(md, "md", "html", { title: "My <notes>" }).text;
  check(full.startsWith("<!DOCTYPE html>") && full.includes("<title>My &lt;notes&gt;</title>") && full.includes("<style>") && full.includes("<h1>Title</h1>"), "markdown → full html page", full.slice(0, 300));
  check(!cv("a\nb", "md", "html", { htmlFull: false }).includes("<br>") && cv("a\nb", "md", "html", { htmlFull: false, mdBreaks: true }).includes("<br>"), "markdown line-break option");
  check(cv("Hello <world> & co\nline two\n\n\nNext para", "text", "html", { htmlFull: false }) === "<p>Hello &lt;world&gt; &amp; co<br>\nline two</p>\n<p>Next para</p>\n", "text → html paragraphs, escaped",
    cv("Hello <world> & co\nline two\n\n\nNext para", "text", "html", { htmlFull: false }));
  const tmd = cv("# not a heading\n1. not a list\n- not a bullet\nuse *stars* and_under [x]\n\nsecond", "text", "md");
  check(tmd === "\\# not a heading\\\n1\\. not a list\\\n\\- not a bullet\\\nuse \\*stars\\* and\\_under \\[x\\]\n\nsecond\n", "text → markdown escapes markdown characters", tmd);
  const tback = cv(tmd, "md", "html", { htmlFull: false });
  check(tback.includes("# not a heading<br>") && tback.includes("1. not a list") && tback.includes("use *stars* and_under [x]") && !tback.includes("<h1>") && !tback.includes("<li>"),
    "escaped text renders back as the same words", tback);
  check(cv("same", "md", "md") === "same" && C.convert("x", "text", "text").info.includes("same format"), "same format is left alone");
  check(cv("<p>x</p>", "html", "html") .startsWith("<!DOCTYPE html>") && cv("<p>x</p>", "html", "html", { htmlFull: false }) === "<p>x</p>", "html → html: fragment becomes a page only when asked");

  // ---- PDF page (the print-ready HTML the browser saves as PDF)
  const pdf = C.convert(md, "md", "pdf", { title: "Report" });
  check(pdf.preview === "pdf" && pdf.text.includes("@page { size: 210mm 297mm; margin: 18mm; }") && pdf.text.includes('<body class="sheet">') && pdf.text.includes("<title>Report</title>")
    && pdf.text.includes("<h1>Title</h1>") && pdf.info.includes("A4 portrait"), "markdown → pdf page (A4)", pdf.text.slice(0, 400));
  check(cv("x", "text", "pdf", { pdfSize: "Letter", pdfOrient: "landscape", pdfMargin: "10" }).includes("@page { size: 279.4mm 215.9mm; margin: 10mm; }"), "letter landscape, own margin");
  const own = cv('<!DOCTYPE html><html><head><style>p{color:red}</style></head><body class="x"><p>hi</p></body></html>', "html", "pdf");
  check(own.includes("p{color:red}") && own.includes("@page") && own.includes('class="sheet x"') && own.indexOf("@page") < own.indexOf("</head>"), "a full html page keeps its own styles", own);

  // ---- Word (Phase 3) — making a .docx reads HTML (browser, see the smoke test); here: the routing, and reading a .docx
  const wd = C.convert(md, "md", "docx", { pdfOrient: "landscape" });
  check(wd.preview === "docx" && wd.html.includes("<h1>Title</h1>") && wd.text.includes("size: 297mm 210mm") && wd.info.includes("A4 landscape"), "markdown → docx: paper preview + html kept", JSON.stringify(wd).slice(0, 300));
  check(C.FORMATS.docx.outputOnly && C.FORMATS.docx.ext === "docx", "docx is output only");
  throwsAt(() => cv("x", "docx", "md"), 0, /not supported/, "docx is not a text input");
  const wt = C.convert("a,b\n1,2", "csv", "docx", {});
  check(wt.preview === "docx" && wt.html.includes('<table class="data">'), "data → docx is a table", wt.html);
  // a .docx made with the same styles the writer uses (Code / Quote / Inline Code, lists) reads back as code / quotes / lists
  const W = await import(pathToFileURL(path.join(__dirname, "..", "..", "text-editor", "ui", "vendor", "docx-bundle.js")).href);
  const P = (o) => new W.Paragraph(o), R = (o) => new W.TextRun(o);
  const wdoc = new W.Document({ styles: C.DOCX_STYLES,
    numbering: { config: [{ reference: "ul", levels: [{ level: 0, format: W.LevelFormat.BULLET, text: "•" }] }] },
    sections: [{ children: [
      P({ heading: W.HeadingLevel.HEADING_1, children: [R({ text: "Hello" })] }),
      P({ children: [R({ text: "plain " }), R({ text: "bold", bold: true }), R({ text: " and " }), R({ text: "x()", style: "InlineCode" })] }),
      P({ numbering: { reference: "ul", level: 0 }, children: [R({ text: "one" })] }), P({ numbering: { reference: "ul", level: 0 }, children: [R({ text: "two" })] }),
      P({ style: "Code", children: [R({ text: "def f():" })] }), P({ style: "Code", children: [] }), P({ style: "Code", children: [R({ text: "    return 1" })] }),
      P({ style: "Quote", children: [R({ text: "wise words" })] }),
      new W.Table({ rows: [new W.TableRow({ tableHeader: true, children: [new W.TableCell({ children: [P({ children: [R({ text: "H" })] })] })] }),
        new W.TableRow({ children: [new W.TableCell({ children: [P({ children: [R({ text: "v" })] })] })] })] }),
    ] }] });
  const buf = await W.Packer.toBuffer(wdoc);
  const rd = await C.docxToHtml(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength));
  const want = ["<h1>Hello</h1>", "<strong>bold</strong>", "<code>x()</code>", "<ul><li>one</li><li>two</li></ul>", "<pre>def f():\n\n    return 1</pre>",
    "<blockquote><p>wise words</p></blockquote>", "<thead><tr><th><p>H</p></th></tr></thead><tbody><tr><td><p>v</p></td></tr></tbody>"];
  for (const w of want) check(rd.html.includes(w), "docx → html has " + w, rd.html);
  check(rd.warnings.length === 0, "no warnings for our own styles", rd.warnings.join("\n"));
  let bad = null; try { await C.docxToHtml(new Uint8Array([1, 2, 3]).buffer); } catch (e) { bad = e; }
  check(bad instanceof C.ConvertError && /not a Word \.docx/.test(bad.message), "a broken .docx gives a clear message", bad && bad.message);

  // ---- data as a table (Phase 4): Markdown, plain text, HTML, PDF, Word
  const dcsv = 'id,name,amount,big\n1,"Tea | green",2.50,12345678901234567890\n2,"two\nlines",10,\n';
  const dmd = cv(dcsv, "csv", "md");
  check(dmd === "| id | name | amount | big |\n| ---: | --- | ---: | ---: |\n| 1 | Tea \\| green | 2.50 | 12345678901234567890 |\n| 2 | two<br>lines | 10 |  |\n",
    "csv → markdown table (pipes escaped, numbers right, exact digits)", dmd);
  const dtx = cv(dcsv, "csv", "text");
  check(dtx === "id  name         amount                   big\n--  -----------  ------  --------------------\n 1  Tea | green    2.50  12345678901234567890\n 2  two lines        10\n",
    "csv → aligned text table", dtx);
  const dhtml = C.convert(dcsv, "csv", "html", { htmlFull: false });
  check(dhtml.preview === "html" && dhtml.info === "2 row(s) × 4 column(s)" && dhtml.text.includes('<th class="num">id</th><th>name</th>')
    && dhtml.text.includes("<td>Tea | green</td>") && dhtml.text.includes("<td>two<br>lines</td>"), "csv → html table", dhtml.text);
  check(cv("<a>&amp;<b>x</b></a>", "xml", "html", { htmlFull: false }).includes("<td>x</td>") && cv('[{"x":"<i>"}]', "json", "html", { htmlFull: false }).includes("<td>&lt;i&gt;</td>"),
    "cell text is escaped", cv('[{"x":"<i>"}]', "json", "html", { htmlFull: false }));
  check(cv('[{"a":{"b":1},"t":[1,2]},{"a":{"b":2},"c":"x"}]', "json", "md", { arrays: "join" }) === "| a.b | t | c |\n| ---: | --- | --- |\n| 1 | 1; 2 |  |\n| 2 |  | x |\n",
    "nested json → flattened table, lists joined");
  check(cv("a,b\n1,2", "csv", "md", { csvHeader: false }).startsWith("| Column 1 | Column 2 |"), "no header row → Column 1, 2 …");
  const dpdf = C.convert(dcsv, "csv", "pdf", { pdfOrient: "landscape" });
  check(dpdf.preview === "pdf" && dpdf.text.includes('<table class="data">') && dpdf.text.includes("size: 297mm 210mm"), "csv → pdf page with the table");
  check(C.convert("[]", "json", "md").info === "no rows", "an empty list makes no table");

  // ---- speed: 50,000 rows CSV → JSON → CSV
  const rows = ["id,name,amount"]; for (let i = 0; i < 50000; i++) rows.push(`${i},name ${i},${(i * 1.25).toFixed(2)}`);
  const t0 = Date.now(), bigJson = cv(rows.join("\n"), "csv", "json"), bigCsv = cv(bigJson, "json", "csv"), ms = Date.now() - t0;
  check(bigCsv === rows.join("\n") + "\n", "50k-row round trip is exact");
  check(ms < 8000, `50k-row round trip took ${ms} ms`);

  console.log(`OK ${n} checks (50k rows: ${ms} ms)`);
})().catch((e) => { console.error("FAIL: crashed: " + e.stack); process.exit(1); });
