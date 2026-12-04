"""Text Editor → Convert in a real headless Chrome against the LIVE stack (scripts/smoke.sh).

The data conversions are covered in node (tests/unit/text_editor_convert_cases.js); here are the parts that need a browser:
reading HTML (HTML → Markdown / text, Markdown → text use DOMParser), the two-pane window, the rendered preview with its
Source switch, PDF (the print-ready page really prints to a PDF with the text in it), and Word: a .docx made from HTML
(checked inside the zip, and read back by LibreOffice when it is installed), the DOCX download in the window, and opening
a .docx file (dropped on the editor) as a Markdown tab. Data as a table (CSV → Markdown / Word …), and EVERY From × To pair once."""

import base64
import io
import os
import tempfile
import zipfile
import shutil
import subprocess
import time

import pytest

from conftest import BASE_URL

pytestmark = pytest.mark.browser

CHROME = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
DRIVER = shutil.which("chromedriver")   # optional: without it selenium's own manager finds a matching one
PAGE = BASE_URL + "/tools/text-editor/"


@pytest.fixture(scope="module")
def d():
    if not CHROME:
        pytest.skip("needs chromium / google-chrome")
    selenium = pytest.importorskip("selenium")  # noqa: F841
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service

    o = Options()
    o.binary_location = CHROME
    for arg in ("--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1500,950"):
        o.add_argument(arg)
    o.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    drv = webdriver.Chrome(options=o, service=Service(DRIVER) if DRIVER else Service())
    drv.set_script_timeout(30)
    drv.get(PAGE)
    drv.execute_script("localStorage.clear()")
    drv.get(PAGE)
    _wait(drv, "return !!(window.textEditor && window.textEditor.view)")
    yield drv
    drv.quit()


