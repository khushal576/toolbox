"""Open every page in headless Chromium and fail on JavaScript errors (console SEVERE)."""

import shutil
import time

import pytest

from conftest import BASE_URL, mounted_tools

pytestmark = pytest.mark.browser

CHROMIUM = shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")
DRIVER = shutil.which("chromedriver")
IGNORE = ("favicon.ico",)  # browsers request it automatically; not a page bug


@pytest.fixture(scope="module")
def driver():
    if not (CHROMIUM and DRIVER):
        pytest.skip("headless browser checks need chromium + chromedriver")
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service

    o = Options()
    o.binary_location = CHROMIUM
    for arg in ("--headless=new", "--no-sandbox", "--disable-gpu", "--window-size=1400,900"):
        o.add_argument(arg)
    o.set_capability("goog:loggingPrefs", {"browser": "ALL"})
    d = webdriver.Chrome(options=o, service=Service(DRIVER))
    yield d
    d.quit()


@pytest.mark.parametrize("path", ["/"] + [f"/tools/{t}/" for t in mounted_tools()])
def test_page_has_no_js_errors(driver, path):
    driver.get_log("browser")  # clear logs from the previous page
    driver.get(BASE_URL + path)
    end = time.time() + 10
    while driver.execute_script("return document.readyState") != "complete" and time.time() < end:
        time.sleep(0.1)
    time.sleep(0.5)  # let on-load fetches finish
    errors = [e["message"] for e in driver.get_log("browser")
              if e["level"] == "SEVERE" and not any(i in e["message"] for i in IGNORE)]
    assert not errors, f"JavaScript errors on {path}:\n" + "\n".join(errors)


