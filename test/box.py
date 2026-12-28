"""Compare proof lines in Chrome's typing box and an ordinary text element.

Build docs first. Run from a temporary venv with Playwright and Pillow.
"""
import argparse
from base64 import b64decode
from contextlib import contextmanager
from functools import partial
import gzip
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
from threading import Thread
from xml.etree import ElementTree

from PIL import Image, ImageChops, ImageOps
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
LANGS = {"ckb": "rtl", "kmr": "ltr"}
FAMILIES = {"ckb": "Sorani", "kmr": "Kurmanji"}
CANONICAL = "https://choxos.github.io/behele/"


def metadata_check(page, docs):
    meta, links, head = page.evaluate("""() => [
      [...document.head.querySelectorAll("meta")].map(m => [m.name || m.getAttribute("property"), m.content, m.media]),
      Object.fromEntries([...document.head.querySelectorAll("link")].map(link => [link.rel, link.href])),
      JSON.parse(document.querySelector('script[type="application/ld+json"]').textContent)
    ]""")
    tags = {name: content for name, content, _ in meta}
    title, description = tags["og:title"], tags["description"]
    assert page.title() == tags["twitter:title"] == title and 0 < len(title) < 65
    assert 120 <= len(description) <= 160 and description == tags["og:description"] == tags["twitter:description"]
    assert links["canonical"] == tags["og:url"] == head["url"] == CANONICAL
    assert links["license"] == head["license"]
    assert tags["og:type"] == "website" and tags["og:site_name"] == head["name"] == "Bêhele"
    assert tags["og:locale"] == "cb_IQ"
    assert {value for name, value, _ in meta if name == "og:locale:alternate"} == {"ku_TR", "en_US"}
    assert tags["og:image"] == tags["twitter:image"] == head["image"] == CANONICAL + "preview.png"
    assert tags["og:image:type"] == "image/png" and tags["twitter:card"] == "summary_large_image"
    assert tags["og:image:alt"] == tags["twitter:image:alt"] and len(tags["og:image:alt"].split()) > 5
    with Image.open(docs / "preview.png") as preview:
        assert preview.size == (int(tags["og:image:width"]), int(tags["og:image:height"])) == (1200, 630)
        assert preview.crop((0, 420, 1200, 550)).convert("L").getextrema()[0] < 50, "Missing preview caption"
        proof = lines((docs / "preview.png").read_bytes())
        assert len(proof) == 1 and proof[0][0] == "red"
        assert all(left >= preview.width / 2 for left, _ in proof[0][1])
    assert tags["author"] == "choxos" and tags["color-scheme"] == "light dark"
    assert {media for name, _, media in meta if name == "theme-color"} == {
        "(prefers-color-scheme: light)", "(prefers-color-scheme: dark)"
    }
    assert "hreflang" not in page.locator("head").inner_html()
    assert "SoftwareApplication" in head["@type"] and head["alternateName"] == "بێهەڵە"
    assert head["offers"]["price"] == 0 and set(head["inLanguage"]) == set(LANGS)
    assert head["codeRepository"] == "https://github.com/choxos/behele"
    assert links["icon"].startswith("data:image/svg+xml,")
    with Image.open(io.BytesIO(b64decode(links["apple-touch-icon"].split(",", 1)[1]))) as icon:
        assert icon.size == (180, 180)
    assert f"Sitemap: {CANONICAL}sitemap.xml" in (docs / "robots.txt").read_text()
    assert [loc.text for loc in ElementTree.parse(docs / "sitemap.xml").findall(".//{*}loc")] == [CANONICAL]
    source = (docs / "index.html").read_text(encoding="utf-8")
    assert len(source.encode()) <= 58_000
    assert "\u200c" not in source
    assert re.findall(r"(?<!\w)ر(?=\w)", source) == ["ر", "ر"]
    print("Page metadata, icons, sitemap, size limit and Sorani source spelling passed.")


def lines(png):
    """Red and blue line positions grouped by the rows they occupy."""
    im = Image.open(io.BytesIO(png)).convert("RGB")
    w, h = im.size
    channels = im.split()
    groups = []
    for color in ("red", "blue"):
        band = set()
        col = 0 if color == "red" else 2
        other = ImageChops.lighter(channels[(col + 1) % 3], channels[(col + 2) % 3])
        mask = ImageChops.subtract(channels[col], other).point(lambda value: 255 * (value > 60)).tobytes()
        for y in range(h + 1):
            row = mask[y * w:(y + 1) * w]
            if 255 in row:
                band.update(x for x, on in enumerate(row) if on)
            elif band:
                spans = []
                for x in sorted(band):
                    if spans and x == spans[-1][1]:
                        spans[-1][1] += 1
                    else:
                        spans.append([x, x + 1])
                groups.append((color, spans))
                band.clear()
    return groups


def same(a, b):
    return len(a) == len(b) and all(
        c == d and len(xs) == len(ys) and
        all(abs(l - m) <= 3 and abs(r - s) <= 3 for (l, r), (m, s) in zip(xs, ys))
        for (c, xs), (d, ys) in zip(a, b)
    )


