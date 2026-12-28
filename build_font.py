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
from itertools import product as combinations
from pathlib import Path
from types import SimpleNamespace

import regex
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

    def __init__(self, classes):
        self.classes = classes
        self.rules = []

    def add(self, back, word, ahead, actions):
        self.rules.append((back, word, ahead, actions))

    def subtables(self, gids):
        for start in range(0, len(self.rules), CHUNK):
            sets = defaultdict(list)
            used = set()
            for back, word, ahead, actions in self.rules[start:start + CHUNK]:
                used.update((*back, *word, *ahead))
                rule = ot.ChainSubClassRule()
                rule.Backtrack, rule.Input, rule.LookAhead = back, word[1:], ahead
                rule.SubstLookupRecord = [record(pos, lk) for pos, lk in actions]
                sets[word[0]].append(rule)
            sub = ot.ChainContextSubst()
            sub.Format = 2
            sub.Coverage = coverage((g for g, c in self.classes.items() if c in sets), gids)
            definitions = ot.ClassDef()
            definitions.classDefs = {g: c for g, c in self.classes.items() if c in used}
            sub.BacktrackClassDef = sub.InputClassDef = sub.LookAheadClassDef = definitions
            sub.ChainSubClassSet = [None] * (max(sets) + 1)
            for index, group in sets.items():
                ruleset = ot.ChainSubClassSet()
                ruleset.ChainSubClassRule = group
                sub.ChainSubClassSet[index] = ruleset
            yield sub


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

        begin = self.lookup(6, [
            self.contextual([continues.union(start.values())], matched, []),
            self.contextual([], matched, [], self.single(start)),
        ])
        next_glyph = continues.union(start.values())
        finish_rules = []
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
    def note(self, x, letter):
        glyph = self.glyphset[self.alphabet.cmap[ord(letter)]]
        bounds, pen = BoundsPen(self.glyphset), TTGlyphPen(None)
        glyph.draw(bounds)
        if bounds.bounds is None:
            return None
        x0, _, x1, top = bounds.bounds
        size = NOTE_SIZE
        transformed = TransformPen(pen, (size, 0, 0, size, x - size * (x0 + x1) / 2,
                                         NOTE_TOP - size * top))
        drawing = DecomposingRecordingPen(self.glyphset)
        glyph.draw(drawing)
        drawing.replay(transformed)
        name = f"note.{len(self.layers)}.{ord(letter):04X}"
        self.layers[name] = 2
        self.note_positions[name] = (x, letter)
        return self.put_glyph(name, pen)

    @lru_cache(maxsize=None)
    def bow(self, x):
        radius = self.font["hmtx"]["space"][0] / 2 + 140
        y, thickness, depth = LINE_Y - 95, 76, 260
        pen = TTGlyphPen(None)
        pen.moveTo((round(x - radius), y))
        pen.lineTo((round(x - radius + thickness), y))
        pen.qCurveTo((round(x), y - depth + thickness), (round(x + radius - thickness), y))
        pen.lineTo((round(x + radius), y))
        pen.qCurveTo((round(x), y - depth - thickness), (round(x - radius), y))
        pen.closePath()
        name = f"note.arc.{len(self.layers)}"
        self.note_positions[name] = (x, None)
        self.layers[name] = 2
        return self.put_glyph(name, pen)

    def writer(self, groups, note=None):
        mapping = {}
        for group in groups:
            for glyph in sorted(self.by_class[group]):
                original = self.variants.get(glyph, glyph)
                width = self.font["hmtx"][original][0]
                result = [glyph, self.line(width, 0)]
                if note:
                    direction = -1 if self.rtl else 1
                    if note in ("next", "prev"):
                        half = self.font["hmtx"]["space"][0] / 2
                        x = direction * (half if note == "next" else -width - half)
                        extra = self.bow(x)
                    else:
                        letter, place, shift = note
                        upper = letter.upper()
                        if original in self.alphabet.upper and len(upper) == 1:
                            letter = upper if ord(upper) in self.alphabet.cmap else letter
                        x = width * (place if self.rtl else place - 1) + shift
                        extra = self.note(round(x / 40) * 40, letter)
                    if extra:
                        self.notes_by_base[original].add(extra)
                        result.append(extra)
                mapping[glyph] = result
        return self.multiple(mapping)

    def red_specs(self):
        d = self.data
        for word, right in sorted(d["wrong"].items()):
            yield "", word, "", right, None
        for side, neighbor, word, right in sorted(d["near"]):
            before, after = (neighbor, "") if side == "before" else ("", neighbor)
            yield before, word, after, right, None
        for word, neighbors in sorted(d["join_next"].items()):
            for neighbor in sorted(neighbors):
                yield "", word, neighbor, "", "next"
        for word, neighbors in sorted(d["join_prev"].items()):
            for neighbor in sorted(neighbors):
                yield neighbor, word, "", "", "prev"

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

    def red_rules(self):
        specs = sorted((spec for spec in self.red_specs() if spec[1].lower() != PROTECTED[self.lang]),
                       key=lambda spec: (
            -sum(map(len, spec[:3])), -len(spec[1]), spec[4] is None, spec[:4],
        ))
        if not specs:
            return []
        tokens = {
            token for spec in specs for word in spec[:3] if word
            for layout in self.alphabet.layouts(word) for token, *_rest in layout
        }
        begin, finish, restore = self.boundaries(tokens)
        groups = {group: i for i, group in enumerate(sorted(self.by_class), 1)}
        classes = {g: groups[group] for group, glyphs in self.by_class.items() for g in glyphs}
        space = groups.get((" ", 0))
        if space is None:
            space = len(groups) + 1
            classes["space"] = space
        rules = Rules(classes)
        red = self.writer(tuple(g for g in sorted(groups) if g[0] != " "))
        seen = set()
        written = defaultdict(set)
        for prev, word, next_, right, bow in specs:
            corrections = fix_notes(word, right, self.rtl) if self.notes else {}
            for target, layout in self.layout(word):
                actions = []
                last_visible = max(i for i, part in enumerate(layout) if part[3])
                for pos, (_, start, end, visible) in reversed(list(enumerate(layout))):
                    if not visible or target[pos][0] == " ":
                        continue
                    options = [(i, corrections[i]) for i in range(start, end) if i in corrections]
                    note = None
                    if len(options) == 1:
                        i, (letter, place, shift) = options[0]
                        if ord(letter) in self.alphabet.cmap:
                            offset = end - 1 - i if self.rtl else i - start
                            note = (letter, (offset + place) / (end - start), shift)
                    if self.notes and bow and pos == (0 if bow == "prev" else last_visible):
                        note = bow
                    if pos == 0 or note:
                        actions.append((pos, note))
                for before, _ in self.layout(prev):
                    for after, _ in self.layout(next_):
                        back = (space, *(groups[g] for g in reversed(before))) if before else ()
                        ahead = (space, *(groups[g] for g in after)) if after else ()
                        match = (back, tuple(groups[g] for g in target), ahead)
                        if match not in seen:
                            rules.add(*match, actions)
                            seen.add(match)
                            for pos, note in actions:
                                if note:
                                    written[note].add(target[pos])
        writers = {note: self.writer(tuple(sorted(uses)), note) for note, uses in written.items()}
        rules.rules = [
            (back, word, ahead, [(pos, writers.get(note, red)) for pos, note in actions])
            for back, word, ahead, actions in rules.rules
        ]
        red_lookup = self.compile_red(rules)
        extend = self.extend_lines(red)
        return [begin, finish, red_lookup, extend, self.single(restore, 0)]

    def extend_lines(self, writer):
        """Continue a matched word's line until its marked boundary."""
        controls = self.alphabet.raw[ZWNJ] | self.alphabet.raw["\u200d"]
        continuing = {
            glyph for (token, edge), forms in self.by_class.items() if not edge & START
            for glyph in forms if token != " " and glyph not in controls
        }
        red = {g for g, color in self.layers.items() if color == 0}
        marks = self.add_mark_set(red | (set() if self.rtl else self.source_marks))
        return self.lookup(6, [
            self.contextual([], continuing, [red]),
            self.contextual([red], continuing, [], writer),
            self.contextual([controls, red], continuing, [], writer),
        ], 16, marks)

    def compile_red(self, rules):
        ordered = sorted(rules.rules, key=lambda rule: rule[1][0])
        if len(ordered) <= 4 * CHUNK:
            rules.rules = ordered
            return self.lookup(6, rules.subtables(self.gids))

        # Large dictionaries dispatch on the first two classes. The second
        # class is lookahead so the nested lookup starts at the same glyph.
        prefixes = defaultdict(list)
        for rule in ordered:
            prefixes[rule[1][:2]].append(rule)
        dispatch = Rules(rules.classes)
        for prefix, entries in sorted(prefixes.items()):
            subset = Rules(rules.classes)
            subset.rules = entries
            child = self.lookup(6, subset.subtables(self.gids))
            dispatch.add((), prefix[:1], prefix[1:], [(0, child)])
        return self.lookup(6, dispatch.subtables(self.gids))

    def foreign_guards(self, candidates, forms=set):
        raw = self.alphabet.raw
        every = set(self.gids) - {".notdef"}
        signals = raw["ة"] | raw["إ"] | self.alphabet.ligatures.get("لإ", set())
        article = ({self.alphabet.cmap[ord("ا")]}, raw["ل"])
        # Tatweel joins to alef, so the article no longer starts with its isolated glyph.
        extended_article = (raw["ـ"], raw["ا"], raw["ل"])

        for signal, reach in (((signals,), 24), (article, 16), (extended_article, 16)):
            signal = tuple(map(forms, signal))
            for distance in range(reach):
                between = [every] * distance
                yield self.contextual([*between, *reversed(signal)], candidates, [])
                yield self.contextual([], candidates, [*between, *signal])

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
            return [], {}
        alphabet = self.alphabet
        begin, end, edges = self.boundaries(set(alphabet.classes.values()), "mid.edge")
        groups = {group: i for i, group in enumerate(sorted(self.by_class), 1)}
        classes = {g: groups[group] for group, gs in self.by_class.items() for g in gs}
        lookups = [begin, end]
        classify, mids, exempt = [], {}, {}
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
            mapping = {}
            for g in sorted(eligible):
                base = edges.get(g, g)
                twin = self.put_glyph(f"mid.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
                mapping[g] = twin
                mids[twin] = (base, spec["right"])
                context_twins[g].add(twin)
            classify.append((spec, mapping))

        @lru_cache(maxsize=None)
        def forms(token, start_only):
            return expanded(set().union(*(gs for (key, edge), gs in self.by_class.items()
                                          if key == token and (not start_only or edge & START))))

        blocked = {g for control in (ZWNJ, "\u200d") for g in alphabet.raw[control]}
        subs = []
        for spec, mapping in classify:
            subs.extend(self.foreign_guards(mapping, foreign_forms))
            subs.extend((self.contextual([blocked], mapping, []),
                         self.contextual([], mapping, [blocked])))
            action = self.single(mapping)
            for before, after in spec["contexts"]:
                anchored = bool(before and before[0] == "^")
                back = self.mid_contexts(before[1:] if anchored else before, True, anchored, forms)
                ahead = self.mid_contexts(after, False, False, forms)
                here = starts & mapping.keys() if anchored and len(before) == 1 else mapping
                for left in back:
                    for right in ahead:
                        subs.append(self.contextual(left, here, right, action))
        lookups.extend((self.lookup(6, subs), self.single(edges | exempt, 0)))
        for twin, (base, letter) in mids.items():
            self.variants[twin] = base
            alphabet.classes[twin] = alphabet.key(alphabet.canonical(letter))
            alphabet.continues.add(twin)
        self.by_class.clear()
        return lookups, mids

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
        rules.append(self.contextual([], mids, [], action))
        return [self.lookup(6, rules, 16, marks)]

    def classify_finals(self):
        """Temporarily give eligible word-final glyphs their correction's class."""
        specs = self.data["code_finals"] if self.rtl else {}
        if not specs:
            return [], {}
        alphabet = self.alphabet
        raw = alphabet.raw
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
        persian = list(glyph_layouts("خانه")) if "ه" in specs else []
        firsts = set().union(*(row[0] for rows in (*exceptions.values(), persian) for row in rows))
        start = {
            g: self.put_glyph(f"final.start.{self.gids[g]}", TTGlyphPen(None), glyph_class=1)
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
            classify.append(self.contextual([], here, [continues]))
            for previous in spec.get("not_after", []):
                for row in glyph_layouts(previous):
                    classify.append(self.contextual([forms(gs) for gs in reversed(row)], here, []))
                for seq in alphabet.sequences[alphabet.canonical(previous)]:
                    row = [raw["ه"] if token == "ه" else classes[alphabet.key(token)] for token in seq]
                    classify.append(self.contextual([forms(gs) for gs in reversed(row)], here, []))
            classify.extend(exception(row, here, []) for row in exceptions[char])
            if char == "ه":
                ahead = [raw[" "], forms(raw["م"]), forms(raw["ن"])]
                classify.extend(exception(row, here, ahead) for row in persian)
            classify.extend(self.foreign_guards(here, forms))
            token = alphabet.key(alphabet.canonical(spec["right"]))
            mapping = {}
            for glyph in sorted(raw[char]):
                twin = self.put_glyph(f"final.{self.gids[glyph]}", TTGlyphPen(None), glyph_class=1)
                finals[twin] = glyph
                self.variants[twin] = glyph
                alphabet.classes[twin] = token
                alphabet.continues.add(twin)
                mapping[glyph] = twin
                if glyph in start:
                    mapping[start[glyph]] = twin
            classify.append(self.contextual([], here, [], self.single(mapping)))
        lookups.append(self.lookup(6, classify))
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
        for choices in sequences:
            choices[choices.index(source)] = (token, ZWNJ)
        mapping = {}
        for glyph in sorted(raw["ه"]):
            twin = self.put_glyph(f"sequence.{self.gids[glyph]}", TTGlyphPen(None), glyph_class=1)
            mapping[glyph] = twin
            self.variants[twin] = glyph
            alphabet.classes[twin] = token
            alphabet.continues.add(twin)
        lookup = self.lookup(6, [
            *self.foreign_guards(mapping),
            self.contextual([], mapping, [raw[ZWNJ]], self.single(mapping)),
        ])
        return [lookup], {twin: glyph for glyph, twin in mapping.items()}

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
                    x, letter = self.note_positions[name]
                    mapping[name] = self.note(x + dx, letter) if letter else self.bow(x + dx)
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

    def finish(self):
        mid_lookups, mids = self.classify_mids()
        classify, finals = self.classify_finals()
        sequence_lookups, sequences = self.classify_heh_sequence()
        blue = finals | sequences
        restored = blue | {twin: base for twin, (base, _) in mids.items()}
        lookups = mid_lookups + classify + sequence_lookups + self.red_rules() + self.mark_mids(mids)
        code_lookups = self.blue_rules(blue)
        lookups.extend(code_lookups)
        if restored:
            lookups.append(self.single(restored, 0))
        if lookups:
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


def build(lang, notes, rules, out):
    data = json.loads(rules.read_text(encoding="utf-8"))
    data = {key: data.get(key, default) for key, default in (
        ("codes", {}), ("code_seqs", []), ("code_finals", {}), ("code_mids", {}), ("wrong", {}), ("near", []),
        ("join_next", {}), ("join_prev", {}),
    )}
    font = TTFont(SOURCE, recalcTimestamp=False)
    name = family(lang, notes)
    basename = product(lang, notes)
    names = font["name"]
    for name_id, value in {
        1: name, 2: "Regular", 3: f"1.000;BEHE;{basename}",
        4: name + " Regular", 5: "Version 1.000", 6: basename, 16: name, 17: "Regular",
    }.items():
        names.setName(value, name_id, 3, 1, 0x409)
        names.setName(value, name_id, 1, 0, 0)
    font["head"].fontRevision = 1.0
    Engine(font, lang, data, notes).finish()
    out.mkdir(parents=True, exist_ok=True)
    ttf, web = (out / f"{basename}.{suffix}" for suffix in ("ttf", "woff2"))
    font.save(ttf)
    # FontTools uses Brotli's slowest preset by default. Compress the compiled TTF
    # with a bounded preset so large rule sets do not dominate build time.
    brotli = woff2.brotli
    woff2.brotli = SimpleNamespace(**vars(brotli))
    woff2.brotli.compress = partial(brotli.compress, quality=8)
    try:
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
