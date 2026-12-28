#!/usr/bin/env python3
"""Check proofing colors and exact HarfBuzz shaping against Vazirmatn."""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import uharfbuzz as hb
from fontTools.ttLib import TTFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from build_font import FAMILIES, HERE, SOURCE, build, product

LINES = ("proofline.", "codeline.")
MARKS = (*LINES, "note.")
PROOF_GLYPHS = (*MARKS, "proof.hidden")

SEEDS = {
    "ckb": {
        "codes": {"ي": "ی", "ك": "ک", "ى": "ی"},
        "code_seqs": [["ه‌", "ە"]],
        "code_finals": {"ه": {"right": "ە", "not_after": ["ا", "ە"], "not_words": ["کوه"]}},
        "code_mids": {"ه": {
            "right": "ە",
            "contexts": [
                [["کئدلگبهروم"], ["سمرکڵگه"]],
                [["گ"], ["و", "ر"]],
                [["^"], ["ڕ"]],
                [["^", "ه"], ["ن"]],
            ],
            "not_words": ["مهم"],
        }},
        "wrong": {
            "جارڕع": "جارڕغ", "بڵا": "بڵە", "ڵا": "ڵە", "بلا": "بلە", "لا": "لە",
            "بلآ": "بلە", "لآ": "لە", "بلأ": "بلە", "لأ": "مأ", "بلإ": "بلە",
            "لإ": "لە", "بلٱ": "بلە", "لٱ": "لە", "بەد": "بەز", "کورت": "کورد",
            "بێهەڵە": "", "دەە": "دەی", "دەهە": "دەهێ",
            "ئۆڕڵێڤاه": "ئۆڕڵێڤەه", "ئەمزە": "ئەمزێ",
        },
        "near": [
            ["before", "گوڵ", "بەس", "بەش"], ["after", "گوڵ", "بەس", "بەش"],
            ["before", "ئەم", "ژە", "ژێ"], ["after", "ئەم", "ژە", "ژێ"],
        ],
        "join_next": {"دە": ["چم", "ئەم"]},
        "join_prev": {"تر": ["گەورە"]},
    },
    "kmr": {
        "codes": {"ä": "a", "ș": "ş"},
        "code_seqs": [],
        "wrong": {
            "şagj": "şaxj", "çavv": "çav", "şeet": "şert", "fifli": "fifla",
            "fli": "fle", "jibo": "ji bo", "berf": "berx", "ev": "er", "bêhele": "",
            "eve": "ev", "ijx": "îjx", "şar": "şêr", "xep": "xwep", "ab": "ba", "azadı": "azadî", "ivx": "îvx",
        },
        "near": [["before", "roj", "xas", "xan"], ["after", "roj", "xas", "xan"]],
        "join_next": {"bi": ["çe"]},
        "join_prev": {"tir": ["mezin"]},
    },
}