def fresh(page, text, lang):
    return page.evaluate(
        """async ([text, lang]) => {
          const editor = document.getElementById("editor");
          const node = editor.cloneNode(false);
          node.id = "comparison";
          node.lang = lang;
          node.dir = editor.dir;
          for (const property of getComputedStyle(editor)) {
            node.style.setProperty(property, getComputedStyle(editor).getPropertyValue(property));
          }
          node.style.width = editor.getBoundingClientRect().width + "px";
          node.style.height = "auto";
          node.style.outline = "none";
          node.style.margin = "0";
          node.style.position = "absolute";
          node.style.inset = "0 auto auto 0";
          node.style.zIndex = "5";
          node.style.backgroundColor = getComputedStyle(document.body).backgroundColor;
          node.removeAttribute("contenteditable");
          node.textContent = text;
          document.getElementById("comparison")?.remove();
          editor.after(node);
          node.getBoundingClientRect();
          await document.fonts.ready;
        }""",
        [text, lang],
    )


def example_checks(page, lang):
    sample, fixed, rows = page.evaluate("""lang => {
      const {text, rows} = copy.examples[lang], rules = BeheleRules[lang];
      const fix = source => BeheleFix.fix(source, rules, lang);
      return [text, fix(text), rows.map(([kind, wrong, right]) => [kind, wrong, right, fix(wrong), fix(right)])];
    }""", lang)
    expected = sample
    if lang == "ckb":
        assert [kind for kind, *_ in rows] == ["red", "initial", "join", "habit", "zwnj", "blue", "medial", "final"]
        assert sample == (
            "هەموو ڕۆژێک زور دەنوسم.\nبەلام هەمیشە وشەی راست نادۆزمەوە.\n"
            "ڕۆژیک دە چم بۆ کتێبخانە.\nلەوێ سەبارەت بە شارە كۆنەکان انوسم."
        )
        expected = (
            "هەموو ڕۆژێک زۆر دەنووسم.\nبەڵام هەمیشە وشەی ڕاست نادۆزمەوە.\n"
            "ڕۆژێک دەچم بۆ کتێبخانە.\nلەوێ سەبارەت بە شارە کۆنەکان ئەنووسم."
        )
    for kind, wrong, right, actual, corrected in rows:
        assert actual == right and corrected == right, (lang, wrong, actual, right, corrected)
        if lang == "kmr":
            expected = expected.replace(wrong, right)
        fresh(page, wrong, lang)
        proof = lines(page.locator("#comparison").screenshot())
        color = "blue" if kind in ("blue", "final", "zwnj") else "red"
        assert any(ink == color for ink, _ in proof), (lang, wrong, proof)
        if kind == "initial":
            assert len(proof) == len(proof[0][1]) == 1, (wrong, proof)
        fresh(page, right, lang)
        assert not lines(page.locator("#comparison").screenshot()), (lang, right)
        page.locator("#comparison").evaluate("node => node.remove()")
    assert expected != sample and fixed == expected, (lang, fixed, expected)
    if lang == "ckb":
        for text, color in zip(sample.splitlines(), ("red", "red", "red", "blue")):
            fresh(page, text, lang)
            proof = lines(page.locator("#comparison").screenshot())
            assert sum(len(spans) for _, spans in proof) == 2, (text, proof)
            assert any(ink == color for ink, _ in proof), (text, proof)
            page.locator("#comparison").evaluate("node => node.remove()")
    print(f"{lang}: sample and {len(rows)} specimen corrections match their proof lines.")


def samples(root, lang):
    heldout = root / "data" / f"heldout-{lang}.json"
    if heldout.is_file():
        data = json.loads(heldout.read_text(encoding="utf-8"))
        groups = {"sample": data} if isinstance(data, list) else data
        return [s for group in groups.values() for s in group[:8]]
    return []


def compare(page, texts, lang):
    editor = page.locator("#editor")
    plain = page.locator("#comparison")
    dock = page.locator("#dock-wrap")
    dock.evaluate("node => node.style.visibility = 'hidden'")
    sheet = page.locator(".sheet")
    sheet.evaluate("node => node.style.height = 'auto'")
    bad = marked = 0
    for text in texts:
        page.evaluate("scrollTo(0, 0)")
        fresh(page, text, lang)
        a = lines(plain.screenshot())
        plain.evaluate("node => node.remove()")
        editor.fill(text)
        editor.evaluate("node => node.blur()")
        b = lines(editor.screenshot())
        marked += bool(a)
        if not same(a, b):
            print(f"{lang} FAIL {text!r} | plain {a} | typing box {b}")
            bad += 1
    sheet.evaluate("node => node.style.removeProperty('height')")
    dock.evaluate("node => node.style.removeProperty('visibility')")
    return bad, marked


