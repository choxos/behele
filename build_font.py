#!/usr/bin/env python3
"""Build Bêhele from Vazirmatn and a Kurdish proofing rule file."""

# Adapted from the MIT-licensed Ghalatyab build script.
#
# Copyright (c) 2026 Mehdi Allahyari
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import argparse
import copy
import json
import unicodedata
from collections import defaultdict
from functools import lru_cache, partial
from itertools import groupby
from itertools import product as combinations
from pathlib import Path
from types import SimpleNamespace

import regex
import uharfbuzz as hb
from fontTools.colorLib.builder import buildCOLR, buildCPAL
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont, woff2
from fontTools.ttLib.tables import otTables as ot

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "sources/Vazirmatn-Regular.ttf"
FAMILIES = {"ckb": "Bêhele Sorani", "kmr": "Bêhele Kurmanji"}
PROTECTED = {"ckb": "بێهەڵە", "kmr": "bêhele"}
SCRIPTS = {"ckb": "arab", "kmr": "latn"}
OPT_OUT = {"ckb": {"ARA ", "FAR ", "URD "}, "kmr": {"AZE ", "TRK "}}
LATIN_LOCALIZED_CODES = {"MOL ", "ROM "}
LINE_Y, LINE_H = -1330, 92
NOTE_SIZE, NOTE_TOP, SPREAD = 0.48, -1450, 150
CHUNK = 700
START, END, SEQ_END = 1, 2, 4
ZWNJ = "\u200c"
VERSION = "1.100"
PERSIAN_PHRASES = ("خانه ما", "دل من")
SENTENCE_END = ".!?؟"
NUMBER_CONTEXT = ("0", 0)
NUMBER_OPEN = ("number.open", 0)
NUMBER_GROUPS = {NUMBER_CONTEXT, NUMBER_OPEN}


def family(lang, notes=False):
    return FAMILIES[lang] + (" Notes" if notes else "")


def product(lang, notes=False):
    return family(lang, notes).replace("ê", "e").replace(" ", "") + "-Regular"


def source_subtables(table, kind):
    for lookup in table.LookupList.Lookup:
        for sub in lookup.SubTable:
            if lookup.LookupType == kind:
                yield sub
            elif lookup.LookupType == 7 and sub.ExtensionLookupType == kind:
                yield sub.ExtSubTable


class Alphabet:
    """Classes and tokenizations for the glyph stream after Vazirmatn's GSUB."""

    def __init__(self, font, lang, data):
        self.lang = lang
        self.cmap = font.getBestCmap()
        table = font["GSUB"].table
        singles = defaultdict(set)
        for sub in source_subtables(table, 1):
            for glyph, alternate in sub.mapping.items():
                singles[glyph].add(alternate)

        def closure(glyph):
            seen, todo = set(), [glyph]
            while todo:
                current = todo.pop()
                if current not in seen:
                    seen.add(current)
                    todo.extend(singles[current] - seen)
            return seen

        script = regex.compile(r"\p{Script=" + SCRIPTS[lang] + "}")
        aliases = dict(data["codes"])
        if lang == "ckb":
            aliases["ھ"] = "ه"
        self.aliases = aliases
        self.raw = {
            chr(cp): closure(glyph) for cp, glyph in self.cmap.items()
            if unicodedata.category(chr(cp)).startswith("L") and script.fullmatch(chr(cp))
        }
        extras = ("'", "’", "ʼ") if lang == "kmr" else ("ـ",)
        for char in (*extras, ZWNJ, "\u200d", " "):
            if ord(char) in self.cmap:
                self.raw[char] = closure(self.cmap[ord(char)])
        if lang == "kmr":
            # Vazirmatn maps both lowercase forms to I.smcp. Assign that glyph
            # to i, and keep the encoded dotless and dotted letters independent.
            self.raw["ı"].difference_update(self.raw["i"] | self.raw["I"] | self.raw["İ"])
        self.possibly_upper = {
            glyph for char, forms in self.raw.items()
            if char.isupper() or char.istitle() for glyph in forms
        }
        self.upper = set()
        lower = set()
        for char, forms in self.raw.items():
            if char.isupper():
                self.upper.update(forms)
            elif char.islower():
                lower.update(forms)
        self.upper.difference_update(lower)
        # An encoded capital can also be the output of unic on a lowercase letter.
        self.upper.update(self.cmap[ord(char)] for char in self.raw if char.isupper())

        # Inspect every ligature, including optional liga/dlig and joined Sorani lam-alef.
        raw_tokens = defaultdict(set)
        for char, forms in self.raw.items():
            for glyph in forms:
                raw_tokens[glyph].add(char)
        self.ligatures = defaultdict(set)
        for sub in source_subtables(table, 4):
            for first, ligatures in sub.ligatures.items():
                for lig in ligatures:
                    parts = [raw_tokens[g] for g in (first, *lig.Component)]
                    if all(parts) and all(" " not in part for part in parts):
                        for chars in combinations(*(sorted(part) for part in parts)):
                            token = self.canonical("".join(chars))
                            self.ligatures[token].add(lig.LigGlyph)
                        if any(g in self.possibly_upper for g in (first, *lig.Component)):
                            self.possibly_upper.update(closure(lig.LigGlyph))

        self.glyphs = defaultdict(set)
        for char, forms in self.raw.items():
            self.glyphs[self.canonical(char)].update(forms)
        for token, forms in self.ligatures.items():
            self.glyphs[token].update(forms)

        # A glyph shared by two spellings makes those spellings indistinguishable.
        self.keys = {}
        owners = {}
        for token, forms in self.glyphs.items():
            self.keys[token] = token
            for glyph in sorted(forms):
                previous = owners.setdefault(glyph, token)
                self.keys[self.key(previous)] = self.key(token)
        self.classes = {g: self.key(t) for g, t in owners.items()}
        self.continues = set(self.classes) - self.raw[" "]
        if lang == "kmr":
            self.continues.update(
                g for g, kind in font["GDEF"].table.GlyphClassDef.classDefs.items() if kind == 3
            )

        self.sequences = defaultdict(list)
        for sequence, target in data["code_seqs"]:
            self.sequences[self.canonical(target)].append(tuple(map(self.canonical, sequence)))

    def case_key(self, char):
        return char.lower() if self.lang == "kmr" and char != "İ" else char

    def canonical(self, text):
        return "".join(self.aliases.get(char, self.aliases.get(self.case_key(char), self.case_key(char)))
                       for char in text)

    def key(self, token):
        while self.keys[token] != token:
            token = self.keys[token]
        return token

    @lru_cache(maxsize=8192)
    def layouts(self, word, legacy=True, strict=True):
        """Return glyph tokens with their spans in the canonical spelling."""
        word = self.canonical(word)

        @lru_cache(maxsize=None)
        def at(i):
            if i == len(word):
                return ((),)
            result = []
            for j in range(i + 1, len(word) + 1):
                token = word[i:j]
                if token not in self.glyphs:
                    continue
                alternatives = [(token,)]
                if legacy:
                    alternatives.extend(self.sequences[token])
                for parts in alternatives:
                    if all(part in self.keys for part in parts):
                        for tail in at(j):
                            result.append(tuple(
                                (self.key(part), i, j, k == 0) for k, part in enumerate(parts)
                            ) + tail)
            return tuple(result)

        result = at(0)
        if not result and strict:
            raise ValueError(f"Rule uses glyphs unavailable in Vazirmatn: {word!r}")
        return result


def coverage(glyphs, gids):
    cov = ot.Coverage()
    cov.glyphs = sorted(glyphs, key=gids.__getitem__)
    return cov


def record(position, lookup_index):
    item = ot.SubstLookupRecord()
    item.SequenceIndex, item.LookupListIndex = position, lookup_index
    return item


class Rules:
    """One contextual lookup, with class-based subtables small enough for 16-bit offsets."""

    def __init__(self, classes, excluded_inputs=()):
        self.classes = classes
        self.excluded_inputs = set(excluded_inputs)
        self.rules = []

    def add(self, back, word, ahead, actions, lowercase=False):
        self.rules.append((back, word, ahead, actions, lowercase))

    def subtables(self, gids):
        for lowercase, rows in groupby(self.rules, key=lambda row: row[4]):
            rows = list(rows)
            excluded = self.excluded_inputs if lowercase else set()
            for start in range(0, len(rows), CHUNK):
                yield self.subtable(rows[start:start + CHUNK], gids, excluded)

    def subtable(self, rows, gids, excluded):
        sets = defaultdict(list)
        used = set()
        for back, word, ahead, actions, _ in rows:
            used.update((*back, *word, *ahead))
            rule = ot.ChainSubClassRule()
            rule.Backtrack, rule.Input, rule.LookAhead = back, word[1:], ahead
            rule.SubstLookupRecord = [record(pos, lk) for pos, lk in actions]
            sets[word[0]].append(rule)
        sub = ot.ChainContextSubst()
        sub.Format = 2
        sub.Coverage = coverage(
            (g for g, c in self.classes.items() if c in sets and g not in excluded), gids
        )
        definitions = ot.ClassDef()
        definitions.classDefs = {g: c for g, c in self.classes.items() if c in used}
        sub.BacktrackClassDef = sub.LookAheadClassDef = definitions
        sub.InputClassDef = definitions
        if excluded:
            sub.InputClassDef = ot.ClassDef()
            sub.InputClassDef.classDefs = {
                g: c for g, c in definitions.classDefs.items() if g not in excluded
            }
        sub.ChainSubClassSet = [None] * (max(sets) + 1)
        for index, group in sets.items():
            ruleset = ot.ChainSubClassSet()
            ruleset.ChainSubClassRule = group
            sub.ChainSubClassSet[index] = ruleset
        return sub


def fix_notes(wrong, right, rtl):
    """Map short substitutions and missing letters to note positions."""
    right = right.replace(ZWNJ, "")
    if not right:
        return {}
    if len(wrong) == len(right):
        diff = [i for i, (a, b) in enumerate(zip(wrong, right)) if a != b]
        if len(diff) == 1:
            i = diff[0]
            return {i: (right[i], 0.5, 0)} if right[i] != " " else {}
        if (len(diff) == 2 and diff[1] == diff[0] + 1
                and all(right[i] != " " for i in diff)):
            shift = SPREAD if rtl else -SPREAD
            return {diff[0]: (right[diff[0]], 0.5, shift), diff[1]: (right[diff[1]], 0.5, -shift)}
    elif len(right) == len(wrong) + 1:
        for i, letter in enumerate(right):
            if wrong == right[:i] + right[i + 1:] and letter != " ":
                return {min(i, len(wrong) - 1): (letter, int(rtl == (i < len(wrong))), 0)}
    return {}


