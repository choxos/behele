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
from threading import Thread

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
LANGS = {"ckb": "rtl", "kmr": "ltr"}
FAMILIES = {"ckb": "Sorani", "kmr": "Kurmanji"}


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


def wait_for_red(page, cdp, family):
    page.wait_for_function("family => [...document.fonts].some(f => f.family === family && f.status === 'loaded')",
                           arg=family, timeout=30000)
    path = f"Behele{family}-Regular.woff2"
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    result = painted_lines(page, cdp)
    assert any(color == "red" for color, _ in result), f"{family}: no painted red underline after font load"
    delay = page.evaluate("""path => performance.now() - performance.getEntriesByType('resource')
      .find(entry => entry.name.endsWith(path)).responseEnd""", path)
    assert delay <= 1000, f"{family}: screenshot taken {delay:.0f} ms after font transfer"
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
            page.route(f"**/Behele{family}-Regular.woff2", pending.append)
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
            wait_for_red(page, cdp, family)
            if family == "Kurmanji":
                assert page.evaluate("""() => {
                  const editor = document.querySelector('#editor'), s = getSelection();
                  return document.activeElement === editor && s.anchorNode === editor.firstChild &&
                    s.focusNode === editor.firstChild && s.anchorOffset === 7 && s.focusOffset === 2;
                }"""), "Changing the font moved the selection or focus"
        print("Font switches passed, including a focused backward selection.")
    finally:
        browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--chromium", type=Path, help="optional Chromium headless-shell executable")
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
                  else partial(playwright.chromium.launch, channel="chrome"))
        browser = launch()
        page = browser.new_page(viewport={"width": 360, "height": 900}, reduced_motion="reduce")
        network, errors = [], []
        page.on("request", lambda request: network.append(request.url)
                if request.url.startswith(("https:", "http:")) else None)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((docs / "index.html").as_uri())
        editor = page.locator("#editor")
        for lang, direction in LANGS.items():
            page.locator("#pick-" + lang).click()
            page.locator(f"#editor[lang={lang}]").wait_for()
            assert editor.get_attribute("dir") == direction
            assert page.locator("html").get_attribute("lang") == lang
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
            edited_word = page.locator("#specimens .wrong").first.text_content() or sample
            if not edit_check(page, edited_word, lang):
                print(f"{lang}: stale proof line after Backspace")
                failures += 1
            labels = page.evaluate("""lang => Object.values(copy[lang]).flatMap(value =>
              typeof value === "function" ? value("3") : value)""", lang)
            for text in labels:
                fresh(page, text, lang)
                if lines(page.locator("#comparison").screenshot()):
                    print(f"{lang}: interface copy has a mark: {text!r}")
                    failures += 1
                page.locator("#comparison").evaluate("node => node.remove()")
            page.locator("#sample").click()
            page.locator("#fix").press("Enter")
            assert editor.inner_text() != sample, f"{lang}: sample had no usable corrections"
            page.locator("#undo").click()
            assert editor.inner_text() == sample
            page.locator("#clear").click()
            assert editor.inner_text() == ""
            page.locator("#undo").click()
            assert editor.inner_text() == sample
        page.locator("#english").click()
        assert page.locator("html").get_attribute("lang") == "en"
        assert editor.get_attribute("lang") == "kmr"
        assert page.get_by_role("button", name="Fix and copy").is_visible()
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
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