def edit_check(page, sample, lang):
    editor = page.locator("#editor")
    editor.fill(sample)
    editor.evaluate("""node => {
      node.focus();
      const selection = getSelection();
      selection.collapse(node.firstChild, 1);
    }""")
    page.keyboard.press("Backspace")
    editor.evaluate("node => node.blur()")
    edited = editor.inner_text()
    assert edited == sample[1:], f"{lang}: Backspace did not delete the first character"
    live = lines(editor.screenshot())
    fresh(page, edited, lang)
    plain = page.locator("#comparison")
    result = same(live, lines(plain.screenshot()))
    plain.evaluate("node => node.remove()")
    return result


@contextmanager
def web_server(docs):
    compressed = {path.name: gzip.compress(path.read_bytes())
                  for path in docs.iterdir() if path.suffix in (".html", ".js")}

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_head(self):
            data = compressed.get(self.path.removeprefix("/").split("?", 1)[0])
            if data is None:
                return super().send_head()
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(self.path.split("?", 1)[0]))
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return io.BytesIO(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=docs)) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/index.html"
        finally:
            server.shutdown()


def painted_lines(page, cdp):
    # Playwright screenshots normally wait for fonts, which would hide the loading state.
    box = page.locator("#editor").bounding_box()
    png = cdp.send("Page.captureScreenshot", {"clip": {**box, "scale": 1}})
    return lines(b64decode(png["data"]))


def wait_for_red(page, cdp, family, cold=True):
    page.wait_for_function("family => [...document.fonts].some(f => f.family === family && f.status === 'loaded')",
                           arg=family, timeout=30000)
    path = f"Behele{family}-Regular.woff2"
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    delay = page.evaluate("""path => performance.now() - performance.getEntriesByType('resource')
      .findLast(entry => entry.name.endsWith(path)).responseEnd""", path)
    result = painted_lines(page, cdp)
    assert any(color == "red" for color, _ in result), f"{family}: no painted red underline after font load"
    if cold:
        assert delay <= 1000, f"{family}: paint check began {delay:.0f} ms after font transfer"
    page.wait_for_function("document.querySelector('#count span')?.textContent > 0", timeout=30000)
    return delay


def cold_load(launch, url, lang, notes, mode):
    family = FAMILIES[lang] + ("Notes" if notes else "")
    browser = launch()
    try:
        viewport = {"width": 360, "height": 800} if mode == "slow" else {"width": 1440, "height": 900}
        page = browser.new_page(viewport=viewport, reduced_motion="reduce", color_scheme="dark")
        page.add_init_script(f"localStorage.setItem('behele.notes', '{str(notes).lower()}');"
                             "localStorage.setItem('behele.english', 'true');")
        requests = []
        page.on("request", lambda req: requests.append(req.url.rsplit("/", 1)[-1]) if req.resource_type == "font" else None)
        cdp = page.context.new_cdp_session(page)
        if mode == "slow":
            cdp.send("Network.enable")
            cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 150,
                     "downloadThroughput": 187500, "uploadThroughput": 93750})
        if mode == "blocked":
            page.route("**/*.woff2", lambda route: route.abort())
        page.goto(f"{url}#{lang}", wait_until="domcontentloaded")
        assert page.locator("#editor").inner_text(), f"{family}: first paint has no sample"
        if mode == "slow":
            assert page.locator("#count").inner_text() == "Loading…", f"{family}: loading state missing"
            assert not painted_lines(page, cdp), f"{family}: unexpected fallback marks"
        if mode == "blocked":
            page.wait_for_function("document.querySelector('#status').textContent.includes('font failed to load')")
            assert not page.locator("#count").inner_text(), f"{family}: count claimed marks after failure"
            assert not painted_lines(page, cdp), f"{family}: fallback drew marks after font failure"
        else:
            delay = wait_for_red(page, cdp, family)
            print(f"{family} {mode}: red pixels within {delay:.0f} ms of transfer", flush=True)
        assert set(requests) == {f"Behele{family}-Regular.woff2"}, requests
        if mode == "blocked":
            print(f"{family} {mode}: error reported and no marks claimed", flush=True)
    finally:
        browser.close()


def switch_fonts(launch, url):
    browser = launch()
    try:
        page = browser.new_page(viewport={"width": 768, "height": 900}, reduced_motion="reduce")
        page.add_init_script("localStorage.setItem('behele.english', 'true');")
        cdp = page.context.new_cdp_session(page)
        page.goto(url + "#kmr", wait_until="domcontentloaded")
        wait_for_red(page, cdp, "KurmanjiNotes")
        for family in ("Kurmanji", "Sorani"):
            pending = []
            page.route(f"**/Behele{family}-Regular.woff2", lambda route: pending.append(route))
            if family == "Kurmanji":
                page.locator("#editor").evaluate("""editor => {
                  editor.focus();
                  getSelection().setBaseAndExtent(editor.firstChild, 7, editor.firstChild, 2);
                  const notes = document.querySelector('#notes');
                  notes.checked = false;
                  notes.dispatchEvent(new Event('change'));
                }""")
            else:
                page.locator("#pick-ckb").click()
            page.wait_for_function("document.querySelector('#count').hasAttribute('data-loading')")
            assert not painted_lines(page, cdp), f"{family}: lines still painted while switching"
            assert pending, f"{family}: no new font requested"
            for route in pending:
                route.continue_()
            wait_for_red(page, cdp, family, cold=False)
            if family == "Kurmanji":
                assert page.evaluate("""() => {
                  const editor = document.querySelector('#editor'), s = getSelection();
                  return document.activeElement === editor && s.anchorNode === editor.firstChild &&
                    s.focusNode === editor.firstChild && s.anchorOffset === 7 && s.focusOffset === 2;
                }"""), "Changing the font moved the selection or focus"
        print("Font switches passed, including a focused backward selection.")
    finally:
        browser.close()


