"""Compare CoreText layout and COLR drawing with HarfBuzz on macOS.

Compile test/mac_engines.swift with swiftc and pass that executable here.
"""
import argparse
import json
import subprocess
import unicodedata
from pathlib import Path

from test_rules import CASES, FAMILIES, HERE, LINES, MARKS, PROOF_GLYPHS, SOURCE, load, product, shape


def samples(fixtures, lang, font):
    cases = json.loads((fixtures / f"cases_{lang}.json").read_text(encoding="utf-8"))
    groups = {False: [], True: []}
    for case in cases:
        marked = any(ch in case for ch in "[{")
        text = case.translate(str.maketrans("", "", "[]{}"))
        hb_marked = any(name.startswith(LINES) for name, *_ in shape(font, text, lang, lang))
        if marked == hb_marked and text not in groups[marked]:
            groups[marked].append(text)
    if any(len(group) < 30 for group in groups.values()):
        raise ValueError(f"{lang}: need 30 distinct marked and 30 distinct clean fixtures")
    # Spread the sample across each fixture group.
    return [group[i * len(group) // 30] for group in groups.values() for i in range(30)]


def hb_marks(font, text, lang):
    x = y = 0
    for name, _, dx, dy, ox, oy in shape(font, text, lang, lang):
        if name.startswith(MARKS):
            yield name, x + ox, y + oy
        x += dx
        y += dy


def check(text, lang, font, current, original):
    expected = sorted(hb_marks(font, text, lang))
    glyphs = current["glyphs"]
    scale = font.face.upem / 48
    # Engines can assign opposite source offsets to the same ligature.
    actual = sorted((g["name"], round(g["x"] * scale), round(g["y"] * scale))
                    for g in glyphs if g["name"].startswith(MARKS))
    if actual != expected:
        yield f"marks CoreText {actual}, HarfBuzz {expected}"
    if any(g["advance"] for g in glyphs if g["name"].startswith(PROOF_GLYPHS)):
        yield "a proof glyph advances in CoreText"
    base = [g for g in glyphs if not g["name"].startswith(PROOF_GLYPHS)]
    if base != original["glyphs"] or current["width"] != original["width"]:
        yield f"CoreText base glyphs, positions or line width changed ({original['width']} to {current['width']})"
    for prefix, pixels in zip(MARKS, current["colors"]):
        if bool(pixels) != any(g["name"].startswith(prefix) for g in glyphs):
            yield f"CoreText color pixels disagree with {prefix} glyphs"


def composition_checks(executable, directory):
    """Exercise code points CoreText used to send to fallback fonts."""
    probes = ["bas\u0326", "pe\u0302k te", "ḧeşir"]
    texts = [form for text in probes for form in (text, unicodedata.normalize("NFC", text))]
    paths = [directory / f"{product('kmr', notes)}.ttf" for notes in (False, True)]
    inputs = [{"path": str(path.resolve()), "lang": "kmr", "texts": texts} for path in paths]
    process = subprocess.run([str(executable.resolve())], input=json.dumps(inputs),
                             capture_output=True, text=True, check=True)
    failures = 0
    for path, outputs in zip(paths, json.loads(process.stdout), strict=True):
        font = load(path)
        for text, actual, composed in zip(probes, outputs[::2], outputs[1::2], strict=True):
            glyphs = actual["glyphs"]
            expected = sorted(hb_marks(font, text, "kmr"))
            scale = font.face.upem / 48
            actual_marks = sorted((g["name"], round(g["x"] * scale), round(g["y"] * scale))
                                  for g in glyphs if g["name"].startswith(MARKS))
            def positions(layout):
                return [{k: v for k, v in g.items() if k != "index"} for g in layout["glyphs"]]

            has_expected_marks = bool(expected) == (text != "ḧeşir")
            good = (has_expected_marks and actual_marks == expected and
                    positions(actual) == positions(composed) and actual["width"] == composed["width"])
            print(f"{path.stem} {text!r}: {'pass' if good else 'FAIL'} "
                  f"CoreText {actual_marks}, HarfBuzz {expected}")
            failures += not good
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--fonts", type=Path, default=HERE / "fonts")
    parser.add_argument("--fixtures", type=Path, default=HERE / "test")
    parser.add_argument("--probes", type=Path, help="JSON mapping language to extra strings")
    parser.add_argument("--seed-fonts", type=Path, help="also run the synthetic test_rules cases")
    args = parser.parse_args()
    probes = json.loads(args.probes.read_text(encoding="utf-8")) if args.probes else {}
    batches = []
    for directory in filter(None, (args.fonts, args.seed_fonts)):
        for lang in FAMILIES:
            if directory == args.seed_fonts:
                texts = [case.translate(str.maketrans("", "", "[]{}")) for case in CASES[lang]]
                families = (lang,)
            else:
                plain = directory / f"{product(lang)}.ttf"
                texts = samples(args.fixtures, lang, load(plain)) + probes.get(lang, [])
                families = FAMILIES
            for family_lang in families:
                paths = [SOURCE, *(directory / f"{product(family_lang, n)}.ttf" for n in (False, True))]
                batches.extend({"path": str(path.resolve()), "lang": lang, "texts": texts}
                               for path in paths)
    if args.seed_fonts:
        for tag in ("ro", "mo"):
            paths = [SOURCE, *(args.seed_fonts / f"{product('kmr', n)}.ttf" for n in (False, True))]
            batches.extend({"path": str(path.resolve()), "lang": tag, "texts": ["Ev ş ș ţ ț"]}
                           for path in paths)
    process = subprocess.run([str(args.executable.resolve())], input=json.dumps(batches),
                             capture_output=True, text=True, check=True)
    shapes = json.loads(process.stdout)
    failures = 0
    for group in range(0, len(batches), 3):
        for index in (group + 1, group + 2):
            batch = batches[index]
            font = load(Path(batch["path"]))
            bad = 0
            for text, current, original in zip(batch["texts"], shapes[index], shapes[group], strict=True):
                problems = list(check(text, batch["lang"], font, current, original))
                if problems:
                    print(f"{Path(batch['path']).stem} {text!r} | {'; '.join(problems)}")
                    bad += 1
            failures += bad
            path = Path(batch["path"])
            print(f"{path.parent.name}/{path.stem} ({batch['lang']}): "
                  f"{len(batch['texts']) - bad}/{len(batch['texts'])} agree")
    failures += composition_checks(args.executable, args.fonts)
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