CASES = {
    "ckb": [
        "[بەد]", "([بەد])،[بەد]!", "٣[بەد]7", "[بەد] [بەد]", "ئەبەد بەدۆ بەدا",
        "بەدژ ڕبەد بەد‌ ‌بەد", "ڤبەد", "بەدۏ", "[بَەد]", "[دَەهَە]", "[بَّەد]",
        "[لا] [بلا] [ڵا] [بڵا]", "[لَا] [ڵَا] [بڵَا]", "بڵابەد بەدڵا",
        "[لآ] [بلآ] [لأ] [بلأ] [لإ] [بلإ] [لٱ] [بلٱ]", "[بلَآ]",
        "[ئۆڕڵێڤاھ]", "گوڵ [بەس]، [بەس] گوڵ", "ڕگوڵ بەس، بەس گوڵە",
        "گوڵ بەس، بەس گوڵ", "[دە] چم، گەورە [تر]", "ڕدە چم دە چمە گەورە ترە",
        "[كورت] [كورت]", "{ك}تاب، عل{ي}", "{ى}", "{ه}‌", "[به]‌[د]", "بھ‌د",
        "[دەه]‌ دە{ه}‌ڕ بێهەڵە", "مدينة جديدة في لبنان", "إلى بيروت", "الكويت في العالم", "العربي",
        "«قضية كبرى»", "{ك}ورتن{ي}", "الله", "كـالله ـالله", "{ك}ـمال",
        "ئێم{ه}", "نی{ه}", "{ه}", "{ه}‌ڕ", "ھ ڕھ بەهار ناهێڵێت", "ئ{ه}‌مڕۆک{ه}",
        "پەناه شاه گوناه بەه", "کوه، نکـو{ه}", "کوهان", "خانه من",
        "ئێم{هَ}!", "ئ[ه]م", "[ئه]‌[مزه]", "[ده] چم", "[ده]‌ چم",
        "گ{ه}‌ور{ه}‌ [تر]", "گ{ه}‌ور{ه} [تر]", "ئ{ه}‌م [ژه]", "[ژه] ئ{ه}‌م", "[ژه]‌ ئ{ه}‌م", "[ده] ئ{ه}‌م",
        "ژ{ه} ئ{ه}‌مڕۆ", "ئەم{ه}‌ه", "د{ه}‌ر",
        "ک[ه]س", "د[ه]کات", "ه[ه]ر", "ه[ه]رو[ه]ها", "ل[ه]گ[ه]ڵ", "ب[ه]ڵام",
        "مهم زم[ه]م م[ه]ما", "بەهار ناهێڵێت فەرهاد", "ک[هه]س", "[ئهمزه]",
        "گ[ه]ور{ه} [تر]", "کَ[هَ]س", "کھس ھ[ه]ر", "[ه]ڕ", "مار ه{ه}‌ر",
        "ه[ه]ن ڕههن", "ک[ه]ڵا", "{ه}‌هر ه‍هر", "ئێم{ﻪ} ک[ﻬ]س ﻟ{ﻪ} {ﻛ}وردﻯ",

    ],
    "kmr": [
        "[ev]", "[Ev] [EV] [ev]", "([Çavv]), [ŞAGJ]!", "4[berf]5",
        "šev evi evîm ev' ev’ 'ev", "evß æev Āev", "ev‌ ‌ev", "ev\u0301", "Bêhele BÊHELE",
        "[fifli] [FIFLI] [fli]", "xev [eve] evet", "[ŞEET] [jibo]", "roj [xas]",
        "[xas] roj", "broj xas xas rojê", "roj xas xas roj", "[bi] çe mezin [tir]",
        "xbi çe bi çer mezin tirr", "{Ä} [şär]", "[ijx]", "[azadı] AZADI AZADİ Azadi [Azadı]",
        "[ivx] [IVX] İVX ıvx", "ba{ș́} BA{Ș́}", "́ev roj ́xas",
    ],
}

OPTIONS = {
    "ckb": [
        ("[بەد] [كورت]", "ckb", {}), ("[بەد]", "sd", {}), ("[بەد]", "ku", {}),
        ("بەد كورت ي ك کهس", "ar", {}), ("بەد كورت ي ك", "fa", {}),
        ("بەد كورت ي ك", "ur", {}), ("بەد كورت", "ckb", {"calt": False}),
        ("[بلآ] [بڵا]", "ckb", {"liga": False}),
    ],
    "kmr": [
        ("[Ev] [EV]", "kmr", {}), ("[Ev]", "ku", {}), ("[fli] ſ", "fr", {}),
        ("[Ev] ş ș ţ ț", "ro", {}), ("[Ev] ş ș ţ ț", "mo", {}),
        ("[Ev] ş {ș} ţ ț", "kmr", {}),
        ("Ev EV fi fl azadı AZADI AZADİ", "tr", {}), ("Ev EV fi fl", "az", {}),
        ("Ev fifli", "kmr", {"calt": False}), ("[Ev] [şagj]", "kmr", {"smcp": True}),
        ("[EV] [ŞAGJ]", "kmr", {"c2sc": True}), ("[ijx]", "kmr", {"salt": True}),
        ("AZADI AZADİ", "kmr", {"c2sc": True}),
        ("[fifli]", "kmr", {"liga": False}),
    ],
}


def load(path):
    return hb.Font(hb.Face(hb.Blob.from_file_path(str(path))))


def shape(font, text, lang, tag=None, features=None):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.direction, buf.script = ("rtl", "Arab") if lang == "ckb" else ("ltr", "Latn")
    if tag is not None:
        buf.language = tag
    hb.shape(font, buf, features)
    return [
        (font.glyph_to_string(info.codepoint), info.cluster, pos.x_advance, pos.y_advance,
         pos.x_offset, pos.y_offset)
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions)
    ]


def without(shaping, prefixes):
    return [row for row in shaping if not row[0].startswith(prefixes)]


def check_tables(path):
    with TTFont(path) as font:
        gdef = font["GDEF"].table
        mark_sets = gdef.MarkGlyphSetsDef.Coverage
        classes = gdef.GlyphClassDef.classDefs
        for table in ("GSUB", "GPOS"):
            for index, lookup in enumerate(font[table].table.LookupList.Lookup):
                if lookup.LookupFlag & 16:
                    assert lookup.MarkFilteringSet < len(mark_sets), (path, table, index)
                for sub in lookup.SubTable:
                    if table == "GSUB" and lookup.LookupType == 7:
                        assert sub.ExtensionLookupType != 7, (path, table, index)
                        sub = sub.ExtSubTable
                    if table == "GSUB" and sub.LookupType == 2:
                        assert all(sub.mapping.values()), (path, "empty MultipleSubst sequence", index)
        if "COLR" in font:
            assert font["COLR"].version == 0
            for glyph, layers in font["COLR"].ColorLayers.items():
                assert classes[glyph] == 3 and font["hmtx"][glyph][0] == 0, (path, glyph)
                assert all(layer.colorID < 3 for layer in layers), (path, glyph)