def tab_to(page, locator):
    for _ in range(60):
        if locator.evaluate("node => node === document.activeElement"):
            return
        page.keyboard.press("Tab")
    raise AssertionError(f"Unreachable via Tab: {locator}")


def review_checks(launch, url, root):
    browser = launch()
    try:
        context = browser.new_context(viewport={"width": 768, "height": 900}, reduced_motion="reduce",
                                      permissions=["clipboard-read", "clipboard-write"])
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda entry: errors.append(entry.text) if entry.type == "error" else None)
        page.add_init_script("""localStorage.setItem('behele.english', 'true');
          if (!sessionStorage.getItem('seeded')) {
            localStorage.setItem('behele.ckb.text', 'old Sorani draft');
            localStorage.setItem('behele.kmr.text', 'old Kurmanji draft');
            sessionStorage.setItem('seeded', '1');
          }""")
        page.goto(url + "#kmr")
        fix = page.get_by_role("button", name="Review changes")
        editor = page.locator("#editor")
        modal = page.get_by_role("dialog")
        assert page.evaluate("storage('ckb.text') === 'old Sorani draft' && storage('kmr.text') === null")
        assert editor.inner_text() == "old Kurmanji draft"
        assert "Draft restored" in page.locator("#status").inner_text()
        page.locator("#clear").click()
        assert not editor.inner_text()
        assert editor.evaluate("node => getComputedStyle(node).caretColor === getComputedStyle(node).color")
        page.evaluate("location.hash = 'constructor'")
        page.wait_for_function("location.hash === '#constructor'")
        assert editor.get_attribute("lang") == "kmr"
        tab_to(page, editor)
        page.keyboard.press("Meta+A" if page.evaluate("navigator.platform.includes('Mac')") else "Control+A")
        modifier = "Meta" if page.evaluate("navigator.platform.includes('Mac')") else "Control"
        page.evaluate("""navigator.clipboard.write([new ClipboardItem({
          'text/plain': new Blob(['cirok baș'], {type:'text/plain'}),
          'text/html': new Blob(['<b>cirok</b> <i>baș</i>'], {type:'text/html'})
        })])""")
        page.keyboard.press(modifier + "+v")
        assert editor.inner_text() == "cirok baș"
        assert not editor.locator("b,i").count()
        assert page.evaluate("localStorage.getItem('behele.kmr.text')") is None
        page.wait_for_function("document.querySelector('#announcement').textContent.includes('2 changes')")
        tab_to(page, fix)
        page.keyboard.press("Enter")
        modal.wait_for()
        assert editor.inner_text() == "cirok baș"
        assert page.evaluate("navigator.clipboard.readText()") == "cirok baș"
        tab_to(page, modal.get_by_role("button", name="Show in text. cirok becomes çîrok"))
        page.keyboard.press("Enter")
        page.wait_for_function("[...CSS.highlights.get('reviewed') ?? []][0]?.toString() === 'cirok'")
        first = modal.get_by_role("checkbox", name="Accept. cirok becomes çîrok")
        assert first.is_checked()
        tab_to(page, first)
        page.keyboard.press("Space")
        assert not first.is_checked()
        for close in ("button", "escape"):
            if close == "button":
                page.locator("#review-close").click()
            else:
                page.keyboard.press("Escape")
            modal.wait_for(state="hidden")
            fix.click()
            assert not first.is_checked()
        tab_to(page, modal.get_by_role("button", name="Apply changes and copy"))
        page.keyboard.press("Enter")
        modal.wait_for(state="hidden")
        page.wait_for_function("async () => await navigator.clipboard.readText() === 'cirok baş'")
        assert editor.inner_text() == "cirok baş"
        tab_to(page, page.get_by_role("button", name="Undo"))
        page.keyboard.press("Enter")
        assert editor.inner_text() == "cirok baș"
        tab_to(page, fix)
        page.keyboard.press("Enter")
        modal.wait_for()
        page.keyboard.press("Escape")
        modal.wait_for(state="hidden")
        assert fix.evaluate("node => document.activeElement === node")
        assert page.evaluate("navigator.clipboard.readText()") == "cirok baş"
        page.keyboard.press("Enter")
        modal.wait_for()
        tab_to(page, modal.get_by_role("button", name="Copy editor text"))
        page.keyboard.press("Enter")
        modal.wait_for(state="hidden")
        page.wait_for_function("async () => await navigator.clipboard.readText() === 'cirok baș'")
        assert editor.inner_text() == "cirok baș"

        specimen = page.locator(".specimen").first
        tab_to(page, specimen)
        name = specimen.get_attribute("aria-label")
        assert "→" in name and specimen.locator(".wrong").is_visible()
        page.keyboard.press("Enter")
        assert specimen.get_attribute("aria-pressed") == "true"
        assert specimen.locator(".correct").is_visible()
        page.keyboard.press("Enter")
        assert specimen.locator(".wrong").is_visible() and specimen.get_attribute("aria-label") == name
        specimen.hover()
        assert specimen.locator(".wrong").is_visible()
        page.locator("#notes").uncheck()
        assert "bow" not in page.locator('[data-kind="join"]').inner_text()
        page.locator("#notes").check()
        assert "bow" in page.locator('[data-kind="join"]').inner_text()

        page.evaluate("location.hash = 'ckb'")
        page.wait_for_function("document.querySelector('#editor').lang === 'ckb'")
        assert editor.inner_text() == "old Sorani draft"
        assert page.evaluate("storage('ckb.text') === null")
        page.evaluate("location.hash = 'kmr'")
        page.wait_for_function("document.querySelector('#editor').lang === 'kmr'")
        assert editor.inner_text() == "cirok baș"
        page.reload()
        assert editor.inner_text() != "cirok baș"
        page.wait_for_function("!document.querySelector('#fix').disabled")
        rules = json.loads((root / "rules/kmr.json").read_text(encoding="utf-8"))
        marked = next(word for word, replacement in rules["wrong"].items() if not replacement)
        editor.fill(marked)
        fix.click()
        modal.get_by_text("Check this yourself").wait_for()
        assert modal.get_by_role("checkbox").count() == 0
        page.keyboard.press("Escape")
        grouped_review(page, root)
        large_paste(page, modifier)
        assert not errors, errors
        print("Keyboard review, selective copy, original copy, Undo, Escape, draft privacy and specimen checks passed.")

    finally:
        browser.close()

    browser = launch()
    try:
        touch = browser.new_page(viewport={"width": 360, "height": 800}, has_touch=True, is_mobile=True,
                                 reduced_motion="reduce", permissions=["clipboard-read", "clipboard-write"])
        errors = []
        touch.on("pageerror", lambda error: errors.append(str(error)))
        touch.on("console", lambda entry: errors.append(entry.text) if entry.type == "error" else None)
        touch.goto(url + "#ckb")
        touch.wait_for_function("!document.querySelector('#fix').disabled")
        touch.locator("#editor").fill("کهس")
        touch.locator("#fix").tap()
        touch.get_by_role("dialog").get_by_role("button", name="شوێن لە دەق. کهس دەبێتە کەس").tap()
        touch.wait_for_function("[...CSS.highlights.get('reviewed') ?? []][0]?.toString() === 'کهس'")
        touch.locator("#copy-corrected").tap()
        touch.wait_for_function("async () => await navigator.clipboard.readText() === 'کەس'")
        assert touch.locator("#editor").inner_text() == "کەس"
        assert not errors, errors
        print("Phone touch review and clipboard passed.")
    finally:
        browser.close()


