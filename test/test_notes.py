#!/usr/bin/env python3
"""Check green corrections and exact parity between the plain and Notes fonts."""

import json
import sys
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from fontTools.ttLib import TTFont

from test_rules import (
    BO_CASES, CASES, OPTIONS, PROOF_GLYPHS, SOURCE, arguments, build, check, check_tables, load,
    product, seed_file, shape, without,
)

EXPECTED = {
    "ckb": {
        "بەد": "ز", "بَەد": "ز", "بَّەد": "ز", "جارڕع": "غ", "ده": "", "ئهم": "ە", "کهس": "ە", "دهکات": "ە", "ههر": "ە",
        "ههروهها": "ەە", "لهگهڵ": "ەە", "بهڵام": "ە", "مهم": "", "کههس": "ەە",
        "ئهمزه": "ێ", "گهوره تر": "ە⌣", "کَهَس": "ە", "کھس": "", "ئه‌مزه": "ێ",
        "ڵا بڵا لا بلا": "ەەەە", "بلآ بلأ بلإ بلٱ": "ەەەە", "بڵَا": "ە", "لأ": "م",
        "دە چم": "⌣", "ده چم": "⌣", "ده‌ چم": "⌣",
        "گه‌وره‌ تر": "⌣", "گه‌وره تر": "⌣", "ئه‌م ژه": "ێ", "گەورە تر": "⌣", "گوڵ بەس": "ش", "بەس گوڵ": "ش",
        "كورت": "د", "كتاب": "", "ه‌": "", "دە چمە": "", "ئەبەد": "",
        "میهمانهکان مههدیهکەت بهمیهمانهکان": "ەەەەە",
        "سالی ١٩٩٩ سالی 2024 سالی (۱۴۰۳) سالی هایفرۆن": "ڵڵڵ",
        "گوڵ بەس کوڕ. دەنگ بەس کوڕ.": "ش",
    },
    "kmr": {
        "ev Ev EV": "rrR", "şagj Şagj ŞAGJ": "xxX", "şar ŞAR": "êÊ",
        "fifli FIFLI": "aA", "bi çe mezin tir": "⌣⌣", "xas roj": "n",
        "roj XAS": "N", "jibo": "", "çavv": "", "xep XEP": "wW",
        "ab AB": "baBA", "azadı AZADI AZADİ": "î", "ivx IVX İVX ıvx": "îÎ", "evê": "", "şär": "ê", "ä": "",
        "ROJ sivarx. roj Sivarx. roj SIVARX. ROJ sivArx": "ê",
        "mezinx ROJ, mezinX roj, xalx ROJ, XALX roj": "êêÛ",
        "ROJ fi\u0302x ROJ FI\u0302x": "ê",
        "guzan Guzan GUZAN": "û",
    },
}


def written(shaping, rtl):
    notes = [
        "⌣" if name.startswith("note.arc.") else "".join(
            chr(int(code, 16)) for code in name.split(".")[2].split("+"))
        for name, *_ in shaping if name.startswith("note.")
    ]
    if rtl:
        notes.reverse()
    return "".join(notes)


def hint_bounds(path):
    with TTFont(path) as font:
        glyphs = font["glyf"]
        bounds = {}
        for name, layers in font["COLR"].ColorLayers.items():
            if name.startswith("note."):
                outlines = [glyphs[layer.name] for layer in layers if layer.colorID == 2]
                bounds[name] = (min(g.xMin for g in outlines), min(g.yMin for g in outlines),
                                max(g.xMax for g in outlines), max(g.yMax for g in outlines))
        return bounds


def positioned_hints(shaping, bounds):
    x, y, hints = 0, 0, []
    for name, _, advance_x, advance_y, offset_x, offset_y in shaping:
        if name in bounds:
            left, bottom, right, top = bounds[name]
            hints.append((x + offset_x + left, y + offset_y + bottom,
                          x + offset_x + right, y + offset_y + top))
        x, y = x + advance_x, y + advance_y
    return hints


def hint_gap(a, b):
    return max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3])


def texts(rules, lang):
    rows = set(rules.get("wrong", {}))
    regional = rules.get("regional", {})
    rows.update(regional.get("join", {}))
    rows.update(regional.get("foreign", []))
    rows.update(regional.get("keep_initial", []))
    rows.update(" ".join(filter(None, context)) for context in regional.get("keep_contexts", []))
    rows.update(rules.get("codes", {}))
    for key in ("code_finals", "code_mids"):
        for char, spec in rules.get(key, {}).items():
            rows.add(char)
            rows.update(spec.get("not_words", []))
            for stem, _, _ in spec.get("stems", []):
                rows.update((stem, stem.replace("ە", "ه")))
    rows.update(seq for seq, _ in rules.get("code_seqs", []))
    for side, neighbor, word, *_ in rules.get("near", []):
        rows.add(f"{neighbor} {word}" if side == "before" else f"{word} {neighbor}")
    for word, partners in rules.get("join_next", {}).items():
        rows.update(f"{word} {partner}" for partner in partners)
    for word, partners in rules.get("join_prev", {}).items():
        rows.update(f"{partner} {word}" for partner in partners)
    if lang == "kmr":
        rows.update(form for row in list(rows) for form in (row.title(), row.upper()))
    return rows