def annotated(text, shaping):
    colors = {}
    for name, cluster, x_adv, y_adv, *_ in shaping:
        if name.startswith(LINES):
            color = "[" if name.startswith(LINES[0]) else "{"
            if colors.get(cluster, color) != color or x_adv or y_adv:
                raise ValueError(f"Conflicting or advancing prooflines at {cluster}")
            colors[cluster] = color
    starts = {row[1] for row in without(shaping, ("proof.hidden",))}
    close = {"[": "]", "{": "}", "": ""}
    out, previous = [], ""
    for i, char in enumerate(text):
        color = colors.get(i, "") if i in starts else previous
        if color != previous:
            out.extend((close[previous], color))
        out.append(char)
        previous = color
    out.append(close[previous])
    return "".join(out)


def ligature_lines_fit(shaping):
    ligatures = {
        "uniFEF5", "uniFEF6", "uniFEF7", "uniFEF8", "uniFEF9", "uniFEFA", "uniFEFB",
        "uniFEFC", "LamAlefWasla", "LamAlefWasla.fina", "lamVabove_alef.isol", "NameMe.65574",
    }
    for name, cluster, width, *_ in shaping:
        if name in ligatures:
            lines = [row[0] for row in shaping if row[1] == cluster and row[0].startswith(LINES[0])]
            if lines and lines != [f"proofline.{width}"]:
                return False
    return True


def check(current, original, lang, cases):
    errors = 0
    for expected, tag, features in cases:
        text = expected.translate(str.maketrans("", "", "[]{}"))
        reference = shape(original, text, lang, tag, features)
        actual = shape(current, text, lang, tag, features)
        got = annotated(text, actual)
        same = without(actual, PROOF_GLYPHS) == reference
        fit = lang != "ckb" or ligature_lines_fit(actual)
        if got != expected or not same or not fit:
            errors += 1
            print(f"FAIL {tag or 'untagged'} {features}: {got!r}, expected {expected!r}")
            if not fit:
                print("  Red line does not fit the lam-alef advance")
            if not same:
                print(f"  Vazirmatn {reference}\n  Bêhele    {without(actual, PROOF_GLYPHS)}")
    print(f"{len(cases) - errors}/{len(cases)} color and shaping checks passed")
    return errors


def seed_file(lang, directory):
    seed = directory / f"seed_{lang}.json"
    seed.write_text(json.dumps(SEEDS[lang], ensure_ascii=False), encoding="utf-8")
    return seed


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lang", choices=FAMILIES)
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--fonts", type=Path, help="use already-built products for the shared rules")
    parser.add_argument("--cases", type=Path, help="shared cases file")
    args = parser.parse_args()
    args.rules = args.rules or HERE / f"rules/{args.lang}.json"
    args.cases = args.cases or HERE / f"test/cases_{args.lang}.json"
    if not args.rules.is_file() or not args.cases.is_file():
        parser.error(f"need {args.rules} and {args.cases}")
    return args


def main():
    args = arguments()
    lang = args.lang
    original = load(SOURCE)
    with TemporaryDirectory(prefix="behele-rules-") as tmp:
        directory = Path(tmp)
        build(lang, False, seed_file(lang, directory), directory)
        font_path = directory / f"{product(lang)}.ttf"
        check_tables(font_path)
        errors = check(load(font_path), original, lang, [
            *((case, None, {}) for case in CASES[lang]), *OPTIONS[lang],
        ])
        if lang == "kmr":
            explicit = directory / "explicit_codes_kmr.json"
            explicit.write_text(json.dumps({
                "codes": {"İ": "i", "ı": "i"}, "wrong": {"ivx": "îvx"},
            }), encoding="utf-8")
            build(lang, False, explicit, directory)
            errors += check(load(font_path), original, lang, [
                ("I i {İ} {ı} [İVX] [IVX]", None, {}),
            ])
        if args.fonts:
            font_path = args.fonts / font_path.name
        else:
            build(lang, False, args.rules, directory)
        check_tables(font_path)
        cases = json.loads(args.cases.read_text(encoding="utf-8"))
        errors += check(load(font_path), original, lang, [(case, None, {}) for case in cases])
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