def grouped_review(page, root):
    editor, rows = page.locator("#editor"), page.locator("#review-list li")
    fix = page.locator("#fix")

    def inspect(text, length):
        editor.fill(text)
        fix.click()
        page.wait_for_function("length => document.querySelectorAll('#review-list li').length === length", arg=length)

    inspect("baș di cive pêk te bi kurdi baș vi rengî", 5)
    assert [row.locator(".review-form").all_text_contents() for row in rows.all()] == [
        ["baș", "baş"], ["di cive", "dicive"], ["pêk te", "pêk tê"], ["bi kurdi", "bi kurdî"], ["vi rengî", "vî rengî"],
    ]
    assert rows.nth(0).locator("u").all_text_contents() == ["ș", "ş"]
    assert rows.nth(0).locator("u").first.evaluate("node => getComputedStyle(node).fontWeight") == "700"
    assert rows.nth(2).locator(".review-context").all_text_contents() == ["pêk ", "pêk "]
    assert rows.nth(4).locator(".review-context").all_text_contents() == [" rengî", " rengî"]
    checkbox = rows.nth(0).get_by_role("checkbox", name="Accept. baș becomes baş. Letter code. 2 times")
    assert checkbox.is_checked()
    assert rows.nth(0).locator(".review-detail").inner_text() == "Letter code · 2 times"
    repeated = rows.first
    repeated.locator("summary").click()
    repeated.locator("details input").uncheck()
    assert repeated.locator("summary").inner_text() == "1 of 2 selected"
    assert checkbox.evaluate("node => node.indeterminate")
    checkbox.check()
    assert repeated.locator("summary").inner_text() == "2 of 2 selected"
    repeated.locator("details input").uncheck()
    repeated.get_by_role("button").click()
    repeated.get_by_role("button").click()
    assert repeated.locator("details input").is_checked()
    page.locator("#copy-corrected").click()
    page.wait_for_function("editor.innerText === 'baș dicive pêk tê bi kurdî baş vî rengî'")

    rule_file = root / "rules/kmr.json"
    rules = json.loads(rule_file.read_text(encoding="utf-8"))
    words = [word for word, replacement in rules["wrong"].items() if replacement and word.isalpha()][:250]
    inspect("\n".join(words), 24)
    assert page.evaluate("analysis.rowCount") >= 200
    started = page.evaluate("performance.now()")
    page.locator("#review-next").click()
    page.wait_for_function("document.querySelector('#review-page').textContent.startsWith('2 /')")
    print(f"{page.evaluate('analysis.rowCount')} grouped rows, next page in {page.evaluate('performance.now()') - started:.0f} ms.")
    page.keyboard.press("Escape")

    page.evaluate("location.hash = 'ckb'")
    page.wait_for_function("document.querySelector('#editor').lang === 'ckb' && !document.querySelector('#fix').disabled")
    unchanged = "ئهم " * 14
    inspect(unchanged + "ئهمڕۆکه ده چم", 3)
    first = rows.first
    assert first.locator(".review-form").all_text_contents() == ["ئهم", "ئەم"]
    assert first.locator(".review-detail").inner_text() == "14 times"
    jump = first.get_by_role("button")
    for ordinal, offset in ((1, 0), (2, 4)):
        jump.click()
        page.wait_for_function("offset => [...CSS.highlights.get('reviewed') ?? []][0]?.startOffset === offset", arg=offset)
        assert f"Occurrence {ordinal} of 14" in first.locator(".review-detail").inner_text()
    second = rows.nth(1)
    assert second.locator(".review-form").all_text_contents() == ["ئهمڕۆکه", "ئەمڕۆکە"]
    assert second.locator("u").all_text_contents() == ["ه", "ه", "ە", "ە"]
    assert second.get_by_role("checkbox").count() == 1
    assert rows.nth(2).locator(".review-form").all_text_contents() == ["ده چم", "دەچم"]
    first.get_by_role("checkbox").uncheck()
    page.locator("#copy-corrected").click()
    page.wait_for_function("async text => await navigator.clipboard.readText() === text", arg=unchanged + "ئەمڕۆکە دەچم")
    assert editor.inner_text() == unchanged + "ئەمڕۆکە دەچم"
    page.evaluate("location.hash = 'kmr'")
    page.wait_for_function("document.querySelector('#editor').lang === 'kmr' && !document.querySelector('#fix').disabled")
    print("Whole words, changed letters, both neighbor contexts and grouped checkbox navigation passed.")


