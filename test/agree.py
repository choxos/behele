"""Compare original HarfBuzz proof marks with fixer spans and verify the edits."""
import argparse
import json
import random
import subprocess
import unicodedata
from collections import defaultdict
from pathlib import Path

import uharfbuzz as hb

ROOT = Path(__file__).resolve().parent.parent
FAMILIES = {"ckb": "Sorani", "kmr": "Kurmanji"}
NODE = """
const fs = require("node:fs");
const make = require("./docs/fix.js");
const { inspect } = require("./test/fix_cases.js");
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const results = {};
for (const [lang, {rules, texts}] of Object.entries(payload)) {
  const fix = make(rules, lang);
  results[lang] = texts.map(text => inspect(fix, text));
}
process.stdout.write(JSON.stringify(results));
"""


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def heldout(path, count):
    data = read_json(path)
    sentences = data if isinstance(data, list) else [s for group in data.values() for s in group]
    return random.Random(7).sample(sentences, min(count, len(sentences)))


def rule_texts(rules):
    yield from rules.get("codes", {})
    yield from (src for src, _ in rules.get("code_seqs", []))
    for char, spec in rules.get("code_finals", {}).items():
        yield "ئێم" + char
        yield from spec.get("not_words", [])
        yield from ("ب" + previous + char for previous in spec.get("not_after", []))
    for char, spec in rules.get("code_mids", {}).items():
        for before, after in spec["contexts"]:
            left = "".join(position[0] for position in before if position != "^")
            right = "".join(position[0] for position in after)
            yield left + char + right
        yield from spec.get("not_words", [])
    yield from rules.get("wrong", {})
    for side, neighbor, word, _ in rules.get("near", []):
        yield f"{neighbor} {word}" if side == "before" else f"{word} {neighbor}"
    for word, neighbors in rules.get("join_next", {}).items():
        yield from (f"{word} {neighbor}" for neighbor in neighbors)
    for word, neighbors in rules.get("join_prev", {}).items():
        yield from (f"{neighbor} {word}" for neighbor in neighbors)


def visible(char):
    return not unicodedata.category(char).startswith("M") and unicodedata.category(char) != "Cf"


class Font:
    def __init__(self, path, lang):
        self.font = hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))
        self.lang = lang
        self.colors = {}

    def marks(self, text):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.language = self.lang
        buf.script, buf.direction = ("Arab", "rtl") if self.lang == "ckb" else ("Latn", "ltr")
        hb.shape(self.font, buf)
        clusters = defaultdict(set)
        for item in buf.glyph_infos:
            gid = item.codepoint
            if gid not in self.colors:
                name = self.font.glyph_to_string(gid)
                self.colors[gid] = ("red" if name.startswith("proofline.") else
                                    "blue" if name.startswith("codeline.") else None)
            colors = clusters[item.cluster]
            if self.colors[gid]:
                colors.add(self.colors[gid])
        starts = sorted(clusters)
        return {(i, color) for a, b in zip(starts, starts[1:] + [len(text)])
                for color in clusters[a] for i in range(a, b) if visible(text[i])}


def check(text, result, marks):
    # JS string offsets use UTF-16, HarfBuzz add_str uses Unicode code points.
    offsets = {0: 0}
    offset = 0
    for i, char in enumerate(text, 1):
        offset += 1 + (ord(char) > 0xFFFF)
        offsets[offset] = i
    traced = set()
    edits = {}
    left = 0
    for event in result["events"]:
        a, b = (offsets[event[key]] for key in ("markStart", "markEnd"))
        start, end = (offsets[event[key]] for key in ("start", "end"))
        color, replacement = event["color"], event["replacement"]
        traced.update((i, color) for i in range(a, b) if visible(text[i]))
        if replacement is None:
            left += 1
            continue
        if text[start:end] == replacement:
            yield f"counted unchanged edit at {start}:{end}"
        if start < a or end > b:
            allowed = (color == "red" and (end == a or start == b)
                       and text[start:end] == " " and replacement == "")
            allowed |= (color == "red" and (
                (start, end) == (a - 1, b) and text[start] == " "
                or (start, end) == (a, b + 1) and text[b] == " "))
            allowed |= (color == "blue" and start == a and
                        all(not visible(char) for char in text[b:end]))
            if not allowed:
                yield f"edit outside mark at {start}:{end}"
        edits[start, end] = replacement
    if traced != marks:
        yield f"font only {sorted(marks - traced)}, fixer only {sorted(traced - marks)}"
    from_ = 0
    parts = []
    for (start, end), replacement in sorted(edits.items()):
        if start < from_:
            yield f"overlapping edit at {start}:{end}"
        parts.extend((text[from_:start], replacement))
        from_ = end
    if "".join(parts) + text[from_:] != result["text"]:
        yield "output disagrees with span edits"
    if (result["fixed"], result["left"]) != (len(edits), left):
        yield "counts disagree with span edits"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("languages", nargs="*", metavar="ckb|kmr")
    parser.add_argument("--root", type=Path, default=ROOT, help="directory with rules, data and fonts")
    parser.add_argument("--sample", type=int, default=4000, help="held-out sentences per language")
    args = parser.parse_args()
    if set(args.languages) - FAMILIES.keys():
        parser.error("languages must be ckb or kmr")
    payload, suites, fonts, pending = {}, {}, {}, {}
    for lang in args.languages or FAMILIES:
        rule_file = args.root / "rules" / f"{lang}.json"
        font_file = args.root / "fonts" / f"Behele{FAMILIES[lang]}-Regular.ttf"
        heldout_file = args.root / "data" / f"heldout-{lang}.json"
        missing = [str(path) for path in (rule_file, font_file, heldout_file) if not path.is_file()]
        if missing:
            pending[lang] = missing
            print(f"{lang}: pending ({', '.join(missing)})")
        if not rule_file.is_file() or not font_file.is_file():
            continue
        rules = read_json(rule_file)
        keys = list(rule_texts(rules))
        if lang == "kmr":
            keys += [key[:1].upper() + key[1:] for key in keys] + [key.upper() for key in keys]
        suites[lang] = {
            "rules": list(dict.fromkeys(keys)),
            "held-out": heldout(heldout_file, args.sample) if heldout_file.is_file() else [],
        }
        texts = [text for group in suites[lang].values() for text in group]
        payload[lang] = {"rules": rules, "texts": texts}
        fonts[lang] = Font(font_file, lang)
    if not payload:
        return 2
    proc = subprocess.run(["node", "-e", NODE], input=json.dumps(payload, ensure_ascii=False),
                          capture_output=True, text=True, encoding="utf-8", check=True, cwd=ROOT)
    results = json.loads(proc.stdout)
    failures = 0
    for lang, groups in suites.items():
        answers = iter(results[lang])
        for suite, texts in groups.items():
            bad = marked = 0
            for text in texts:
                result = next(answers)
                marks = fonts[lang].marks(text)
                marked += bool(marks)
                problems = list(check(text, result, marks))
                if problems:
                    bad += 1
                    print(f"{lang} {suite} FAIL {text!r} -> {result['text']!r} | {'; '.join(problems)}")
            failures += bad
            print(f"{lang} {suite}: {bad} disagreements / {len(texts)} texts ({marked} with marks)")
    return 1 if failures else 2 if pending else 0


if __name__ == "__main__":
    raise SystemExit(main())