def _wait(driver, js, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if driver.execute_script(js):
            return True
        time.sleep(0.1)
    return False


def test_workspace_opens_tool_in_tab_and_lists_settings(driver):
    """Workspace UI (roadmap A4): sidebar → tab with the tool in an iframe; settings table; search filter."""
    driver.execute_script("try { localStorage.clear(); } catch (e) {}")
    driver.get(BASE_URL + "/")
    assert _wait(driver, "return document.querySelectorAll('#nav [data-open]').length > 5")
    # the sidebar re-renders when the status refresh lands, so click the CURRENT element via JS
    driver.execute_script("document.querySelector('#nav [data-open=\"encode-decode\"]').click()")
    assert _wait(driver, "return !!document.querySelector('#pane-tool-encode-decode.active iframe')")
    assert driver.execute_script("return location.hash") == "#/tool/encode-decode"
    assert driver.find_elements("css selector", '#tabList [data-tab="encode-decode"]')
    src = driver.execute_script("return document.querySelector('#pane-tool-encode-decode iframe').getAttribute('src')")
    assert src == "/tools/encode-decode/"

    driver.execute_script("document.querySelector('#nav [data-open=\"settings\"]').click()")
    assert _wait(driver, "return document.querySelectorAll('#rows [data-toggle]').length >= 20")

    q = driver.find_element("id", "q")
    q.send_keys("latex")
    names = driver.execute_script("return [...document.querySelectorAll('#nav [data-open]')].map(e => e.dataset.open)")
    assert "latex-pdf" in names and "encode-decode" not in names
    errors = [e["message"] for e in driver.get_log("browser") if e["level"] == "SEVERE" and "favicon" not in e["message"]]
    assert not errors, errors


def test_datadiff_large_input_runs_as_a_background_job(driver):
    """Roadmap D2: > 2 MB of input → the page submits a job, polls it, renders the stored result."""
    driver.get(f"{BASE_URL}/tools/datadiff-pro/")
    driver.execute_script("""
        const rows = n => Array.from({length: n}, (_, i) => ({id: i, name: 'name-' + i, amount: i * 1.5, note: 'x'.repeat(30)}));
        const left = rows(25000), right = rows(25000);
        for (const i of [3, 777, 24999]) right[i].amount += 1;
        document.getElementById('left-data').value = JSON.stringify(left);
        document.getElementById('right-data').value = JSON.stringify(right);
        document.getElementById('left-format').value = 'json';
        document.getElementById('right-format').value = 'json';
        window.__sawBackground = false;
        new MutationObserver(() => { if (document.getElementById('bg-status').textContent) window.__sawBackground = true; })
          .observe(document.getElementById('bg-status'), {childList: true, characterData: true, subtree: true});
        document.getElementById('btn-compare').click();
    """)
    deadline = time.time() + 120
    while time.time() < deadline:
        if driver.find_element("id", "count-mismatch").text == "3":
            break
        time.sleep(0.5)
    assert driver.find_element("id", "count-mismatch").text == "3", "background compare result not rendered"
    assert driver.execute_script("return window.__sawBackground"), "the background status never showed"


def test_datadiff_side_names(driver):
    """Names for the two sides: used in headers, status labels and exports; blank = the old Left/Right wording;
    filled in by a Vault load, but never over a typed name, and never onto a result already on screen."""
    driver.get(f"{BASE_URL}/tools/datadiff-pro/")
    js = driver.execute_script
    compare = """
        document.getElementById('left-data').value = JSON.stringify([{id: 1, a: 1, onlyL: 5}]);
        document.getElementById('right-data').value = JSON.stringify([{id: 1, a: 2, onlyR: 6}]);
        document.getElementById('results-body').innerHTML = '';
        document.getElementById('btn-compare').click();"""
    badges = "return [...document.querySelectorAll('#results-body tr:not(.group-header) .badge')].map(e => e.textContent).sort()"
    heads = "return ['th-left', 'th-right'].map(i => document.getElementById(i).textContent)"
    type_name = """const e = document.getElementById(arguments[0] + '-name'); e.value = arguments[1];
        e.dispatchEvent(new Event('input'));"""

    js(compare)
    assert _wait(driver, "return document.querySelectorAll('#results-body .badge').length > 2")
    assert js(badges) == ["EXTRA LEFT", "EXTRA RIGHT", "MISMATCH"] and js(heads) == ["← Left Value", "Right Value →"]

    js(type_name, "left", "old <b>shop</b>")                       # typed after the compare: relabels at once, as text
    js(type_name, "right", "new_shop")
    assert js(badges) == ["EXTRA in new_shop", "EXTRA in old <b>shop</b>", "MISMATCH"]
    assert js(heads) == ["← old <b>shop</b>", "new_shop →"]
    assert js("return document.querySelector('.pill-extra').textContent.replace(/\\s+/g, ' ').trim()") == \
        "2 Extra (1 in old <b>shop</b>, 1 in new_shop)"

    js("""window.__out = []; const B = window.Blob;
        window.Blob = function (parts, o) { window.__out.push(parts.join('')); return new B(parts, o); };
        HTMLAnchorElement.prototype.click = function () {};
        document.getElementById('btn-export-csv').click(); document.getElementById('export-modal-confirm').click();""")
    assert _wait(driver, "return window.__out.length === 1")
    csv = js("return window.__out[0]")
    assert csv.startswith("Path,old <b>shop</b>,new_shop,Status,Trace") and "EXTRA in new_shop" in csv
    js("document.getElementById('btn-export').click(); document.getElementById('export-modal-confirm').click();")
    assert _wait(driver, "return window.__out.length === 2")
    out = js("return JSON.parse(window.__out[1])")
    assert out["right_name"] == "new_shop" and {r["status"] for r in out["records"]} == {"MISMATCH", "EXTRA_LEFT", "EXTRA_RIGHT"}

    js(type_name, "left", "")                                       # Vault load (faked): fills the empty box, keeps the typed one
    js("""window.fetch = async () => ({ok: true, json: async () => ({json: '[]'})});
        for (const s of ['left', 'right']) { const e = document.getElementById(s + '-vault-select');
          e.innerHTML = '<option value="lake:ws.orders">orders (3 rows)</option>'; document.getElementById(s + '-vault-load').click(); }""")
    assert _wait(driver, "return document.getElementById('left-name').value === 'ws.orders'")
    assert js("return document.getElementById('right-name').value") == "new_shop"
    assert js(heads) == ["← Left Value", "new_shop →"]              # the result on screen keeps its own names


def test_status_tab_renders(driver):
    """Roadmap E1: the Status tab fills its tables without JavaScript errors."""
    driver.get(f"{BASE_URL}/#/status")
    deadline = time.time() + 30
    while time.time() < deadline and "Updated" not in driver.find_element("id", "stUpdated").text:
        time.sleep(0.5)
    assert len(driver.find_elements("css selector", "#stContainers tr")) >= 5
    severe = [l for l in driver.get_log("browser") if l["level"] == "SEVERE" and not any(i in l["message"] for i in IGNORE)]
    assert not severe, severe


def test_datadiff_stays_light_with_big_data(driver):
    """A big input is only previewed (compare still uses all of it) and results are shown one page at a time."""
    driver.get(f"{BASE_URL}/tools/datadiff-pro/")
    js = driver.execute_script
    js("""
        const rows = Array.from({length: 9000}, (_, i) => ({id: i, name: 'name-' + i, note: 'x'.repeat(40)}));
        setInput('left', JSON.stringify(rows));
        rows.forEach((r) => { r.name += '!'; });
        setInput('right', JSON.stringify(rows));
        window.__full = JSON.stringify(rows);""")
    assert js("return inputBox('right').value.length === SHOW_CHARS && inputBox('right').readOnly && getInput('right') === window.__full")
    assert "Compare uses all of it" in driver.find_element("id", "right-note").text
    js("document.getElementById('btn-compare').click()")
    assert _wait(driver, "return document.getElementById('count-mismatch').textContent === '9000'", 60)
    rows = "return document.querySelectorAll('#results-body tr[data-member]').length"
    assert js(rows) == 500 and "of 9,000 (page 1 of 18)" in driver.find_element("id", "pager-info").text
    js("document.querySelector('#pager [data-page=last]').click()")
    assert js(rows) == 500 and "page 18 of 18" in driver.find_element("id", "pager-info").text
    js("document.querySelector('#right-note button').click()")
    assert js("return getInput('right') === '' && !inputBox('right').readOnly")
    js("""setInput('left', '[\\n{"ok": true, "summary": {"MATCH": 1}, "records": []}\\n]')""")
    assert "saved DataDiff result" in driver.find_element("id", "left-note").text