def large_paste(page, modifier):
    page.evaluate("""async () => {
      const draft = 'cirok baș '.repeat(22223).slice(0, 200000);
      await navigator.clipboard.writeText(draft);
      window.tasks = [];
      new PerformanceObserver(list => tasks.push(...list.getEntries().map(e => [e.startTime, e.duration])))
        .observe({type:'longtask'});
      window.pasteStart = performance.now();
    }""")
    editor = page.locator("#editor")
    editor.focus()
    page.keyboard.press(modifier + "+a")
    page.keyboard.press(modifier + "+v")
    assert len(editor.inner_text()) == 200000
    page.wait_for_function("analysis?.text.length === 200000")
    page.keyboard.press("End")
    page.evaluate("window.typeStart = performance.now()")
    page.keyboard.insert_text("!")
    assert len(editor.inner_text()) == 200001
    page.wait_for_function("analysis?.text.length === 200001")
    page.evaluate("window.reviewStart = performance.now()")
    page.locator("#fix").click()
    page.wait_for_function("document.querySelectorAll('#review-list li').length >= 2")
    assert 2 <= page.locator("#review-list li").count() <= 4
    assert page.locator("#review-pages").is_hidden()
    timing = page.evaluate("""() => ({
      paste: Math.max(0, ...tasks.filter(([t]) => t >= pasteStart && t < typeStart).map(([,d]) => d)),
      typing: Math.max(0, ...tasks.filter(([t]) => t >= typeStart && t < reviewStart).map(([,d]) => d)),
      review: Math.max(0, ...tasks.filter(([t]) => t >= reviewStart).map(([,d]) => d)),
      worker: Boolean(worker)
    })""")
    assert timing["worker"], "This performance run must use the background worker"
    print(f"200,000 characters: longest paste task {timing['paste']} ms, typing {timing['typing']} ms, review {timing['review']} ms.")
    page.keyboard.press("Escape")


