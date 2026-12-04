"""Text Editor → Compare in a real headless Chrome against the LIVE stack (scripts/smoke.sh).

The diff itself (ui/linediff.js) is checked in node (tests/unit/text_editor_linediff_cases.js: correctness, fuzz, huge and messy
inputs). Here: that the page really uses it (a 50k-line file with 4 scattered edits shows 4 differences — MergeView's own diff
showed ONE whole-file change), the "ignore spaces" / "ignore case" switches, and "As data" (JSON key order / minified vs pretty)."""

import shutil
import time

import pytest

from conftest import BASE_URL

pytestmark = pytest.mark.browser

CHROME = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
DRIVER = shutil.which("chromedriver")
PAGE = BASE_URL + "/tools/text-editor/"


@pytest.fixture()
def d():
    """A fresh browser per test: the page keeps its tabs in localStorage and saves them again when it unloads."""
    if not CHROME:
        pytest.skip("needs chromium / google-chrome")
    pytest.importorskip("selenium")
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service

    o = Options()
    o.binary_location = CHROME
    for arg in ("--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1500,950"):
        o.add_argument(arg)
    o.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    drv = webdriver.Chrome(options=o, service=Service(DRIVER) if DRIVER else Service())
    drv.set_script_timeout(60)
    drv.get(PAGE)
    _wait(drv, "return !!(window.textEditor && window.textEditor.view)")
    yield drv
    errors = [e["message"] for e in drv.get_log("browser") if e["level"] == "SEVERE" and "favicon" not in e["message"]]
    drv.quit()
    assert not errors, errors


def _wait(d, js, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        r = d.execute_script(js)
        if r:
            return r
        time.sleep(0.05)
    raise AssertionError("timed out waiting for: " + js)


def _two_tabs(d, left, right):
    """Open two texts as files (dropped one after the other, so the order is fixed), make the left one active, open Compare."""
    for i, (name, text) in enumerate((("left.txt", left), ("right.txt", right))):
        d.execute_script("const dt = new DataTransfer(); dt.items.add(new File([arguments[1]], arguments[0]));"
                         "document.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));", name, text)
        _wait(d, f"return window.textEditor.tabs.length === {i + 1} && window.textEditor.tabs[{i}].name === '{name}'")
    d.execute_script("document.querySelector('#tabs .tab[data-i=\"0\"]').click()")
    d.find_element("id", "btnCompare").click()
    return _wait(d, "return window.textEditor.merge && document.getElementById('cmpInfo').textContent")


def _sound(d):
    """Outside the differences both sides are equal."""
    return d.execute_script(
        "const m = window.textEditor.merge, a = m.a.state.doc.toString(), b = m.b.state.doc.toString();"
        "let pa = 0, pb = 0; for (const [fa, ta, fb, tb] of window.textEditor.cmpChunks) { if (a.slice(pa, fa) !== b.slice(pb, fb)) return false; pa = ta; pb = tb; }"
        "return a.slice(pa) === b.slice(pb);")


def test_big_file_with_scattered_edits(d):
    lines = [f'{{"id": {i}, "name": "Customer {i}", "note": "x"}}' for i in range(50000)]
    edited = lines[:]
    edited[10] = edited[10].replace("Customer 10", "Customer TEN")
    del edited[20000]
    edited.insert(30000, '{"id": "new"}')
    edited[49999] += " "
    t0 = time.time()
    info = _two_tabs(d, "\n".join(lines), "\n".join(edited))
    assert info == "4 difference(s)", info
    assert len(d.execute_script("return window.textEditor.cmpChunks")) == 4 and _sound(d)
    assert time.time() - t0 < 20
    d.find_element("id", "cmpNext").click()   # ▼ goes to the first difference
    assert "Customer TEN" in d.execute_script("const m = window.textEditor.merge.b; return m.state.doc.lineAt(m.state.selection.main.head).text")


def test_ignore_spaces_and_case(d):
    info = _two_tabs(d, "Name:  Ann\nsame 1\n\tage: 3\nsame 2\nCITY: X\nsame 3\nnew\n", "name: Ann \nsame 1\n    age: 3\nsame 2\ncity: x\nsame 3\n")
    assert info == "4 difference(s)", info
    d.find_element("id", "cmpWs").click()   # the indent line becomes equal
    assert _wait(d, "return document.getElementById('cmpInfo').textContent.includes('ignored')") and \
        d.find_element("id", "cmpInfo").text == "3 difference(s) (spaces ignored)"
    d.find_element("id", "cmpCase").click()
    assert _wait(d, "return document.getElementById('cmpInfo').textContent.includes('case')") and \
        d.find_element("id", "cmpInfo").text == "1 difference(s) (spaces + case ignored)"   # only the extra line "new" is left


def test_as_data(d):
    left = '[{"id": 1, "name": "Ann", "tags": ["a", "b"], "big": 12345678901234567890}]'
    right = '[\n  {\n    "tags": ["a", "b"],\n    "big": 12345678901234567890,\n    "name": "Ann",\n    "id": 1\n  }\n]\n'
    assert _two_tabs(d, left, right) == "1 difference(s)"
    d.find_element("id", "cmpData").click()
    _wait(d, "return window.textEditor.tabs.some((t) => t.name === 'left (as data).json') && !!window.textEditor.merge")
    assert _wait(d, "return document.getElementById('cmpInfo').textContent") == "identical"
    assert d.execute_script("return window.textEditor.tabs.map((t) => t.name)") == ["left.txt", "right.txt", "left (as data).json", "right (as data).json"]
    assert "12345678901234567890" in d.execute_script("return window.textEditor.merge.a.state.doc.toString()")   # exact digits
    d.find_element("id", "cmpClose").click()


def test_as_data_still_finds_real_changes(d):
    _two_tabs(d, "items:\n  - id: 1\n    name: Ann\n  - id: 2\n    name: Bob\n", '{"items": [{"name": "Ann", "id": 1}, {"name": "Rob", "id": 2}]}')
    d.find_element("id", "cmpData").click()   # YAML vs JSON, different order: only Bob → Rob is left
    _wait(d, "return window.textEditor.tabs.some((t) => t.name === 'left (as data).json') && document.getElementById('cmpInfo').textContent")
    assert d.find_element("id", "cmpInfo").text == "1 difference(s)"
    assert '"name": "Bob"' in d.execute_script("const m = window.textEditor.merge.a, c = window.textEditor.cmpChunks[0]; return m.state.sliceDoc(c[0], c[1])")


def test_as_data_refuses_text(d):
    _two_tabs(d, "just some words\non two lines\n", "other words\n")
    d.find_element("id", "cmpData").click()
    _wait(d, "return document.getElementById('toast').textContent.includes('does not look like data')")
