#!/usr/bin/env python3
"""Check green corrections and exact parity between the plain and Notes fonts."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from test_rules import (
    CASES, OPTIONS, PROOF_GLYPHS, SOURCE, arguments, build, check, check_tables, load,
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
    },
    "kmr": {
        "ev Ev EV": "rrR", "şagj Şagj ŞAGJ": "xxX", "şar ŞAR": "êÊ",
        "fifli FIFLI": "aA", "bi çe mezin tir": "⌣⌣", "xas roj": "n",
        "roj XAS": "N", "jibo": "", "çavv": "", "xep XEP": "wW",
        "ab AB": "baBA", "azadı AZADI AZADİ": "î", "ivx IVX İVX ıvx": "îÎ", "evê": "", "şär": "ê", "ä": "",
    },
}


def written(shaping, rtl):
    notes = [
        (cluster, "⌣" if name.startswith("note.arc.") else chr(int(name.split(".")[2], 16)))
        for name, cluster, *_ in shaping if name.startswith("note.")
    ]
    if rtl:
        notes.reverse()
    return "".join(letter for _, letter in notes)


def texts(rules, lang):
    rows = set(rules.get("wrong", {}))
    rows.update(rules.get("codes", {}))
    for key in ("code_finals", "code_mids"):
        for char, spec in rules.get(key, {}).items():
            rows.add(char)
            rows.update(spec.get("not_words", []))
    rows.update(seq for seq, _ in rules.get("code_seqs", []))
    for side, neighbor, word, _ in rules.get("near", []):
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
    original = load(SOURCE)
    data = json.loads(rules.read_text(encoding="utf-8"))
    rows = texts(data, lang)
    errors = 0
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
    differences = 0
    for text in sorted(rows):
        base = shape(plain, text, lang)
        extra = shape(notes, text, lang)
        if without(extra, ("note.",)) != base or without(base, PROOF_GLYPHS) != shape(original, text, lang):
            differences += 1
            if differences <= 10:
                print(f"FAIL shaping parity {text!r}")
    print(f"{len(rows) - differences}/{len(rows)} rule texts have exact shaping parity")
    return errors + differences


def main():
    args = arguments()
    with TemporaryDirectory(prefix="behele-notes-") as tmp:
        directory = Path(tmp)
        errors = compare(args.lang, seed_file(args.lang, directory), directory, seed=True)
        errors += compare(args.lang, args.rules, args.fonts or directory, prebuilt=bool(args.fonts))
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