def compare(lang, rules, directory, seed=False, prebuilt=False):
    for notes in (False, True):
        if not prebuilt:
            build(lang, notes, rules, directory)
        path = directory / f"{product(lang, notes)}.ttf"
        check_tables(path)
        check_tables(path.with_suffix(".woff2"))
    plain, notes = (load(directory / f"{product(lang, flag)}.ttf") for flag in (False, True))
    bounds = hint_bounds(directory / f"{product(lang, True)}.ttf")
    original = load(SOURCE)
    data = json.loads(rules.read_text(encoding="utf-8"))
    rows = texts(data, lang)
    errors = 0
    if lang == "ckb" and data.get("regional", {}).get("terminal_be"):
        for case, want in BO_CASES:
            start = case.index("[")
            text = case.replace("[", "").replace("]", "")
            rows.add(text)
            got = written([row for row in shape(notes, text, lang) if start <= row[1] < start + 2], True)
            if got != want:
                errors += 1
                print(f"FAIL notes {text!r}: {got!r}, expected {want!r}")
    if data.get("initial_reh"):
        for text, want in {"روسیا ریال رادیۆ رۆما": "ڕڕڕڕ", "ر بەڕاستی ـرۆژ": "",
                           "رۆژههڵاتی": "ڕە", "شاه‌زادە بێ‌لایەن": ""}.items():
            got = written(shape(notes, text, lang), True)
            if got != want:
                errors += 1
                print(f"FAIL notes {text!r}: {got!r}, expected {want!r}")
    if data.get("regional"):
        for text, want in {"ده ست": "ە⌣", "حه سه ن": "ە⌣ە⌣", "آژوونە": "ئا", "اڵۆڕە": ""}.items():
            got = written(shape(notes, text, lang), True)
            if got != want:
                errors += 1
                print(f"FAIL notes {text!r}: {got!r}, expected {want!r}")
        with TTFont(SOURCE) as source:
            glyphs = source["glyf"]
            for text in ("انوسم", "اکەم", "ازانم"):
                run = shape(notes, text, lang)
                hints = positioned_hints(run, bounds)
                name, _, advance, _, offset, _ = without(run, PROOF_GLYPHS)[-1]
                right = sum(g[2] for g in run) - advance + offset + glyphs[name].xMax
                if written(run, True) != "ئە" or len(hints) != 1 or hints[0][2] > right:
                    errors += 1
                    print(f"FAIL joined hint {text!r}: expected one ئە inside the right edge")
    if seed:
        rows.update(EXPECTED[lang])
        for text, want in EXPECTED[lang].items():
            got = written(shape(notes, text, lang), lang == "ckb")
            if got != want:
                errors += 1
                print(f"FAIL notes {text!r}: {got!r}, expected {want!r}")
        errors += check(notes, original, lang, [
            *((case, None, {}) for case in CASES[lang]), *OPTIONS[lang],
        ])
    differences = collisions = 0
    for text in sorted(rows):
        base = shape(plain, text, lang)
        extra = shape(notes, text, lang)
        if without(extra, ("note.",)) != base or without(base, PROOF_GLYPHS) != shape(original, text, lang):
            differences += 1
            if differences <= 10:
                print(f"FAIL shaping parity {text!r}")
        hints = positioned_hints(extra, bounds)
        if any(hint_gap(a, b) < 40 for a, b in combinations(hints, 2)):
            collisions += 1
            if collisions <= 10:
                print(f"FAIL hint spacing {text!r}")
    print(f"{len(rows) - differences}/{len(rows)} rule texts have exact shaping parity")
    print(f"{len(rows) - collisions}/{len(rows)} rule texts have at least 40 units between hints")
    return errors + differences + collisions


def main():
    args = arguments()
    with TemporaryDirectory(prefix="behele-notes-") as tmp:
        directory = Path(tmp)
        errors = compare(args.lang, seed_file(args.lang, directory), directory, seed=True)
        errors += compare(args.lang, args.rules, args.fonts or directory, prebuilt=bool(args.fonts))
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