def scrubber_check(page):
    section = page.locator(".scrubber")
    clip, right = page.evaluate("() => [ink.style.clipPath, Math.floor(edges()[+slider.value]) - 2]")
    assert clip and right > 0
    partial = Image.open(io.BytesIO(section.screenshot())).convert("RGB")
    try:
        page.evaluate("ink.style.clipPath = 'none'")
        full = Image.open(io.BytesIO(section.screenshot())).convert("RGB")
    finally:
        page.evaluate("clip => ink.style.clipPath = clip", clip)
    # Clipped and unclipped text can differ by one RGB level at antialiased edges.
    diff = ImageChops.difference(partial, full).point(lambda level: 0 if level <= 1 else level)
    assert diff.getbbox(), "The last letter should stay pale"
    assert not diff.crop((0, 0, right, diff.height)).getbbox(), "Revealed letters are clipped"


def short_review(launch, url, directory):
    browser = launch()
    try:
        page = browser.new_page(has_touch=True, reduced_motion="reduce")
        for width, height in ((568, 320), (320, 568)):
            page.set_viewport_size({"width": width, "height": height})
            for lang, text in (("ckb", "بەلام راست بێ\u200cلایەن"), ("kmr", "cirok baș di cive")):
                page.goto(f"{url}#{lang}")
                page.locator("#editor").fill(text)
                page.locator("#fix").tap()
                rows = page.locator("#review-list li")
                rows.last.wait_for()
                copy = page.locator("#copy-corrected")
                assert copy.is_enabled()
                if lang == "ckb":
                    row = rows.last
                    note = "جیاکەرەوەی نادیار (ZWNJ) لە دوای «ێ» بسڕەوە."
                    assert note in row.inner_text()
                    assert note in row.get_by_role("checkbox").get_attribute("aria-label")
                last = rows.last.get_by_role("checkbox")
                last.focus()
                assert last.evaluate("node => node.getBoundingClientRect().bottom <= innerHeight")
                if directory is not None:
                    directory.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=directory / f"{width}x{height}-{lang}-review.png")
                page.evaluate("""() => {
                  Object.defineProperty(visualViewport, 'height', {value: innerHeight - 150, configurable: true});
                  viewport();
                }""")
                last.focus()
                last.evaluate("node => node.scrollIntoView({block:'nearest'})")
                assert last.evaluate("node => node.getBoundingClientRect().bottom <= visualViewport.height + 1")
                if directory is not None:
                    page.screenshot(path=directory / f"{width}x{height}-{lang}-keyboard.png")
                page.evaluate("list.hidden = true; copyReady()")
                assert copy.is_disabled()
                page.evaluate("list.hidden = false; copyReady()")
                assert copy.is_enabled()
                page.evaluate("delete visualViewport.height; viewport(); review.close()")
        print("Both review interfaces passed at two short sizes and with a simulated keyboard.")
    finally:
        browser.close()