def _wait(d, js, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        r = d.execute_script(js)
        if r:
            return r
        time.sleep(0.1)
    raise AssertionError("timed out waiting for: " + js)


def _conv(d, text, frm, to, opts=None):
    """Call convert.js (the module the page loads) inside the browser."""
    return d.execute_async_script(
        "const [t, f, to, o, done] = arguments;"
        "import(new URL('convert.js?v=3', location.href).href).then((C) => done(C.convert(t, f, to, o || {}).text)).catch((e) => done('ERROR ' + e.message));",
        text, frm, to, opts or {})


def _set_text(d, text, name="notes.md"):
    d.execute_script("const v = window.textEditor.view; v.dispatch({changes: {from: 0, to: v.state.doc.length, insert: arguments[0]}, selection: {anchor: 0}});"
                     "const i = [...document.querySelectorAll('#tabs .tab')].findIndex((e) => e.classList.contains('active'));"
                     "window.textEditor.tabs[i].name = arguments[1];", text, name)


HTML = """<!DOCTYPE html><html><head><title>Ignore me</title><style>p{color:red}</style><script>var x=1</script></head><body>
<h1>Report</h1><p>Some <strong>bold</strong>, <em>italic</em> and <code>code</code> with a <a href="https://example.com/a">link</a>.</p>
<ul><li>one</li><li>two<ul><li>two-a</li></ul></li></ul><ol><li>first</li><li>second</li></ol>
<table><thead><tr><th>Name</th><th>Qty</th></tr></thead><tbody><tr><td>Tea</td><td>2</td></tr></tbody></table>
<pre>line 1
    indented</pre><blockquote><p>quoted</p></blockquote><p><del>gone</del></p></body></html>"""


def test_html_to_markdown(d):
    md = _conv(d, HTML, "html", "md")
    assert not md.startswith("ERROR"), md
    for want in ("# Report", "**bold**", "*italic*", "`code`", "[link](https://example.com/a)", "- one", "- two", "1. first",
                 "| Name | Qty |", "| Tea | 2", "```\nline 1\n    indented\n```", "> quoted", "~gone~"):
        assert want in md, (want, md)
    assert "Ignore me" not in md and "var x" not in md and "color:red" not in md, md
    assert "Report\n======" in _conv(d, HTML, "html", "md", {"mdHeading": "setext"})


def test_html_and_markdown_to_text(d):
    t = _conv(d, HTML, "html", "text")
    assert t.startswith("Report\n\nSome bold, italic and code with a link (https://example.com/a).\n\n- one\n- two\n  - two-a\n\n1. first\n2. second"), t
    assert "Name\tQty\nTea\t2" in t and "line 1\n    indented" in t and "quoted" in t and "Ignore me" not in t, t
    t2 = _conv(d, "# Title\n\nA [site](https://x.org) and **b**.\n\n- a\n- b\n", "md", "text")
    assert t2 == "Title\n\nA site (https://x.org) and b.\n\n- a\n- b\n", t2


def test_window_markdown_to_html_preview_and_source(d):
    _set_text(d, "# Hello\n\nThis is **Markdown**.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    d.find_element("id", "btnConvert").click()
    _wait(d, "return document.getElementById('convDlg').classList.contains('show')")
    assert d.find_element("id", "convFrom").get_attribute("value") == "md"
    assert d.find_element("id", "convTo").get_attribute("value") == "html"
    assert d.execute_script("return [...document.querySelectorAll('#convTo option')].filter(o => o.disabled).map(o => o.value)") == \
        ["csv", "tsv", "json", "jsonl", "xml", "yaml"]
    _wait(d, "return window.textEditor.convKind === 'html'")
    d.switch_to.frame(d.find_element("id", "convFrame"))
    assert d.find_element("tag name", "h1").text == "Hello" and len(d.find_elements("tag name", "td")) == 2
    d.switch_to.default_content()
    assert "<title>notes</title>" in d.execute_script("return window.textEditor.convResult")
    # Source → edit → Rendered shows the edit
    d.find_element("id", "convViewBtn").click()
    assert d.find_element("id", "convRight").is_displayed() and not d.find_element("id", "convPreview").is_displayed()
    # edit the source like a person: select all in the right editor and type a small page
    from selenium.webdriver.common.keys import Keys
    ed = d.find_element("css selector", "#convRight .cm-content")
    ed.click()
    ed.send_keys(Keys.CONTROL, "a")
    ed.send_keys("<h1>Typed by hand</h1>")
    d.find_element("id", "convViewBtn").click()
    d.switch_to.frame(d.find_element("id", "convFrame"))
    assert d.find_element("tag name", "h1").text == "Typed by hand"
    d.switch_to.default_content()


def test_window_pdf(d):
    from selenium.webdriver.support.ui import Select
    Select(d.find_element("id", "convTo")).select_by_value("pdf")
    _wait(d, "return window.textEditor.convKind === 'pdf'")
    assert d.find_element("id", "convDown").text.startswith("🖨 Save as PDF")
    assert not d.find_element("id", "convCopy").is_enabled() and not d.find_element("id", "convTab").is_enabled()
    assert not d.find_element("id", "convViewBtn").is_displayed()
    Select(d.find_element("css selector", '#convToOpts select[data-opt="pdfOrient"]')).select_by_value("landscape")
    _wait(d, "return document.getElementById('convFrame').srcdoc.includes('size: 297mm 210mm')")
    # the button calls print() on the frame (stubbed here: headless Chrome has no print window)
    d.execute_script("window.__printed = 0; document.getElementById('convFrame').contentWindow.print = () => { window.__printed++; };")
    d.find_element("id", "convDown").click()
    assert d.execute_script("return window.__printed") == 1
    page = d.execute_script("return window.textEditor.convResult")
    Select(d.find_element("css selector", '#convToOpts select[data-opt="pdfOrient"]')).select_by_value("portrait")
    d.find_element("id", "convX").click()
    # and that page really prints to a PDF containing the text (Chrome's own print engine = what "Save as PDF" uses)
    d.execute_script("window.open('about:blank', 'pdfcheck')")
    main = d.current_window_handle
    d.switch_to.window([h for h in d.window_handles if h != main][0])
    d.execute_script("document.open(); document.write(arguments[0]); document.close();", page)
    pdf = base64.b64decode(d.print_page())
    d.close()
    d.switch_to.window(main)
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000
    if shutil.which("pdftotext"):
        txt = subprocess.run(["pdftotext", "-", "-"], input=pdf, capture_output=True).stdout.decode()
        assert "Hello" in txt and "Markdown" in txt, txt


def _docx(d, html, opts=None):
    """convert.js's htmlToDocx in the browser → the .docx bytes."""
    b64 = d.execute_async_script(
        "const [h, o, done] = arguments;"
        "import(new URL('convert.js?v=3', location.href).href).then(async (C) => {"
        "  const blob = await C.htmlToDocx(h, o); const r = new FileReader(); r.onload = () => done(r.result.split(',')[1]); r.readAsDataURL(blob);"
        "}).catch((e) => done('ERROR ' + e.message));", html, opts or {})
    assert not b64.startswith("ERROR"), b64
    return base64.b64decode(b64)


def test_docx_from_html(d):
    data = _docx(d, HTML + '<p><img src="x.png" alt="A chart"></p><ol start="5"><li>five</li></ol>', {"title": "Report", "pdfOrient": "landscape"})
    z = zipfile.ZipFile(io.BytesIO(data))
    xml = z.read("word/document.xml").decode()
    for want in ('w:val="Heading1"', ">Report<", "<w:b/>", "<w:i/>", 'w:val="InlineCode"', "<w:hyperlink", "<w:numPr>", "<w:tbl>",
                 'w:val="Code"', ">    indented<", 'w:val="Quote"', "<w:strike/>", "[image: A chart]", 'w:orient="landscape"'):
        assert want in xml, want
    assert "Ignore me" not in xml and "var x" not in xml
    assert "https://example.com/a" in z.read("word/_rels/document.xml.rels").decode()
    assert 'w:val="5"' in z.read("word/numbering.xml").decode()   # <ol start="5"> counts from 5
    if shutil.which("soffice"):   # a real reader opens it: LibreOffice → plain text
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "report.docx")
            open(src, "wb").write(data)
            # its own profile: a LibreOffice already open on this machine would otherwise make this call do nothing
            subprocess.run(["soffice", "-env:UserInstallation=file://" + os.path.join(tmp, "lo-profile"), "--headless",
                            "--convert-to", "txt:Text", "--outdir", tmp, src], capture_output=True, timeout=180)
            txt = open(os.path.join(tmp, "report.txt"), encoding="utf-8-sig").read()
        for want in ("Report", "Some bold, italic and code with a link.", "one", "two-a", "1. first", "Name", "Tea",
                     "line 1\n    indented", "quoted", "[image: A chart]", "5. five"):
            assert want in txt, (want, txt)


def test_window_docx_download(d):
    from selenium.webdriver.support.ui import Select
    _set_text(d, "# Plan\n\nSome **bold** text.\n\n- a\n- b\n", "plan.md")
    d.find_element("id", "btnConvert").click()
    _wait(d, "return document.getElementById('convDlg').classList.contains('show')")
    Select(d.find_element("id", "convTo")).select_by_value("docx")
    _wait(d, "return window.textEditor.convKind === 'docx'")
    assert d.find_element("id", "convDown").text == "⬇ Download .docx"
    assert not d.find_element("id", "convCopy").is_enabled() and not d.find_element("id", "convTab").is_enabled()
    assert d.execute_script("return [...document.querySelectorAll('#convToOpts [data-opt]')].map(e => e.dataset.opt)") == ["pdfSize", "pdfOrient", "pdfMargin"]
    d.switch_to.frame(d.find_element("id", "convFrame"))
    assert d.find_element("tag name", "h1").text == "Plan"
    d.switch_to.default_content()
    # catch the download instead of saving it
    d.execute_script("window.__blob = null; window.__name = null; const make = URL.createObjectURL;"
                     "URL.createObjectURL = (b) => { window.__blob = b; return make.call(URL, b); };"
                     "window.__click = HTMLAnchorElement.prototype.click; HTMLAnchorElement.prototype.click = function () { window.__name = this.download; };")
    d.find_element("id", "convDown").click()
    _wait(d, "return window.__name")
    d.execute_script("HTMLAnchorElement.prototype.click = window.__click;")
    assert d.execute_script("return window.__name") == "plan.docx"
    assert d.execute_script("return window.__blob.type") == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    b64 = d.execute_async_script("const done = arguments[0]; const r = new FileReader(); r.onload = () => done(r.result.split(',')[1]); r.readAsDataURL(window.__blob);")
    xml = zipfile.ZipFile(io.BytesIO(base64.b64decode(b64))).read("word/document.xml").decode()
    assert ">Plan<" in xml and ">bold<" in xml and "<w:numPr>" in xml
    d.find_element("id", "convX").click()


def _drop(d, name, data):
    d.execute_script("const [name, b64] = arguments; const bin = atob(b64), u = new Uint8Array(bin.length);"
                     "for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);"
                     "const dt = new DataTransfer(); dt.items.add(new File([u], name));"
                     "document.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));",
                     name, base64.b64encode(data).decode())


def test_open_docx_file(d):
    data = _docx(d, HTML)
    _drop(d, "Report.docx", data)
    _wait(d, "return window.textEditor.tabs.some((t) => t.name === 'Report.md')")
    md = _wait(d, "return window.textEditor.view.state.doc.toString()")
    for want in ("# Report", "**bold**", "*italic*", "`code`", "[link](https://example.com/a)", "- one", "  - two-a", "1. first",
                 "| Tea | 2", "```\nline 1\n    indented\n```", "> quoted", "~~gone~~"):
        assert want in md, (want, md)
    _drop(d, "broken.docx", b"not a zip")
    _wait(d, "return document.getElementById('toast').textContent.includes('Could not open broken.docx')")
    assert "not a Word .docx" in d.find_element("id", "toast").text


SAMPLES = {   # one small input per readable format; each mentions "Widget" so every result can be checked for it
    "csv": "id,name,price\n1,Widget,2.50\n2,Gadget,10\n",
    "tsv": "id\tname\tprice\n1\tWidget\t2.50\n",
    "json": '[{"id": 1, "name": "Widget", "tags": ["a", "b"], "price": 2.50}]',
    "jsonl": '{"id": 1, "name": "Widget"}\n{"id": 2, "name": "Gadget"}\n',
    "xml": '<items><item id="1"><name>Widget</name></item><item id="2"><name>Gadget</name></item></items>',
    "yaml": "items:\n  - id: 1\n    name: Widget\n  - id: 2\n    name: Gadget\n",
    "md": "# Widget\n\nA **bold** list:\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n",
    "html": "<h1>Widget</h1><p>Some <em>text</em>.</p><ul><li>one</li></ul>",
    "text": "Widget notes\n\nSecond paragraph.\n",
}


def test_every_conversion(d):
    """Every From (9 formats) × every To (11 formats) in the browser: data → data / documents works, a document → data is refused
    with the plain message, every result mentions Widget, and every DOCX result really becomes a .docx (a zip)."""
    r = d.execute_async_script(
        "const [samples, done] = arguments;"
        "import(new URL('convert.js?v=3', location.href).href).then(async (C) => {"
        "  const bad = [], seen = []; const tos = Object.keys(C.FORMATS);"
        "  for (const [from, text] of Object.entries(samples)) for (const to of tos) {"
        "    const pair = from + '>' + to; seen.push(pair);"
        "    const docToData = C.FORMATS[from].kind === 'doc' && C.FORMATS[to].kind === 'data';"
        "    try {"
        "      const res = C.convert(text, from, to, {});"
        "      if (docToData) { bad.push(pair + ': should be refused'); continue; }"
        "      if (!/Widget/.test(res.text)) bad.push(pair + ': no Widget in ' + res.text.slice(0, 200));"
        "      if (to === 'docx') { const b = await C.htmlToDocx(res.html, {}); const head = new Uint8Array(await b.slice(0, 2).arrayBuffer());"
        "        if (!(head[0] === 0x50 && head[1] === 0x4b) || b.size < 3000) bad.push(pair + ': not a docx'); }"
        "    } catch (e) { if (!(docToData && /cannot be turned into data/.test(e.message))) bad.push(pair + ': ' + e.message); }"
        "  }"
        "  done({ bad, n: seen.length });"
        "}).catch((e) => done({ bad: ['crashed: ' + e.message], n: 0 }));", SAMPLES)
    assert r["n"] == 9 * 11 and not r["bad"], r


def test_window_data_as_table(d):
    from selenium.webdriver.support.ui import Select
    _set_text(d, "id,name,price\n1,Widget,2.50\n2,Gadget,10\n", "orders.csv")
    d.find_element("id", "btnConvert").click()
    _wait(d, "return document.getElementById('convDlg').classList.contains('show')")
    assert d.find_element("id", "convFrom").get_attribute("value") == "csv"
    assert d.execute_script("return [...document.querySelectorAll('#convTo option')].filter(o => o.disabled).length") == 0
    Select(d.find_element("id", "convTo")).select_by_value("md")
    _wait(d, "return (window.textEditor.convResult || '').startsWith('| id |')")
    assert d.execute_script("return window.textEditor.convResult") == "| id | name | price |\n| ---: | --- | ---: |\n| 1 | Widget | 2.50 |\n| 2 | Gadget | 10 |\n"
    assert d.execute_script("return [...document.querySelectorAll('#convToOpts [data-opt]')].map(e => e.dataset.opt)") == ["arrays"]
    assert "2 row(s) × 3 column(s)" in d.find_element("id", "convInfo").text
    Select(d.find_element("id", "convTo")).select_by_value("html")
    _wait(d, "return window.textEditor.convKind === 'html'")
    d.switch_to.frame(d.find_element("id", "convFrame"))
    assert [e.text for e in d.find_elements("tag name", "th")] == ["id", "name", "price"] and len(d.find_elements("css selector", "td.num")) == 4
    d.switch_to.default_content()
    # a document as input again: the Markdown options come back, data targets are greyed out
    Select(d.find_element("id", "convFrom")).select_by_value("md")
    assert d.execute_script("return [...document.querySelectorAll('#convTo option')].filter(o => o.disabled).map(o => o.value)") == \
        ["csv", "tsv", "json", "jsonl", "xml", "yaml"]
    d.find_element("id", "convX").click()
    xml = zipfile.ZipFile(io.BytesIO(_docx(d, d.execute_async_script(
        "const done = arguments[0]; import(new URL('convert.js?v=3', location.href).href).then((C) => done(C.convert('id,name\\n1,Widget\\n', 'csv', 'docx', {}).html));")))).read("word/document.xml").decode()
    assert "<w:tblHeader/>" in xml and 'w:val="right"' in xml and ">Widget<" in xml


def test_download_file_name(d):
    """The file-name box: starts as the tab's name, the To format's extension is shown and added (not twice), odd characters are
    replaced, and the name becomes the document title (what the PDF print window suggests)."""
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import Select
    _set_text(d, "# Plan\n\ntext\n", "plan.md")
    d.find_element("id", "btnConvert").click()
    _wait(d, "return document.getElementById('convDlg').classList.contains('show')")
    Select(d.find_element("id", "convTo")).select_by_value("html")
    box = d.find_element("id", "convName")
    assert box.get_attribute("value") == "plan" and d.find_element("id", "convExt").text == ".html"
    d.execute_script("window.__names = []; window.__click = HTMLAnchorElement.prototype.click;"
                     "HTMLAnchorElement.prototype.click = function () { window.__names.push(this.download); };")
    try:
        box.send_keys(Keys.CONTROL, "a")
        box.send_keys("Q3 report: final?")
        _wait(d, "return (window.textEditor.convResult || '').includes('<title>Q3 report_ final_</title>')")   # the title follows the name
        d.find_element("id", "convDown").click()
        box.send_keys(Keys.CONTROL, "a")
        box.send_keys("notes.html")              # typed extension: not added twice, and the hint disappears
        assert d.find_element("id", "convExt").text == ""
        box.send_keys(Keys.ENTER)                # Enter downloads
        Select(d.find_element("id", "convTo")).select_by_value("md")
        assert d.find_element("id", "convExt").text == ".md"
        d.find_element("id", "convDown").click()
        box.send_keys(Keys.CONTROL, "a")
        box.send_keys(Keys.DELETE)               # empty box: back to the tab's name
        d.find_element("id", "convDown").click()
        assert d.execute_script("return window.__names") == ["Q3 report_ final_.html", "notes.html", "notes.html.md", "plan.md"]
    finally:
        d.execute_script("HTMLAnchorElement.prototype.click = window.__click;")
        d.find_element("id", "convX").click()


def test_no_js_errors(d):
    errors = [e["message"] for e in d.get_log("browser") if e["level"] == "SEVERE" and "favicon" not in e["message"]]
    assert not errors, errors