class Engine:
    def __init__(self, font, lang, data, notes):
        self.font, self.lang, self.data, self.notes = font, lang, data, notes
        self.rtl = lang == "ckb"
        self.alphabet = Alphabet(font, lang, data)
        self.gsub = font["GSUB"].table
        self.gdef = font["GDEF"].table
        self.glyph_class = self.gdef.GlyphClassDef.classDefs
        self.glyphset = font.getGlyphSet()
        self.gids = dict(font.getReverseGlyphMap())
        self.layers = {}
        self.cov = {}
        self.note_positions = {}
        self.notes_by_base = defaultdict(set)
        self.variants = {}
        self.by_class = defaultdict(set)
        self.source_marks = {g for g, c in self.glyph_class.items() if c == 3}
        self.mark_filter = self.add_mark_set(self.source_marks)

    def add_mark_set(self, glyphs):
        sets = self.gdef.MarkGlyphSetsDef.Coverage
        sets.append(coverage(glyphs, self.gids))
        self.gdef.MarkGlyphSetsDef.MarkSetCount = len(sets)
        return len(sets) - 1

    def lookup(self, kind, subs, flag=None, mark_set=None):
        lk = ot.Lookup()
        lk.LookupType = kind
        lk.LookupFlag = (8 if self.rtl else 16) if flag is None else flag
        if lk.LookupFlag & 16:
            lk.MarkFilteringSet = self.mark_filter if mark_set is None else mark_set
        if kind == 6:
            # Contextual rule chunks may start more than 64 KB into a lookup.
            lk.LookupType = 7
            lk.SubTable = []
            for sub in subs:
                ext = ot.ExtensionSubst()
                ext.Format, ext.ExtensionLookupType, ext.ExtSubTable = 1, 6, sub
                lk.SubTable.append(ext)
        else:
            lk.SubTable = list(subs)
        self.gsub.LookupList.Lookup.append(lk)
        self.gsub.LookupList.LookupCount = len(self.gsub.LookupList.Lookup)
        return self.gsub.LookupList.LookupCount - 1

    def contextual(self, back, here, ahead, action=None):
        def cov(gs):
            key = frozenset(gs)
            if key not in self.cov:
                self.cov[key] = coverage(key, self.gids)
            return self.cov[key]

        sub = ot.ChainContextSubst()
        sub.Format = 3
        sub.BacktrackCoverage = [cov(gs) for gs in back]
        sub.InputCoverage = [cov(here)]
        sub.LookAheadCoverage = [cov(gs) for gs in ahead]
        sub.SubstLookupRecord = [] if action is None else [record(0, action)]
        return sub

    def single(self, mapping, flag=None):
        return self.substitute(ot.SingleSubst(), mapping, flag)

    def multiple(self, mapping, flag=None):
        return self.substitute(ot.MultipleSubst(), mapping, flag)

    def substitute(self, sub, mapping, flag):
        sub.mapping = mapping
        return self.lookup(sub.LookupType, [sub], flag)

    def put_glyph(self, name, pen, advance=0, glyph_class=3):
        f = self.font
        glyph = pen.glyph()
        glyph.recalcBounds(f["glyf"])
        f["glyf"][name] = glyph
        f["hmtx"][name] = (advance, getattr(glyph, "xMin", 0))
        self.glyph_class[name] = glyph_class
        self.gids[name] = len(self.gids)
        return name

    def boundaries(self, tokens, prefix="edge"):
        """Label the edges transiently, so rules can test both words with exact classes."""
        continues = set(self.alphabet.continues)
        start, end, both, restore = {}, {}, {}, {}
        seq_end = {}
        join_controls = self.alphabet.raw[ZWNJ] | self.alphabet.raw["\u200d"]
        seq_heads = {self.alphabet.key(seq[-2]) for seqs in self.alphabet.sequences.values()
                     for seq in seqs if len(seq) > 1 and seq[-1] in (ZWNJ, "\u200d")}
        matched = {
            g: token for g, token in self.alphabet.classes.items()
            if token in tokens and g in continues and g not in join_controls
        }
        for glyph, token in sorted(matched.items()):
            edges = [START, END, START | END]
            if token in seq_heads:
                edges.extend((SEQ_END, START | SEQ_END))
            for edge in edges:
                name = f"{prefix}.{edge}.{self.gids[glyph]}"
                self.put_glyph(name, TTGlyphPen(None), glyph_class=self.glyph_class.get(glyph, 1))
                self.variants[name] = self.variants.get(glyph, glyph)
                self.by_class[token, edge].add(name)
                restore[name] = glyph
                if edge == START:
                    start[glyph] = name
                elif edge == END:
                    end[glyph] = name
                elif edge == (START | END):
                    both[start[glyph]] = name
                else:
                    seq_end[glyph if edge == SEQ_END else start[glyph]] = name
        for glyph, token in sorted(self.alphabet.classes.items()):
            if token in tokens:
                self.by_class[token, 0].add(glyph)

        next_glyph = continues.union(start.values())
        begin_rules = [self.contextual([next_glyph], matched, [])]
        finish_rules = []
        if prefix in ("edge", "join.edge"):
            blocked, www = self.identifier_edges()
            period = {self.alphabet.cmap[ord(".")]}
            last = end.keys() | both.keys()
            begin_rules.extend((self.contextual([blocked], matched, []),
                                self.contextual([period, next_glyph], matched, []),
                                self.contextual(www, matched, [])))
            finish_rules.extend((self.contextual([], last, [blocked]),
                                 self.contextual([], last, [period, next_glyph])))
        begin_rules.append(self.contextual([], matched, [], self.single(start)))
        begin = self.lookup(6, begin_rules)
        if seq_end:
            finish_rules.extend((
                self.contextual([], seq_end, [join_controls, next_glyph]),
                self.contextual([], seq_end, [join_controls], self.single(seq_end)),
            ))
        finish_rules.extend((
            self.contextual([], end.keys() | both.keys(), [next_glyph]),
            self.contextual([], end.keys() | both.keys(), [], self.single(end | both)),
        ))
        finish = self.lookup(6, finish_rules)
        return begin, finish, restore

    @lru_cache(maxsize=None)
    def line(self, width, color):
        name = f"{('proofline', 'codeline')[color]}.{width}"
        left = 0 if self.rtl else -width
        pen = TTGlyphPen(None)
        pen.moveTo((left - 6, LINE_Y))
        for point in ((left - 6, LINE_Y + LINE_H), (left + width + 6, LINE_Y + LINE_H),
                      (left + width + 6, LINE_Y)):
            pen.lineTo(point)
        pen.closePath()
        self.layers[name] = color
        return self.put_glyph(name, pen)

    @lru_cache(maxsize=None)
    def note_outline(self, letters):
        if len(letters) == 1:
            parts = [(self.alphabet.cmap[ord(letters)], 0, 0)]
        else:
            shaper = hb.Font(hb.Face(hb.Blob.from_file_path(str(SOURCE))))
            buf = hb.Buffer()
            buf.add_str(letters)
            buf.direction, buf.script, buf.language = "rtl", "Arab", self.lang
            hb.shape(shaper, buf)
            x, parts = 0, []
            for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
                parts.append((shaper.glyph_to_string(info.codepoint), x + pos.x_offset, pos.y_offset))
                x += pos.x_advance
        drawing = DecomposingRecordingPen(self.glyphset)
        for name, x, y in parts:
            self.glyphset[name].draw(TransformPen(drawing, (1, 0, 0, 1, x, y)))
        bounds = BoundsPen(self.glyphset)
        drawing.replay(bounds)
        return drawing, bounds.bounds

    @lru_cache(maxsize=None)
    def note(self, x, letters, right_edge=None):
        drawing, bounds = self.note_outline(letters)
        if bounds is None:
            return None
        x0, _, x1, top = bounds
        size = NOTE_SIZE
        left = x - size * (x0 + x1) / 2
        if right_edge is not None:
            left = min(left, right_edge - size * x1)
        pen = TTGlyphPen(None)
        drawing.replay(TransformPen(pen, (size, 0, 0, size, left, NOTE_TOP - size * top)))
        codes = "+".join(f"{ord(letter):04X}" for letter in letters)
        name = f"note.{len(self.layers)}.{codes}"
        self.layers[name] = 2
        self.note_positions[name] = (x, letters, right_edge)
        return self.put_glyph(name, pen)

    @lru_cache(maxsize=None)
    def bow(self, x, compact=False):
        radius = self.font["hmtx"]["space"][0] / 2 + (-55 if compact else 140)
        y, thickness, depth = LINE_Y - 95, 76, 260
        pen = TTGlyphPen(None)
        pen.moveTo((round(x - radius), y))
        pen.lineTo((round(x - radius + thickness), y))
        pen.qCurveTo((round(x), y - depth + thickness), (round(x + radius - thickness), y))
        pen.lineTo((round(x + radius), y))
        pen.qCurveTo((round(x), y - depth - thickness), (round(x - radius), y))
        pen.closePath()
        name = f"note.arc.{len(self.layers)}"
        self.note_positions[name] = (x, None, compact)
        self.layers[name] = 2
        return self.put_glyph(name, pen)

    def writer(self, groups, note=None):
        mapping = {}
        for group in groups:
            for glyph in sorted(self.by_class[group]):
                original = self.variants.get(glyph, glyph)
                width = self.font["hmtx"][original][0]
                result = [glyph, self.line(0 if group[0] == " " else width, 0)]
                parts = note if isinstance(note, tuple) and len(note) == 2 else (note,)
                for detail in filter(None, parts):
                    direction = -1 if self.rtl else 1
                    if detail in ("next", "prev", "next-compact"):
                        half = self.font["hmtx"]["space"][0] / 2
                        x = direction * (-width - half if detail == "prev" else half)
                        extra = self.bow(x, detail == "next-compact")
                    else:
                        letter, place, shift, *source = detail
                        if source and original not in self.alphabet.raw[source[0]]:
                            continue
                        upper = letter.upper()
                        if original in self.alphabet.upper and len(upper) == 1:
                            letter = upper if ord(upper) in self.alphabet.cmap else letter
                        x = width * (place if self.rtl else place - 1) + shift
                        edge = None
                        if len(letter) > 1:
                            # A wide pair can extend under the next letter in reading order.
                            edge = min(width, self.font["glyf"][original].xMax)
                        extra = self.note(round(x / 40) * 40, letter, edge)
                    if extra:
                        self.notes_by_base[original].add(extra)
                        result.append(extra)
                mapping[glyph] = result
        return self.multiple(mapping)

    def red_specs(self):
        d = self.data
        for before, word, after in d["regional"].get("keep_contexts", ()):
            yield before, word, after, "", "keep", False
        for phrase, right in sorted(d["regional"].get("join", {}).items()):
            yield "", phrase, "", right, "each", False
        for word, right in sorted(d["wrong"].items()):
            yield "", word, "", right, None, word in d["wrong_lowercase"]
        for side, neighbor, word, right, *condition in sorted(d["near"]):
            if condition and condition != ["lowercase"]:
                raise ValueError(f"Unknown near condition: {condition!r}")
            before, after = (neighbor, "") if side == "before" else ("", neighbor)
            preferred = before and before in d["near_prefer_left"].get(word, ())
            yield before, word, after, right, "prefer" if preferred else "near", bool(condition)
        for before, word, after, right in d["near_between"]:
            yield before, word, after, right, "between", False
        for word, neighbors in sorted(d["join_next"].items()):
            for neighbor in sorted(neighbors):
                yield "", word, neighbor, "", "next", False
        for word, neighbors in sorted(d["join_prev"].items()):
            for neighbor in sorted(neighbors):
                yield neighbor, word, "", "", "prev", False

    def layout(self, word, legacy=True, strict=True):
        if not word:
            yield (), ()
            return
        for layout in self.alphabet.layouts(word, legacy, strict):
            last = len(layout) - 1
            edge = END
            if layout[last][0] in (ZWNJ, "\u200d") and not layout[last][3]:
                last -= 1
                edge = SEQ_END
            groups = tuple(
                (token, (START if i == 0 else 0) | (edge if i == last else 0))
                for i, (token, *_rest) in enumerate(layout)
            )
            yield groups, layout

    def phrase_layout(self, word):
        if word == "0":
            yield (NUMBER_CONTEXT,), ()
            yield (NUMBER_OPEN, NUMBER_CONTEXT), ()
            return
        parts = word.split(" ")
        if len(parts) == 1:
            yield from self.layout(word)
            return
        for layouts in combinations(*(self.layout(part) for part in parts)):
            offset, groups, spans = 0, [], []
            for part, (keys, layout) in zip(parts, layouts):
                if offset:
                    groups.append((" ", 0))
                    spans.append((" ", offset - 1, offset, True))
                groups.extend(keys)
                spans.extend((token, a + offset, b + offset, visible) for token, a, b, visible in layout)
                offset += len(part) + 1
            yield tuple(groups), tuple(spans)

    def red_rules(self, early=False):
        specs = sorted((spec for spec in self.red_specs() if spec[1].lower() != PROTECTED[self.lang]
                        and (not early or spec[4] == "each" and
                             ("ه" in spec[1] or any(part.startswith("ر") for part in spec[1].split())))),
                       key=lambda spec: (
            spec[4] != "keep", spec[4] != "prefer", -sum(map(len, spec[:3])), -len(spec[1]),
            spec[4] in (None, "near"), spec[:3], not spec[5], spec[3],
        ))
        if not specs:
            return []
        keep_initial = self.data["regional"].get("keep_initial", ())
        tokens = {
            token for spec in specs for word in spec[:3] if word
            for part in word.split() if part not in ("0", "*") for layout in self.alphabet.layouts(part)
            for token, *_rest in layout
        }
        if any(" " in word for spec in specs for word in spec[:3]):
            tokens.add(" ")
        if self.data["regional"] and not early:
            tokens.update(self.alphabet.classes[g] for g in self.alphabet.continues
                          if g in self.alphabet.classes)
        begin, finish, restore = self.boundaries(tokens, "join.edge" if early else "edge")
        if any(spec[0] == "0" or spec[2] == "0" for spec in specs):
            cmap = self.alphabet.cmap
            self.by_class[NUMBER_CONTEXT] = {cmap[ord(c)] for c in "0123456789٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹"
                                             if ord(c) in cmap}
            self.by_class[NUMBER_OPEN] = {cmap[ord(")" if self.rtl else "(")]}
        groups = {group: i for i, group in enumerate(sorted(self.by_class), 1)}
        classes = {g: groups[group] for group, glyphs in self.by_class.items() for g in glyphs}
        space = groups.get((" ", 0))
        if space is None:
            space = len(groups) + 1
            classes["space"] = space
        upper = {g for g in classes
                 if self.variants.get(g, g) in self.alphabet.possibly_upper}
        rules = Rules(classes, upper)
        red = self.writer(tuple(sorted(groups.keys() - NUMBER_GROUPS)))
        seen = set()
        written = defaultdict(set)
        joins = []
        between = []
        side_rules = defaultdict(lambda: ([], []))
        keep_rules = []
        closing = self.closing_glyphs()
        for prev, word, next_, right, bow, lowercase in specs:
            if not self.notes:
                corrections = {}
            elif bow == "each":
                positions = [i for i, char in enumerate(word) if char != " "]
                corrections = {
                    i: (letter, 0.5, 0, "ه") if word[i] == letter else (letter, 0.5, 0)
                    for i, letter in zip(positions, right) if word[i] != letter or letter == "ە"
                } if len(positions) == len(right) else {}
            else:
                corrections = fix_notes(word, right, self.rtl)
            initial_pair = (self.notes and self.data["regional"] and word[0] in "اآأإ"
                            and right.startswith(("ئە", "ئا", "ئێ", "ئی", "ئو", "ئۆ")))
            if initial_pair:
                corrections[0] = (right[:2], 0.5, 0)
                # The joined hint already shows the corrected vowel.
                if 1 in corrections and corrections[1][0] == right[1]:
                    del corrections[1]
            for target, layout in self.phrase_layout(word):
                actions = []
                last_visible = max(i for i, part in enumerate(layout) if part[3])
                for pos, (_, start, end, visible) in reversed(list(enumerate(layout))):
                    if not visible:
                        continue
                    options = [(i, corrections[i]) for i in range(start, end) if i in corrections]
                    note = None
                    if len(options) == 1:
                        i, (letter, place, shift, *source) = options[0]
                        if all(ord(char) in self.alphabet.cmap for char in letter):
                            offset = end - 1 - i if self.rtl else i - start
                            note = (letter, (offset + place) / (end - start), shift, *source)
                    if self.notes and bow == "each" and word[end:end + 1] == " ":
                        note = (note, "next-compact" if end + 1 in corrections else "next")
                    elif self.notes and bow in ("next", "prev") and pos == (0 if bow == "prev" else last_visible):
                        note = bow
                    if pos == 0 or note or target[pos][0] == " " or target[pos][1] & START:
                        actions.append((pos, note))
                for before, _ in self.phrase_layout(prev):
                    following = [((), ())] if next_ == "*" else self.phrase_layout(next_)
                    for after, _ in following:
                        back = (space, *(groups[g] for g in reversed(before))) if before else ()
                        ahead = (space, *(groups[g] for g in after)) if after else ()
                        match = (back, tuple(groups[g] for g in target), ahead)
                        identity = (*match, lowercase, next_ == "*")
                        if identity not in seen:
                            if bow in ("next", "prev", "each"):
                                joins.append((before, target, after, bow, actions))
                            if bow == "between":
                                between.append((before, target, after, actions))
                            elif self.rtl or bow not in ("next", "prev", "each"):
                                rules.add(*match, [] if bow == "keep" else actions, lowercase)
                            if bow == "keep":
                                keep_rules.append((*match, [], lowercase))
                            elif bow == "near":
                                side_rules[match[1]][not bool(back)].append((back, ahead, right, lowercase))
                            seen.add(identity)
                            for pos, note in actions:
                                if note:
                                    written[note].add(target[pos])
        writers = {note: self.writer(tuple(sorted(uses)), note) for note, uses in written.items()}
        rules.rules = [
            (back, word, ahead, [(pos, writers.get(note, red)) for pos, note in actions], lowercase)
            for back, word, ahead, actions, lowercase in rules.rules
        ]
        starts = {word[0] for _, word, _, _, _ in rules.rules}
        starts.update(groups[target[0]] for _, target, _, _, _ in joins)
        starts.update(groups[target[0]] for _, target, _, _ in between)
        candidates = {glyph for glyph, cls in classes.items() if cls in starts}
        guards = self.regional_guards(candidates, restore)
        conflict = self.near_conflicts(rules, side_rules, keep_rules, red, guards)
        subs = []
        if between:
            gap = self.alphabet.raw[" "]
            word_starts = {g for (token, edge), forms in self.by_class.items() if edge & START for g in forms}
            word_starts.update(g for cp, g in self.alphabet.cmap.items() if chr(cp).isalnum())
            word_starts.update(self.foreign)
            for before, target, after, actions in sorted(between, key=lambda row: -len(row[2])):
                back = [gap, *(self.by_class[g] for g in reversed(before))]
                ahead = [gap, *([self.by_class[g] for g in after] if after else [word_starts])]
                word = [self.by_class[g] for g in target]
                sub = self.contextual(back, word[0], ahead)
                sub.InputCoverage.extend(coverage(forms, self.gids) for forms in word[1:])
                sub.SubstLookupRecord = [record(pos, writers.get(note, red)) for pos, note in actions]
                subs.append(sub)
        for before, target, after, _, actions in joins:
            left, word, right = ([self.by_class[g] for g in seq] for seq in (before, target, after))
            gap = self.alphabet.raw[" "]
            if not self.rtl:
                if right:
                    right = [forms - upper for forms in right]
                else:
                    word = [forms - upper for forms in word]
            back = [gap, *reversed(left)] if left else []
            ahead = [gap, *right] if right else []
            contexts = [([*back, closing], [])]
            if not self.rtl:
                contexts.append((back, actions))
            for context, positions in contexts:
                sub = self.contextual(context, word[0], ahead)
                sub.InputCoverage.extend(coverage(forms, self.gids) for forms in word[1:])
                sub.SubstLookupRecord = [record(pos, writers.get(note, red)) for pos, note in positions]
                subs.append(sub)
        red_lookup = (self.compile_red(rules, [*guards, *subs]) if rules.rules
                      else self.lookup(6, [*guards, *subs]))
        if self.data["regional"].get("join") or conflict:
            # A phrase already starts the line on each of its words.
            lines = {glyph for glyph, color in self.layers.items() if color == 0}
            red_lookup = self.lookup(6, [
                self.contextual([], candidates, [lines]),
                self.contextual([], candidates, [], red_lookup),
            ], 16, self.add_mark_set(lines))
        extend = self.extend_lines(red)
        local = self.regional_local(keep_initial, restore) if self.data["regional"] and not early else []
        terminal = self.terminal_be(red, restore) if self.data["regional"].get("terminal_be") and not early else []
        if early:
            self.by_class.clear()
        return [begin, finish, *conflict, red_lookup, extend, *terminal, *local, self.single(restore, 0)]

    def near_conflicts(self, rules, sides, keeps, red, guards):
        """Test the two sides separately to avoid compiling every neighbor pair."""
        outer = Rules(rules.classes, rules.excluded_inputs)
        for word, (before, after) in sides.items():
            children = {}
            for back, _, left, lowercase in before:
                if left not in children:
                    inner = Rules(rules.classes, rules.excluded_inputs)
                    for _, ahead, right, right_lowercase in after:
                        if left != right:
                            inner.add((), word, ahead, [(0, red)], right_lowercase)
                    children[left] = self.compile_red(inner) if inner.rules else None
                if children[left] is not None:
                    outer.add(back, word, (), [(0, children[left])], lowercase)
        if not outer.rules:
            return []
        outer.rules[:0] = keeps
        return [self.compile_red(outer, guards)]

    def closing_glyphs(self):
        chars = "([{’”\"'«" if self.rtl else ")]}’”\"'»"
        encoded = {self.alphabet.cmap[ord(ch)] for ch in chars if ord(ch) in self.alphabet.cmap}
        return encoded | {g for g, base in self.variants.items() if base in encoded}

    def terminal_be(self, writer, restore):
        first = (self.alphabet.key("ب"), START)
        last = (self.alphabet.key("و"), END)
        groups = self.by_class
        b, w = groups[first], groups[last]
        if not b or not w:
            return []
        space = self.alphabet.raw[" "]
        ends = {g for (_, edge), forms in groups.items() if edge & END for g in forms}
        red = {g for g, color in self.layers.items() if color == 0}
        last_writer = self.writer((last,), ("و", 0, 0)) if self.notes else writer
        matrix = Rules({g: cls for cls, forms in [(1, b), (2, w)] for g in forms})
        matrix.add((), (1, 2), (), [(1, last_writer), (0, writer)])
        inner = self.lookup(6, matrix.subtables(self.gids))
        return [self.lookup(6, [
            self.contextual([], b, [red]),
            self.contextual([], b, [w, space]),
            *self.regional_guards(b, restore),
            self.contextual([space, ends], b, [w], inner),
        ], 16, self.add_mark_set(red))]

    def language_cues(self):
        region = self.data["regional"]
        words = region.get("foreign", ())
        cues = sorted(set(words) | (set(PERSIAN_PHRASES) if region else set()) |
                      {prefix + word for word in words for prefix in region.get("foreign_prefixes", ())})
        if not cues:
            return [], {}
        tokens = {token for cue in cues for part in cue.split(" ") for layout in self.alphabet.layouts(part)
                  for token, *_ in layout}
        tokens.add(" ")
        groups = self.by_class
        self.by_class = defaultdict(set)
        begin, end, restore = self.boundaries(tokens, "language")
        tagged = {}
        layouts = []
        for cue in cues:
            for parts, _ in self.phrase_layout(cue):
                here = self.by_class[parts[0]]
                for glyph in sorted(here - tagged.keys()):
                    original = restore[glyph]
                    variant = self.put_glyph(f"foreign.{self.gids[glyph]}", TTGlyphPen(None), glyph_class=1)
                    tagged[glyph] = variant
                    self.variants[variant] = original
                layouts.append(parts)
        write = self.single(tagged)
        keys = {group: i for i, group in enumerate(sorted(self.by_class), 1)}
        rules = Rules({glyph: keys[group] for group, forms in self.by_class.items() for glyph in forms})
        for first, *rest in layouts:
            rules.add((), (keys[first],), tuple(keys[group] for group in rest), [(0, write)])
        guards = []
        for phrase in self.data["regional"].get("join", {}):
            left, _, right = phrase.rpartition(" ")
            if right not in cues or not left:
                continue
            for before, _ in self.phrase_layout(left):
                for after, _ in self.layout(right):
                    back = [self.alphabet.raw[" "], *(self.by_class[g] for g in reversed(before))]
                    if all(back):
                        guards.append(self.contextual(back, self.by_class[after[0]],
                                                      [self.by_class[g] for g in after[1:]]))
        subtables = [*guards, *rules.subtables(self.gids)]
        raw = self.alphabet.raw
        for parts, _ in self.layout("می"):
            initial, final = parts
            here = self.by_class[initial]
            if here <= tagged.keys():
                for stem, _, _ in self.data["code_mids"].get("ه", {}).get("stems", ()):
                    if not stem.startswith("می") or len(stem) <= 2:
                        continue
                    for layout in self.alphabet.layouts(stem[2:], legacy=False):
                        tail = [self.by_class[key, 0] | self.by_class[key, END] |
                                (raw["ه"] if stem[i + 2:j + 2] == "ە" else set())
                                for key, i, j, _ in layout]
                        subtables.append(self.contextual([], here,
                                          [self.by_class[final[0], 0], raw[ZWNJ], *tail]))
                subtables.append(self.contextual([], here, [self.by_class[final[0], 0], self.alphabet.raw[ZWNJ]], write))
        match = self.joiner_context(subtables)
        self.by_class = groups
        self.alphabet.continues.update(tagged.values())
        lookups = [begin, end, match, self.single(restore, 0)]
        accents = {self.alphabet.cmap[cp] for cp in range(0x64B, 0x64E) if cp in self.alphabet.cmap}
        accents.update(self.gids.keys() & {f"uni0651{cp:04X}" for cp in range(0x64B, 0x64E)})
        inflected = {}
        if region.get("foreign_prefixes") and accents:
            native = set().union(*(self.alphabet.raw[char] for char in "ەێۆڵڕڤ"))
            stems = set(self.alphabet.classes) - self.alphabet.raw[" "] - native - self.source_marks
            for glyph in sorted(stems):
                variant = self.put_glyph(f"foreign.accent.{self.gids[glyph]}", TTGlyphPen(None), glyph_class=1)
                inflected[glyph] = variant
                self.variants[variant] = glyph
            action = self.single(inflected)
            lookups.append(self.lookup(6, [self.contextual([], stems, [accents], action)],
                                       16, self.add_mark_set(accents)))
            self.alphabet.continues.update(inflected.values())
        signals = {variant: restore[glyph] for glyph, variant in tagged.items()}
        signals.update({variant: glyph for glyph, variant in inflected.items()})
        if region.get("foreign_prefixes"):
            unknown = self.put_glyph("foreign.unknown", TTGlyphPen(None), glyph_class=1)
            space = raw[" "]
            arabic = self.alphabet.continues - raw[ZWNJ] - raw["\u200d"]
            lookups.append(self.lookup(6, [self.contextual([space, arabic], {".notdef"}, [space, arabic],
                                                         self.single({".notdef": unknown}))]))
            signals[unknown] = ".notdef"
        return lookups, signals

    def regional_guards(self, candidates, restore=None, forms=set):
        if not self.foreign or not candidates:
            return []
        signal = set(self.foreign) | forms(set(self.foreign))
        bridge = self.alphabet.continues | self.alphabet.raw[" "]
        if restore:
            bridge.update(restore)
        bridge = forms(bridge)
        guards = []
        reach = 42 if self.data["regional"].get("foreign_prefixes") else 21
        for distance in range(reach):
            between = [bridge] * distance
            guards.append(self.contextual([*between, signal], candidates, []))
            guards.append(self.contextual([], candidates, [*between, signal]))
        return guards

    def classify_ta(self):
        if not self.data["regional"].get("unfold_ta"):
            return [], {}
        alphabet = self.alphabet
        sources = alphabet.raw["ة"]
        letters = alphabet.continues - alphabet.raw[ZWNJ] - alphabet.raw["\u200d"]
        native = set().union(*(alphabet.raw[char] for char in "پچژگەێۆڵڕڤة"))
        mapping = {g: self.put_glyph(f"local.ta.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
                   for g in sorted(sources)}
        action = self.single(mapping)
        rules = self.regional_guards(sources)
        rules.append(self.contextual([], sources, [letters], action))
        for count in range(12):
            rules.append(self.contextual([*[letters] * count, native | set(mapping.values())], sources, [], action))
        for glyph, twin in mapping.items():
            self.variants[twin] = glyph
            alphabet.classes[twin] = alphabet.key("ە")
        alphabet.continues.update(mapping.values())
        return [self.lookup(6, rules)], {twin: (glyph, "ە") for glyph, twin in mapping.items()}

    def regional_local(self, keep_initial, restore):
        groups = self.by_class
        for char in "اآأإةەێۆڵڕڤل":
            if char not in self.alphabet.keys:
                return []
        alefs = tuple((self.alphabet.key(ch), START) for ch in "اآأإ")
        broad_ta = self.data["regional"].get("unfold_ta")
        ta_key = self.alphabet.key("ة")
        ta_groups = tuple((ta_key, edge) for edge in (0, END, SEQ_END, START, START | END, START | SEQ_END)
                          if broad_ta or not edge & START)
        alef_forms = set().union(*(groups[group] for group in alefs))
        ta_forms = set().union(*(groups[group] for group in ta_groups))
        candidates = alef_forms | ta_forms
        if not candidates:
            return []
        native = set("ەێۆڵڕڤ")
        raw_markers = set().union(*(self.alphabet.raw[char] for char in native))
        raw_markers.update(g for token, forms in self.alphabet.ligatures.items()
                           if native.intersection(token) for g in forms)
        markers = {g for forms in groups.values() for g in forms
                   if self.variants.get(g, g) in raw_markers}
        letters = set().union(*(forms for (token, edge), forms in groups.items()
                                if token != " " and not edge))
        lam = {g for (token, _), forms in groups.items() if token == self.alphabet.key("ل")
               or token.startswith("ل") for g in forms}
        red = {g for g, color in self.layers.items() if color == 0}
        opts = [self.contextual([], candidates, [red]),
                self.contextual([], alef_forms, [lam])]
        opts.extend(self.regional_guards(candidates, restore))
        if not broad_ta:
            opts.extend(self.foreign_guards(ta_forms))
        for word in keep_initial:
            for parts, _ in self.layout(word):
                here, *after = [groups[part] for part in parts]
                opts.append(self.contextual([], here & candidates, after))
        alef_writer = self.writer(alefs)
        madda = (self.alphabet.key("آ"), START)
        madda_forms = groups[madda]
        madda_writer = self.writer((madda,), ("ئا", 0.5, 0)) if self.notes else alef_writer
        ta_writer = self.writer(ta_groups, ("ە", 0.5, 0) if self.notes else None)
        medial_ta = groups[ta_key, 0] | groups[ta_key, START]
        ta_markers = markers
        if broad_ta:
            ta_native = set().union(*(self.alphabet.raw[char] for char in "پچژگة"))
            ta_markers = markers | {g for forms in groups.values() for g in forms
                                    if self.variants.get(g, g) in ta_native}
            following = {g for (token, edge), forms in groups.items() if token != " " and not edge & START
                         for g in forms if self.variants.get(g, g) not in self.alphabet.raw[ZWNJ]}
            opts.append(self.contextual([], medial_ta, [following], ta_writer))
        for distance in range(12):
            gap = [letters] * distance
            opts.append(self.contextual([], madda_forms, [*gap, markers], madda_writer))
            opts.append(self.contextual([], alef_forms - madda_forms, [*gap, markers], alef_writer))
            opts.append(self.contextual([], ta_forms, [*gap, ta_markers], ta_writer))
            opts.append(self.contextual([*gap, ta_markers], ta_forms, [], ta_writer))
        return [self.lookup(6, opts, 16, self.add_mark_set(red))]

    def extend_lines(self, writer):
        """Continue a matched word's line until its marked boundary."""
        controls = self.alphabet.raw[ZWNJ] | self.alphabet.raw["\u200d"]
        continuing = {
            glyph for (token, edge), forms in self.by_class.items() if not edge & START
            for glyph in forms if token != " " and (token, edge) not in NUMBER_GROUPS and glyph not in controls
        }
        red = {g for g, color in self.layers.items() if color == 0 and g != "proofline.0"}
        marks = self.add_mark_set(red | (set() if self.rtl else self.source_marks))
        return self.lookup(6, [
            self.contextual([], continuing, [red]),
            self.contextual([red], continuing, [], writer),
            self.contextual([controls, red], continuing, [], writer),
        ], 16, marks)

    def compile_red(self, rules, guards=()):
        ordered = sorted(rules.rules, key=lambda rule: rule[1][0])
        if len(ordered) <= 4 * CHUNK:
            rules.rules = ordered
            return self.lookup(6, [*guards, *rules.subtables(self.gids)])

        # Large dictionaries dispatch on the first two classes. The second
        # class is lookahead so the nested lookup starts at the same glyph.
        prefixes = defaultdict(list)
        for rule in ordered:
            prefixes[rule[1][:2]].append(rule)
        dispatch = Rules(rules.classes)
        for prefix, entries in sorted(prefixes.items()):
            subset = Rules(rules.classes, rules.excluded_inputs)
            subset.rules = entries
            child = self.lookup(6, subset.subtables(self.gids))
            dispatch.add((), prefix[:1], prefix[1:], [(0, child)])
        return self.lookup(6, [*guards, *dispatch.subtables(self.gids)])

    def identifier_edges(self):
        alphabet = self.alphabet
        cmap = alphabet.cmap
        blocked = {g for cp, g in cmap.items() if chr(cp) in "@/\\_" or chr(cp).isdigit()}
        w = set().union(*(alphabet.raw.get(ch, {cmap[ord(ch)]}) for ch in "wW"))
        return blocked, [{cmap[ord(".")]}, w, w, w]

    def identifier_guards(self, candidates, digits=True, extra=()):
        blocked, www = self.identifier_edges()
        if not digits:
            blocked -= {g for cp, g in self.alphabet.cmap.items() if chr(cp).isdigit()}
        blocked.update(extra)
        letters = self.alphabet.continues
        for distance in range(12):
            inside = [letters] * distance
            yield self.contextual([*inside, blocked], candidates, [])
            yield self.contextual([], candidates, [*inside, blocked])
            yield self.contextual([*inside, *www], candidates, [])

    def foreign_guards(self, candidates, forms=set, extended=False):
        raw = self.alphabet.raw
        every = set(self.gids) - {".notdef"} - set(self.sentence_stops)
        signals = raw["ة"] | raw["إ"] | self.alphabet.ligatures.get("لإ", set())
        article = ({self.alphabet.cmap[ord("ا")]}, raw["ل"])
        # Tatweel joins to alef, so the article no longer starts with its isolated glyph.
        extended_article = (raw["ـ"], raw["ا"], raw["ل"])

        patterns = [((signals,), 24), (article, 16), (extended_article, 16)]
        if extended:
            brackets = {self.alphabet.cmap[ord(ch)] for ch in "﴿﴾"}
            patterns.extend([
                ((brackets,), 24),
                ((raw[" "], raw["ا"], raw["س"], raw["ت"], raw[" "]), 20),
                ((raw[" "], raw["ب"], raw["و"], raw["د"], raw[" "]), 20),
                ((raw[" "], raw["ا"], raw["ز"], raw[" "]), 20),
                ((raw[" "], raw["ف"], raw["ي"], raw[" "]), 20),
                ((raw["د"], raw["ڤ"], raw["ێ"], raw["ت"]), 20),
                ((raw["پ"], raw["ێ"], raw["د"], raw["ڤ"], raw["ی"]), 20),
                ((raw["د"], raw["ب"], raw["ێ"], raw["ژ"]), 20),
            ])
        yield from self.regional_guards(candidates, forms=forms)
        for signal, reach in patterns:
            # A tagged cue still supplies its original letters to older guards.
            signal = tuple(forms(gs) | {twin for twin, base in self.foreign.items() if base in gs}
                           for gs in signal)
            for distance in range(reach):
                between = [every] * distance
                yield self.contextual([*between, *reversed(signal)], candidates, [])
                yield self.contextual([], candidates, [*between, *signal])

    def classify_reh(self):
        alphabet = self.alphabet
        sources = alphabet.raw["ر"]
        letters = alphabet.continues - alphabet.raw[ZWNJ] - alphabet.raw["\u200d"]
        mapping = {g: self.put_glyph(f"initial.reh.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
                   for g in sorted(sources)}
        continues = alphabet.continues.union(mapping.values(), alphabet.raw["ـ"])
        controls = alphabet.raw[ZWNJ] if self.data["remove_zwnj"] else set()
        blocked = [self.contextual([continues - controls], sources, [])]
        if controls:
            blocked.append(self.contextual([controls, continues], sources, []))
        blocked.extend(self.foreign_guards(sources, extended=True))
        blocked.extend(self.rz_identifiers(sources))
        leading = {}
        if controls:
            leading = {g: self.put_glyph(f"leading.reh.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
                       for g in sorted(sources)}
            blocked.extend((
                self.contextual([controls], sources, [letters], self.single(leading)),
                self.contextual([controls], sources, []),
            ))
        action = self.single(mapping)
        lookup = self.joiner_context([
            *blocked, self.contextual([], sources, [letters], action),
            self.contextual([], sources, [alphabet.raw[ZWNJ], letters], action),
        ])
        for old, new in (*mapping.items(), *leading.items()):
            self.variants[new] = old
            alphabet.classes[new] = alphabet.key("ڕ")
            alphabet.continues.add(new)
        return [lookup], {new: (old, "ڕ") for old, new in mapping.items()}, {
            new: old for old, new in leading.items()
        }

    def rz_identifiers(self, candidates, digits=True):
        alphabet = self.alphabet
        yield from self.identifier_guards(candidates, digits, [alphabet.cmap[ord("#")]])
        letters = {g for cp, g in alphabet.cmap.items() if chr(cp).isalpha()} | alphabet.continues
        period = {alphabet.cmap[ord(".")]}
        for distance in range(12):
            inside = [alphabet.continues] * distance
            yield self.contextual([*inside, period, letters], candidates, [])
            yield self.contextual([], candidates, [*inside, period, letters])

    def joiner_context(self, subs, marks=()):
        if not self.data["remove_zwnj"] and not marks:
            return self.lookup(6, subs)
        keep = self.alphabet.raw[ZWNJ] | set(marks)
        return self.lookup(6, subs, 16, self.add_mark_set(keep))

    def mark_zwnj(self):
        alphabet = self.alphabet
        controls = alphabet.raw[ZWNJ]
        letters = alphabet.continues - controls - alphabet.raw["\u200d"] - alphabet.raw["ـ"]
        digits = {g for cp, g in alphabet.cmap.items() if chr(cp).isdigit()}
        anchors = letters | digits
        proof = {g for g, color in self.layers.items() if color in (0, 1)}
        action = self.multiple({
            g: [g, self.line(self.font["hmtx"][g][0], 1)] for g in sorted(anchors)
        }, 0)
        rules = [
            self.contextual([], anchors, [proof]),
            *self.foreign_guards(anchors, extended=True),
            *self.rz_identifiers(anchors, digits=False),
            self.contextual([], digits, [controls, letters], action),
            *self.identifier_guards(letters),
            self.contextual([], letters, [controls], action),
        ]
        for length in range(1, 5):
            before = [controls] * length
            rules.extend((
                self.contextual([*before, anchors], letters, []),
                self.contextual([*before, proof, anchors], letters, []),
            ))
        rules.append(self.contextual([controls], letters, [], action))
        mark = self.joiner_context(rules, proof)
        return self.joiner_context([
            self.contextual([], anchors, [controls], mark),
            self.contextual([controls], letters, [], mark),
        ], proof)

    def mid_contexts(self, positions, backwards, anchored, forms):
        """Translate letter positions to coverage, including shaped ligatures."""
        allowed = [set(self.alphabet.canonical(chars)) for chars in positions]
        if backwards:
            allowed.reverse()
        spellings = [
            (token[::-1] if backwards else token, self.alphabet.key(token))
            for token in self.alphabet.glyphs if token != " "
        ]

        @lru_cache(maxsize=None)
        def paths(i):
            if i == len(allowed):
                return [()]
            by_end = defaultdict(set)
            for letters, token in spellings:
                end = min(i + len(letters), len(allowed))
                if anchored and i + len(letters) > end:
                    continue
                if all(letter in group for letter, group in zip(letters, allowed[i:end])):
                    by_end[end].update(forms(token, anchored and end == len(allowed)))
            return [(first, *tail) for end, first in by_end.items() if first
                    for tail in paths(end)]

        return paths(0)

    def classify_mids(self):
        """Classify middle heh while preserving its old class within this lookup."""
        specs = self.data["code_mids"] if self.rtl else {}
        if not any(spec["contexts"] for spec in specs.values()):
            return [], {}, {}
        alphabet = self.alphabet
        begin, end, edges = self.boundaries(set(alphabet.classes.values()), "mid.edge")
        groups = {group: i for i, group in enumerate(sorted(self.by_class), 1)}
        classes = {g: groups[group] for group, gs in self.by_class.items() for g in gs}
        lookups = [begin, end]
        classify, mids, exempt, protected_stems = [], {}, {}, {}
        context_twins = defaultdict(set)
        original_forms = defaultdict(set)
        for glyph in classes:
            original_forms[edges.get(glyph, glyph)].add(glyph)
        endings = {g for (_, edge), gs in self.by_class.items() if edge & (END | SEQ_END)
                   for g in gs}
        starts = {g for (_, edge), gs in self.by_class.items() if edge & START for g in gs}

        def expanded(glyphs):
            # Keep the same edge and original letter after a substitution.
            return set(glyphs).union(*(context_twins.get(g, ()) for g in glyphs))

        def foreign_forms(glyphs):
            return expanded(set().union(*(original_forms.get(g, ()) for g in glyphs)))

        for char, spec in sorted(specs.items()):
            if not spec["contexts"]:
                continue
            sources = set().union(*(original_forms[g] for g in alphabet.raw[char]))
            eligible = sources - endings
            exceptions = sorted(set(spec.get("not_words", [])) | {PROTECTED[self.lang]})
            rows = {groups_ for word in exceptions for groups_, _ in self.layout(word, legacy=False, strict=False)
                    if all(group in groups for group in groups_)}
            protected = {
                g for row in rows for group in row
                for g in self.by_class[group] & eligible
            }
            protect = {}
            for g in sorted(protected):
                twin = self.put_glyph(f"mid.exempt.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
                protect[g] = twin
                exempt[twin] = edges.get(g, g)
                context_twins[g].add(twin)
            if protect:
                action = self.single(protect)
                exceptions_lookup = Rules(classes)
                for row in sorted(rows):
                    actions = [(i, action) for i, group in enumerate(row)
                               if self.by_class[group] & protected]
                    if actions:
                        exceptions_lookup.add((), tuple(groups[group] for group in row), (), actions)
                lookups.append(self.compile_red(exceptions_lookup))
            forced = {}
            if spec.get("stems"):
                stem_lookups, protected, forced = self.heh_stem_lookups(
                    spec, edges, context_twins, sources, starts, endings,
                )
                lookups.extend(stem_lookups)
                protected_stems.update(protected)
            mapping = {}
            for g in sorted(eligible | forced.keys()):
                g_source = forced.get(g, g)
                base = edges.get(g_source, g_source)
                twin = self.put_glyph(f"mid.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
                mapping[g] = twin
                mids[twin] = (base, spec["right"])
                context_twins[g].add(twin)
            classify.append((spec, mapping, eligible, forced))

        @lru_cache(maxsize=None)
        def forms(token, start_only):
            return expanded(set().union(*(gs for (key, edge), gs in self.by_class.items()
                                          if key == token and (not start_only or edge & START))))

        blocked = {g for control in (ZWNJ, "\u200d") for g in alphabet.raw[control]}
        subs = []
        for spec, mapping, eligible, forced in classify:
            subs.extend(self.foreign_guards(mapping, foreign_forms))
            subs.extend((self.contextual([blocked], mapping, []),
                         self.contextual([], mapping, [blocked])))
            action = self.single(mapping)
            if forced:
                subs.append(self.contextual([], forced, [], action))
            for before, after in spec["contexts"]:
                anchored = bool(before and before[0] == "^")
                back = self.mid_contexts(before[1:] if anchored else before, True, anchored, forms)
                ahead = self.mid_contexts(after, False, False, forms)
                here = starts & eligible if anchored and len(before) == 1 else eligible
                for left in back:
                    for right in ahead:
                        subs.append(self.contextual(left, here, right, action))
        restore_forced = {g: edges.get(base, base) for _, _, _, forced in classify for g, base in forced.items()}
        lookups.extend((self.joiner_context(subs), self.single(edges | exempt | restore_forced, 0)))
        for twin, (base, letter) in mids.items():
            self.variants[twin] = base
            alphabet.classes[twin] = alphabet.key(alphabet.canonical(letter))
            alphabet.continues.add(twin)
        for twin, base in protected_stems.items():
            self.variants[twin] = base
            alphabet.classes[twin] = alphabet.classes[base]
            alphabet.continues.add(twin)
        self.by_class.clear()
        return lookups, mids, protected_stems

    def heh_stem_lookups(self, spec, edges, twins, sources, starts, endings):
        """Recognize stem positions and a bounded nominal ending in separate passes."""
        alphabet = self.alphabet
        glyphs = defaultdict(set)
        for (key, _), forms in self.by_class.items():
            glyphs[key].update(forms)
        source_sets = {}
        for name, originals in (("real", sources), ("vowel", sources)):
            source_sets[name] = {
                g: self.put_glyph(f"stem.{name}.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
                for g in sorted(originals)
            }
        real, vowel = source_sets.values()

        def forms(key):
            gs = glyphs[key]
            return gs.union(*(twins.get(g, ()) for g in gs))

        def rows(word):
            for layout in alphabet.layouts(word, legacy=False, strict=False):
                yield [forms(key) | (forms(alphabet.key("ه")) if word[i:j] == "ە" else set())
                       for key, i, j, _ in layout], layout

        def chain(row, actions, back=(), ahead=()):
            sub = self.contextual(back, row[0], ahead)
            sub.InputCoverage.extend(coverage(gs, self.gids) for gs in row[1:])
            sub.SubstLookupRecord = [record(i, lk) for i, lk in actions]
            return sub

        restore_head = {}
        heads = set().union(*(row[0] for tail in spec["endings"] if tail for row, _ in rows(tail)))
        head = {
            g: self.put_glyph(f"stem.head.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
            for g in sorted(heads)
        }
        restore_head.update({twin: g for g, twin in head.items()})
        head_action = self.single(head)
        tag = []
        for tail in spec["endings"]:
            if tail:
                for row, _ in rows(tail):
                    row[-1] &= endings
                    if row[-1]:
                        tag.append(self.contextual([], row[0], row[1:], head_action))
        lookups = [self.lookup(6, tag)]

        start_forms = starts | {head[g] for g in starts if g in head}
        end_forms = endings | {head[g] for g in endings if g in head}
        head_forms = set(restore_head)
        tail_marks = {}
        stem_matches, open_matches = [], []

        def marked(gs):
            return gs | {head[g] for g in gs if g in head}

        @lru_cache(maxsize=None)
        def tail_action(gs, kind):
            action = {} if kind is None else (real, vowel)[kind]
            result = {}
            for g in gs:
                base = restore_head.get(g, g)
                output = action.get(base, base)
                if output not in tail_marks:
                    tail_marks[output] = self.put_glyph(
                        f"stem.tail.{self.gids[output]}", TTGlyphPen(None), glyph_class=1,
                    )
                result[g] = tail_marks[output]
            return self.single(result)

        position_maps = [{
            **action, **{head[g]: twin for g, twin in action.items() if g in head},
        } for action in (real, vowel)]
        position_actions = [self.single(action) for action in position_maps]
        stems = {(stem.replace(ZWNJ, ""), tuple(i - stem[:i].count(ZWNJ) for i in positions), limited)
                 if self.data["remove_zwnj"] else (stem, tuple(positions), limited)
                 for stem, positions, limited in spec["stems"]}
        for stem, positions, limited in sorted(stems, key=lambda row: (-len(row[0]), row)):
            for row, layout in rows(stem):
                row = [marked(gs) for gs in row]
                row[0] &= start_forms
                if not row[0]:
                    continue
                kinds = [0 if i in positions else 1 if stem[i:j] == "ە" else None
                         for _, i, j, _ in layout]
                actions = [(i, position_actions[kind]) for i, kind in enumerate(kinds[:-1])
                           if kind is not None]
                last = kinds[-1]
                tails = tail_action(tuple(sorted(row[-1])), last)
                actions.append((len(row) - 1, tails))
                if row[-1] & end_forms:
                    stem_matches.append(chain([*row[:-1], row[-1] & end_forms], actions))
                stem_matches.append(chain(row, actions, ahead=[head_forms]))
                if not limited:
                    open_matches.append(chain(row, actions))
        lookups.extend((self.lookup(6, stem_matches + open_matches), self.single(restore_head, 0)))

        normalize = []
        for tail in spec["endings"]:
            if "ە" in tail:
                for row, layout in rows(tail):
                    row[-1] &= endings
                    if row[-1]:
                        actions = [(i, position_actions[1]) for i, (_, start, end, _) in enumerate(layout)
                                   if tail[start:end] == "ە"]
                        normalize.append(chain(row, actions, back=[set(tail_marks.values())]))
        lookups.extend((self.lookup(6, normalize), self.single({twin: g for g, twin in tail_marks.items()}, 0)))
        for g in sources:
            twins[g].update((real[g], vowel[g]))
        return lookups, {twin: edges.get(g, g) for g, twin in real.items()}, {
            twin: g for g, twin in vowel.items()
        }

    def mark_mids(self, mids):
        if not mids:
            return []
        red = {g for g, color in self.layers.items() if color == 0}
        mapping = {}
        for twin, (base, letter) in sorted(mids.items()):
            width = self.font["hmtx"][base][0]
            glyphs = [twin, self.line(width, 0)]
            if self.notes:
                glyphs.append(self.note(round(width / 80) * 40, letter))
            mapping[twin] = glyphs
        action = self.multiple(mapping, 0)
        marks = self.add_mark_set(red)
        rules = [self.contextual([], mids, [red])] if red else []
        rules.extend(self.identifier_guards(mids))
        rules.append(self.contextual([], mids, [], action))
        return [self.lookup(6, rules, 16, marks)]

    def classify_finals(self, legacy=False):
        """Temporarily give eligible word-final glyphs their correction's class."""
        specs = self.data["code_finals"] if self.rtl else {}
        if not specs and not legacy:
            return [], {}
        alphabet = self.alphabet
        raw = alphabet.raw
        if legacy:
            specs = {"ه": specs.get("ه", {})}
        classes = defaultdict(set)
        for glyph, token in alphabet.classes.items():
            original = self.variants.get(glyph, glyph)
            classes[alphabet.classes.get(original, token)].add(glyph)

        def glyph_layouts(word):
            for layout in alphabet.layouts(word, strict=False):
                yield [classes[token] for token, *_rest in layout]

        # Tag only the starts needed to distinguish whole-word exceptions from suffixes.
        exceptions = {
            char: [layout for word in spec.get("not_words", []) for layout in glyph_layouts(word)]
            for char, spec in sorted(specs.items())
        }
        persian = list(glyph_layouts("خانه")) if "ه" in specs and not legacy else []
        firsts = set().union(*(row[0] for rows in (*exceptions.values(), persian) for row in rows))
        start = {
            g: self.put_glyph(f"{'sequence' if legacy else 'final'}.start.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
            for g in sorted(firsts)
        }
        continues = alphabet.continues.union(start.values())
        lookups = []
        if start:
            lookups.append(self.lookup(6, [
                self.contextual([continues], firsts, []),
                self.contextual([], firsts, [], self.single(start)),
            ]))

        def forms(glyphs):
            return glyphs | {start[g] for g in glyphs if g in start}

        def exception(row, here, ahead):
            if len(row) == 1:
                return self.contextual([], here & {start[g] for g in row[0]}, ahead)
            back = [*(forms(gs) for gs in reversed(row[1:-1])), {start[g] for g in row[0]}]
            return self.contextual(back, here & forms(row[-1]), ahead)

        finals, classify = {}, []
        for char, spec in sorted(specs.items()):
            here = forms(raw[char])
            trailing = [raw[ZWNJ]] if legacy else []
            if not legacy:
                classify.append(self.contextual([], here, [continues]))
            for previous in spec.get("not_after", []):
                for row in glyph_layouts(previous):
                    classify.append(self.contextual([forms(gs) for gs in reversed(row)], here, trailing))
                ligatures = set().union(*(classes[alphabet.key(word)] for word in alphabet.ligatures
                                          if word.endswith(alphabet.canonical(previous))))
                if ligatures:
                    classify.append(self.contextual([forms(ligatures)], here, trailing))
                for seq in alphabet.sequences[alphabet.canonical(previous)]:
                    row = [raw["ه"] if token == "ه" else classes[alphabet.key(token)] for token in seq]
                    classify.append(self.contextual([forms(gs) for gs in reversed(row)], here, trailing))
            classify.extend(exception(row, here, trailing) for row in exceptions[char])
            if persian and char == "ه":
                ahead = [raw[" "], forms(raw["م"]), forms(raw["ن"])]
                classify.extend(exception(row, here, ahead) for row in persian)
            classify.extend(self.foreign_guards(here, forms))
            token = "ه" + ZWNJ if legacy else alphabet.key(alphabet.canonical(spec["right"]))
            mapping = {}
            for glyph in sorted(raw[char]):
                prefix = "sequence" if legacy else "final"
                twin = self.put_glyph(f"{prefix}.{self.gids[glyph]}", TTGlyphPen(None), glyph_class=1)
                finals[twin] = glyph
                self.variants[twin] = glyph
                alphabet.classes[twin] = token
                alphabet.continues.add(twin)
                mapping[glyph] = twin
                if glyph in start:
                    mapping[start[glyph]] = twin
            classify.append(self.contextual([], here, trailing, self.single(mapping)))
        lookups.append(self.joiner_context(classify))
        if start:
            lookups.append(self.single({twin: glyph for glyph, twin in start.items()}, 0))
        return lookups, finals

    def classify_heh_sequence(self):
        """Distinguish ه + ZWNJ from the real h written with ھ."""
        alphabet = self.alphabet
        raw = alphabet.raw
        source = ("ه", ZWNJ)
        sequences = [
            choices for choices in alphabet.sequences.values() if source in choices
        ] if self.rtl else []
        if not sequences:
            return [], {}
        token = "ه" + ZWNJ
        alphabet.keys[token] = token
        lookups, glyphs = self.classify_finals(legacy=True)
        for choices in sequences:
            choices[choices.index(source)] = (token, ZWNJ)
        return lookups, glyphs

    def blue_rules(self, finals):
        raw = self.alphabet.raw
        data = self.data
        def forms(char):
            glyphs = raw.get(char, {self.alphabet.cmap.get(ord(char))}) - {None}
            if not self.rtl:
                key = self.alphabet.case_key(char)
                for variant in (char.upper(), char.lower()):
                    if self.alphabet.case_key(variant) == key:
                        glyphs |= raw.get(variant, set())
            return glyphs

        sequences = [
            [forms(ch) for ch in seq]
            for seq, _ in sorted(data["code_seqs"], key=lambda pair: -len(pair[0]))
            if not (self.rtl and seq == "ه" + ZWNJ)
        ]
        sequences = [seq for seq in sequences if seq and all(seq)]
        direct = [forms(char) for char in sorted(data["codes"]) if char != "ھ"]
        candidates = sequences + [[gs] for gs in direct if gs]
        if finals:
            candidates.append([set(finals)])
        if not candidates:
            return []
        codes = set().union(*(seq[0] for seq in candidates))
        lookup = self.multiple({
            g: [g, self.line(self.font["hmtx"][finals.get(g, g)][0], 1)] for g in sorted(codes)
        }, 0)
        red = {g for g, color in self.layers.items() if color == 0}
        # Ignore vowel marks, but keep the prooflines visible to this lookup.
        blocked = [self.contextual([], codes, [red])] if red else []
        marks = None
        if self.rtl:
            marks = self.add_mark_set(red)
            blocked.extend(self.foreign_guards(codes))
        blocked.extend(self.identifier_guards(codes))
        blocked.extend(self.contextual([], seq[0], seq[1:], lookup) for seq in candidates)
        return [self.lookup(6, blocked, 16 if self.rtl else 0, marks)]

    def fit_late_ligatures(self):
        """Fit calt's lines to Arabic glyphs combined by HarfBuzz's later liga stage."""
        records = self.gsub.FeatureList.FeatureRecord
        arabic_scripts = {"DFLT", "arab"}
        features = {
            i for script in self.gsub.ScriptList.ScriptRecord if script.ScriptTag in arabic_scripts
            for system in [script.Script.DefaultLangSys, *(r.LangSys for r in script.Script.LangSysRecord)]
            if system is not None for i in system.FeatureIndex if records[i].FeatureTag == "liga"
        }
        source_lookups = self.gsub.LookupList.Lookup
        combined = {}
        red = {g for g, color in self.layers.items() if color == 0}
        if not red:
            return
        proofable = set().union(*self.alphabet.ligatures.values())
        for i in sorted(features):
            for index in records[i].Feature.LookupListIndex:
                lookup = source_lookups[index]
                if lookup.LookupType != 4:
                    continue
                for sub in lookup.SubTable:
                    for first, ligatures in sub.ligatures.items():
                        for lig in ligatures:
                            if lig.LigGlyph in proofable:
                                combined[lig.LigGlyph] = first
                if not lookup.LookupFlag & (8 | 16):
                    lookup.LookupFlag |= 16
                    lookup.MarkFilteringSet = self.mark_filter
        if not combined:
            return
        hmtx = self.font["hmtx"]
        adjust = []
        if self.note_positions:
            shifts = []
            note_marks = self.add_mark_set(red | self.note_positions.keys())
            for glyph, first in sorted(combined.items()):
                dx = hmtx[glyph][0] - hmtx[first][0]
                mapping = {}
                for name in sorted(self.notes_by_base[first]):
                    x, letter, option = self.note_positions[name]
                    if letter:
                        mapping[name] = self.note(x + dx, letter, None if option is None else option + dx)
                    else:
                        mapping[name] = self.bow(x + dx, option)
                if mapping:
                    shift = self.single(mapping, 0)
                    shifts.append(self.contextual([red, {glyph}], mapping, [red], shift))
            if shifts:
                adjust.append(self.lookup(6, shifts, 16, note_marks))
        # OpenType MultipleSubst cannot delete glyphs. Hide redundant lines
        # with an empty, zero-advance mark that later lookups ignore.
        hidden = self.put_glyph("proof.hidden", TTGlyphPen(None))
        hide = self.single(dict.fromkeys(sorted(red), hidden), 0)
        marks = self.add_mark_set(red)
        ligatures = set(combined)
        # Component marks have distinct ligature attachments. Match only one mark
        # as input and use backtrack context to find the other marks.
        trim = self.lookup(6, [self.contextual([red, ligatures], red, [], hide)], 16, marks)
        widths = defaultdict(set)
        for g in ligatures:
            widths[self.font["hmtx"][g][0]].add(g)
        fits = []
        for width, glyphs in sorted(widths.items()):
            line = self.line(width, 0)
            fit = self.single({g: line for g in sorted(red)}, 0)
            fits.append(self.contextual([glyphs], red, [], fit))
        repair = self.lookup(6, fits, 16, marks)
        for i in features:
            records[i].Feature.LookupListIndex.extend((*adjust, trim, repair))
            records[i].Feature.LookupCount = len(records[i].Feature.LookupListIndex)

    def ignore_separators(self):
        """Temporarily distinguish punctuation and elongation from word letters."""
        raw = self.alphabet.raw
        if self.rtl:
            sources = raw["ـ"]
        else:
            sources = raw["'"] | raw["’"]
        mapping = {
            glyph: self.put_glyph(f"separator.{self.gids[glyph]}", TTGlyphPen(None),
                                  glyph_class=3 if self.rtl else 1)
            for glyph in sorted(sources)
        }
        if self.rtl:
            lookups = [self.single(mapping, 0)]
        else:
            letters = self.alphabet.continues - sources
            lookups = [self.lookup(6, [
                self.contextual([letters], sources, [letters]),
                self.contextual([], sources, [], self.single(mapping)),
            ])]
        return lookups, {g: source for source, g in mapping.items()}

    def finish(self):
        drop = self.rtl and self.data["remove_zwnj"]
        if drop:
            for glyph in self.alphabet.raw[ZWNJ]:
                self.glyph_class[glyph] = 3
        self.sentence_stops = {}
        stops = []
        if self.rtl:
            mapping = {self.alphabet.cmap[ord(char)]: self.put_glyph(f"sentence.{ord(char)}", TTGlyphPen(None),
                                                                  glyph_class=1) for char in SENTENCE_END}
            self.sentence_stops = {twin: glyph for glyph, twin in mapping.items()}
            stops = [self.lookup(6, [self.contextual([], mapping, [self.alphabet.raw[" "]],
                                                   self.single(mapping))])]
        language, self.foreign = self.language_cues()
        early_joins = self.red_rules(early=True) if self.data["regional"].get("join") else []
        ta_lookups, local_ta = self.classify_ta()
        initial, rehs, leading = self.classify_reh() if self.rtl and self.data["initial_reh"] else ([], {}, {})
        separators, restore_separators = self.ignore_separators()
        mid_lookups, mids, stem_protected = self.classify_mids()
        if self.rtl and mids:
            mid_lookups = separators + mid_lookups + [self.single(restore_separators, 0)]
        classify, finals = self.classify_finals()
        sequence_lookups, sequences = self.classify_heh_sequence()
        if drop:
            for twin in sequences:
                self.alphabet.classes[twin] = self.alphabet.key("ە")
            for choices in self.alphabet.sequences.values():
                choices[:] = [seq for seq in choices if seq != ("ه" + ZWNJ, ZWNJ)]
            self.alphabet.layouts.cache_clear()
        blue = finals | sequences
        mids.update(rehs)
        mids.update(local_ta)
        restored = blue | stem_protected | leading | {twin: base for twin, (base, _) in mids.items()}
        lookups = stops + language + early_joins + ta_lookups + initial + mid_lookups + classify + sequence_lookups + self.red_rules()
        if local_ta:
            red = {g for g, color in self.layers.items() if color == 0}
            mapping = {base: twin for twin, (base, _) in local_ta.items()}
            lookups.append(self.lookup(6, [self.contextual([], mapping, [red], self.single(mapping))],
                                       16, self.add_mark_set(red)))
        lookups.extend(self.mark_mids(mids))
        code_lookups = self.blue_rules(blue)
        lookups.extend(code_lookups)
        if restored:
            lookups.append(self.single(restored, 0))
        if drop:
            lookups.append(self.mark_zwnj())
        if self.foreign:
            lookups.append(self.single(self.foreign, 0))
        if self.sentence_stops:
            lookups.append(self.single(self.sentence_stops, 0))
        if lookups:
            if not self.rtl:
                lookups = separators + lookups + [self.single(restore_separators, 0)]
            install_calt(self.gsub, self.lang, lookups, code_lookups)
        if self.layers:
            if self.rtl:
                self.fit_late_ligatures()
            f = self.font
            f["COLR"] = buildCOLR({g: [(g, c)] for g, c in self.layers.items()},
                                  version=0, glyphMap=f.getReverseGlyphMap(rebuild=True))
            f["CPAL"] = buildCPAL([
                [(0.86, 0.10, 0.10, 1), (0.10, 0.42, 0.90, 1), (0.02, 0.50, 0.25, 1)],
                [(1, 0.42, 0.38, 1), (0.45, 0.70, 1, 1), (0.40, 0.85, 0.55, 1)],
            ])
            # New marks must not interrupt pair positioning or mark attachment.
            for lookup in f["GPOS"].table.LookupList.Lookup:
                if not lookup.LookupFlag & (8 | 16):
                    lookup.LookupFlag |= 16
                    lookup.MarkFilteringSet = self.mark_filter
            bottom = min(f["glyf"][g].yMin for g in self.layers)
            f["OS/2"].usWinDescent = max(f["OS/2"].usWinDescent, -bottom)
            f["OS/2"].sTypoDescender = min(f["OS/2"].sTypoDescender, bottom)
            f["hhea"].descent = min(f["hhea"].descent, bottom)


def install_calt(gsub, lang, lookups, code_lookups):
    records = gsub.FeatureList.FeatureRecord
    original = next(i for i, rec in enumerate(records) if rec.FeatureTag == "calt")
    added = original + 1
    variants = [lookups]
    if lang == "kmr" and code_lookups:
        # locl maps cedilla and comma-below spellings to the same glyph in
        # Romanian and Moldavian. Their code points are no longer distinguishable.
        variants.append([i for i in lookups if i not in code_lookups])
    for index, variant in enumerate(variants, added):
        feature = copy.deepcopy(records[original])
        feature.Feature.LookupListIndex += variant
        feature.Feature.LookupCount = len(feature.Feature.LookupListIndex)
        records.insert(index, feature)
    gsub.FeatureList.FeatureCount = len(records)
    for script in gsub.ScriptList.ScriptRecord:
        is_target = script.ScriptTag in ("DFLT", SCRIPTS[lang])
        systems = script.Script.LangSysRecord
        for system in [script.Script.DefaultLangSys, *(r.LangSys for r in systems)]:
            if system is not None:
                system.FeatureIndex = [i + len(variants) * (i > original) for i in system.FeatureIndex]
                if system.ReqFeatureIndex != 0xFFFF and system.ReqFeatureIndex > original:
                    system.ReqFeatureIndex += len(variants)
        if script.ScriptTag == SCRIPTS[lang]:
            existing = {r.LangSysTag for r in systems}
            for tag in sorted(OPT_OUT[lang] - existing):
                system = ot.LangSysRecord()
                system.LangSysTag = tag
                system.LangSys = copy.deepcopy(script.Script.DefaultLangSys)
                systems.append(system)
            systems.sort(key=lambda r: r.LangSysTag)
            script.Script.LangSysCount = len(systems)
        if is_target:
            active = [("", script.Script.DefaultLangSys)]
            active.extend((r.LangSysTag, r.LangSys) for r in systems if r.LangSysTag not in OPT_OUT[lang])
            for tag, system in active:
                if system is None:
                    continue
                localized = len(variants) > 1 and tag in LATIN_LOCALIZED_CODES
                system.FeatureIndex = sorted({i for i in system.FeatureIndex if i != original}
                                             | {added + localized})
                system.FeatureCount = len(system.FeatureIndex)


def add_latin_components(font):
    """Keep decomposed text in one CoreText run and compose available bases."""
    cmap = font.getBestCmap()
    glyf, hmtx = font["glyf"], font["hmtx"]
    gdef = font["GDEF"].table.GlyphClassDef.classDefs
    new = {}

    def add(name, parts, advance, kind):
        pen = TTGlyphPen(font.getGlyphSet())
        for glyph, x, y in parts:
            pen.addComponent(glyph, (1, 0, 0, 1, x, y))
        glyf[name] = pen.glyph()
        glyf[name].recalcBounds(glyf)
        hmtx[name] = (advance, glyf[name].xMin)
        gdef[name] = kind

    marks = {0x302: "circumflex", 0x308: "dieresis", 0x326: "commaaccent", 0x327: "cedilla"}
    for cp, source in marks.items():
        if cp not in cmap:
            name = f"comb.{cp:04X}"
            add(name, [(source, -hmtx[source][0] // 2, 0)], 0, 3)
            new[cp] = name
    for char in "ḧḦ":
        cp = ord(char)
        if cp not in cmap:
            base = "h" if char.islower() else "H"
            model = glyf["hcircumflex" if base == "h" else "Hcircumflex"].components
            width = hmtx[base][0]
            mark_width = hmtx["dieresis"][0]
            name = f"uni{cp:04X}"
            add(name, [(base, 0, 0), ("dieresis", (width - mark_width) // 2, model[1].y)], width, 1)
            new[cp] = name
    for sub in font["cmap"].tables:
        if sub.isUnicode() and sub.format != 14:
            sub.cmap.update(new)
    cmap = font.getBestCmap()
    gsub = font["GSUB"].table
    indices = {i for rec in gsub.FeatureList.FeatureRecord if rec.FeatureTag == "ccmp"
               for i in rec.Feature.LookupListIndex}
    compose = next(sub for i in sorted(indices) for sub in gsub.LookupList.Lookup[i].SubTable
                   if hasattr(sub, "ligatures"))
    for cp, glyph in sorted(cmap.items()):
        parts = tuple(map(ord, unicodedata.normalize("NFD", chr(cp))))
        if len(parts) != 2 or parts[1] not in new or parts[0] not in cmap:
            continue
        first, second = (cmap[part] for part in parts)
        ligature = ot.Ligature()
        ligature.Component = [second]
        ligature.CompCount, ligature.LigGlyph = 2, glyph
        compose.ligatures.setdefault(first, []).append(ligature)
    font.getReverseGlyphMap(rebuild=True)


def build(lang, notes, rules, out):
    data = json.loads(rules.read_text(encoding="utf-8"))
    data = {key: data.get(key, default) for key, default in (
        ("codes", {}), ("code_seqs", []), ("code_finals", {}), ("code_mids", {}), ("wrong", {}), ("near", []),
        ("join_next", {}), ("join_prev", {}), ("initial_reh", False), ("remove_zwnj", False),
        ("regional", {}), ("wrong_lowercase", []), ("near_prefer_left", {}), ("near_between", []),
    )}
    font = TTFont(SOURCE, recalcTimestamp=False)
    if lang == "kmr":
        add_latin_components(font)
    name = family(lang, notes)
    basename = product(lang, notes)
    names = font["name"]
    for name_id, value in {
        1: name, 2: "Regular", 3: f"{VERSION};BEHE;{basename}",
        4: name + " Regular", 5: f"Version {VERSION}", 6: basename, 16: name, 17: "Regular",
    }.items():
        names.setName(value, name_id, 3, 1, 0x409)
        names.setName(value, name_id, 1, 0, 0)
    font["head"].fontRevision = float(VERSION)
    Engine(font, lang, data, notes).finish()
    out.mkdir(parents=True, exist_ok=True)
    ttf, web = (out / f"{basename}.{suffix}" for suffix in ("ttf", "woff2"))
    font.save(ttf)
    # FontTools uses Brotli's slowest preset by default. Compress the compiled TTF
    # with a bounded preset so large rule sets do not dominate build time.
    brotli = woff2.brotli
    woff2.brotli = SimpleNamespace(**vars(brotli))
    try:
        woff2.brotli.compress = partial(brotli.compress, quality=8)
        woff2.compress(ttf, web)
        if lang == "ckb" and not notes and web.stat().st_size >= 950_000:
            woff2.brotli.compress = partial(brotli.compress, quality=10)
            woff2.compress(ttf, web)
    finally:
        woff2.brotli = brotli
    for path in (ttf, web):
        print(f"{path} ({path.stat().st_size:,} bytes)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lang", choices=FAMILIES)
    parser.add_argument("--notes", action="store_true")
    parser.add_argument("--rules", type=Path)
    parser.add_argument("--out", type=Path, default=HERE / "fonts")
    args = parser.parse_args()
    build(args.lang, args.notes, args.rules or HERE / f"rules/{args.lang}.json", args.out)


if __name__ == "__main__":
    main()