def screenshots(launch, url, directory):
    if directory is None:
        return
    directory.mkdir(parents=True, exist_ok=True)
    for width, height in ((360, 800), (768, 900), (1440, 900)):
        browser = launch()
        try:
            page = browser.new_page(reduced_motion="reduce")
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda entry: errors.append(entry.text) if entry.type == "error" else None)
            page.add_init_script("""const ui = new URLSearchParams(location.search).get('ui');
              localStorage.setItem('behele.english', String(ui === 'en'));""")
            page.set_viewport_size({"width": width, "height": height})
            for theme in ("light", "dark"):
                page.emulate_media(color_scheme=theme)
                images = []
                for lang in LANGS:
                    for ui in (lang, "en"):
                        name = f"{width}-{theme}-{lang}-{ui}"
                        page.goto(f"{url}?ui={ui}&screen={name}#{lang}", wait_until="domcontentloaded")
                        page.wait_for_function("document.querySelector('#count span')?.textContent > 0")
                        assert page.locator("html").get_attribute("lang") == ui
                        assert page.locator("html").get_attribute("dir") == LANGS.get(ui, "ltr")
                        if ui == "en":
                            name_in_script = "بێهەڵە" if lang == "ckb" else "Bêhele"
                            assert page.title() == f"Kurdish proofreading font | {name_in_script}"
                        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
                        assert any(color == "red" for color, _ in lines(page.locator("#editor").screenshot()))
                        if (width, theme, lang, ui) == (360, "dark", "kmr", "kmr"):
                            scrubber_check(page)
                        png = page.screenshot(path=directory / f"{name}.png", full_page=True)
                        images.append(ImageOps.contain(Image.open(io.BytesIO(png)).convert("RGB"), (385, 1850)))
                        save_review = width in (360, 1440) and theme == "light"
                        if save_review or width >= 1050:
                            page.locator("#fix").click()
                            page.locator("#review-list li").first.wait_for()
                            panel = page.locator("#review").bounding_box()
                            editor = page.locator("#editor").bounding_box()
                            if width >= 1050:
                                assert editor["x"] + editor["width"] <= panel["x"] or panel["x"] + panel["width"] <= editor["x"]
                            if width == 360:
                                assert abs(panel["y"] + panel["height"] - height) <= 1
                            if save_review:
                                page.screenshot(path=directory / f"{name}-review.png")
                contact = Image.new("RGB", (sum(im.width + 8 for im in images), max(im.height for im in images)), "#888")
                x = 0
                for im in images:
                    contact.paste(im, (x, 0))
                    x += im.width + 8
                contact.save(directory / f"contact-{width}-{theme}.png")
            assert not errors, errors
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--chromium", type=Path, help="optional Chromium headless-shell executable")
    parser.add_argument("--chrome-arg", action="append", default=[], help="extra Chrome launch argument")
    parser.add_argument("--screenshots", type=Path, help="save full page and review screenshots")
    args = parser.parse_args()
    docs = args.root.resolve() / "docs"
    missing = [name for name in ("rules-ckb.js", "rules-kmr.js",
               *(f"Behele{family}{suffix}-Regular.woff2" for family in ("Sorani", "Kurmanji")
                 for suffix in ("", "Notes"))) if not (docs / name).is_file()]
    if missing:
        print("Pending demo assets:", ", ".join(missing))
        return 2
    failures = 0
    with sync_playwright() as playwright:
        launch = (partial(playwright.chromium.launch, executable_path=args.chromium,
                          args=["--single-process", "--disable-gpu"]) if args.chromium
                  else partial(playwright.chromium.launch, channel="chrome", args=args.chrome_arg))
        browser = launch()
        page = browser.new_page(viewport={"width": 360, "height": 900}, reduced_motion="reduce")
        network, errors = [], []
        page.on("request", lambda request: network.append(request.url)
                if request.url.startswith(("https:", "http:")) else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((docs / "index.html").as_uri())
        metadata_check(page, docs)
        editor = page.locator("#editor")
        for lang, direction in LANGS.items():
            page.locator("#pick-" + lang).click()
            page.locator(f"#editor[lang={lang}]").wait_for()
            assert editor.get_attribute("dir") == direction
            assert page.locator("html").get_attribute("lang") == lang
            assert page.locator("html").get_attribute("dir") == direction
            assert page.title().startswith("بێهەڵە | فۆنتی ڕێنووس" if lang == "ckb" else "Bêhele | Fonta rastnivîsê")
            assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
            page.locator("#sample").click()
            sample = editor.inner_text()
            assert sample, f"{lang}: missing a marked sample"
            texts = [sample, sample + "\n" + sample, sample.replace(" ", "  ", 1),
                     *page.locator("#specimens .wrong").all_text_contents(), *samples(args.root, lang)]
            for notes in (False, True):
                page.locator("#notes").set_checked(notes)
                bad, marked = compare(page, texts, lang)
                failures += bad
                if not marked:
                    print(f"{lang}: no visible proof lines detected")
                    failures += 1
                print(f"{lang} {'Notes' if notes else 'plain'}: {bad}/{len(texts)} mismatches, {marked} marked")
            example_checks(page, lang)
            edited_word = page.locator("#specimens .wrong").first.text_content() or sample
            if not edit_check(page, edited_word, lang):
                print(f"{lang}: stale proof line after Backspace")
                failures += 1
            labels = page.evaluate("""lang => Object.values(copy[lang]).flatMap(value =>
              typeof value === "function" ? value(3, 2) : value)""", lang)
            for text in labels:
                fresh(page, text, lang)
                if lines(page.locator("#comparison").screenshot()):
                    print(f"{lang}: interface copy has a mark: {text!r}")
                    failures += 1
                page.locator("#comparison").evaluate("node => node.remove()")
            page.locator("#sample").click()
            page.locator("#fix").press("Enter")
            assert editor.inner_text() == sample
            page.locator("#copy-corrected").press("Enter")
            page.wait_for_function("sample => document.querySelector('#editor').innerText !== sample", arg=sample)
            assert editor.inner_text() != sample, f"{lang}: sample had no usable corrections"
            page.locator("#undo").click()
            assert editor.inner_text() == sample
            page.locator("#clear").click()
            assert editor.inner_text() == ""
            page.locator("#undo").click()
            assert editor.inner_text() == sample
        page.locator("#english").click()
        assert page.locator("html").get_attribute("lang") == "en"
        assert page.locator("html").get_attribute("dir") == "ltr"
        assert page.title() == "Kurdish proofreading font | Bêhele"
        assert editor.get_attribute("lang") == "kmr"
        assert page.get_by_role("button", name="Review changes").is_visible()
        assert not network, network
        assert not errors, errors
        engine = "Chromium headless shell" if args.chromium else "Chrome"
        print(f"{engine} {browser.version}. Offline controls passed. {failures} visual failures.")
        browser.close()
        with web_server(docs) as url:
            for lang in LANGS:
                for notes in (False, True):
                    for mode in ("normal", "slow", "blocked"):
                        cold_load(launch, url, lang, notes, mode)
            switch_fonts(launch, url)
            review_checks(launch, url, args.root)
            short_review(launch, url, args.screenshots)
            screenshots(launch, url, args.screenshots)
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
