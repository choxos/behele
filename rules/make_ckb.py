#!/usr/bin/env python3
"""Build rules/ckb.json from data/counts-ckb.json and data/inputs.

The lexical inputs are KurdishHunspell ckb-Arab, the Hazm list from
Ghalatyab, and AyaSpell ar.dic. See rules/fetch.sh and THIRD_PARTY.md for
revisions. The Windows Central Kurdish keyboard layout supplies key positions.
Hunspell uses the installed library or an explicit --hunspell path.
data/ckb-hunspell-cache.json is a disposable lookup cache.
"""

import argparse
from collections import Counter, defaultdict
import ctypes
from functools import cache
import hashlib
from itertools import combinations
import json
from pathlib import Path
import re
import unicodedata

from hunspell_library import load_hunspell

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
INPUTS = DATA / "inputs"
DICTIONARY = INPUTS / "ckb-Arab"
HAZM = INPUTS / "hazm-words.dat"
ARABIC = INPUTS / "ar.dic"
CACHE = DATA / "ckb-hunspell-cache.json"

CODES = dict(zip("يىك", "ییک"))
SEQ = "ه\u200c"
CANON = str.maketrans(CODES | {"ھ": "ه", "ـ": None, **dict.fromkeys("ًٌٍَُِّْٰ")})
ALPHABET = "ئابپتجچحخدرڕزژسشعغفڤقکگلڵمنهەوۆیێ"
WORD = re.compile(f"[{ALPHABET}]+")
LETTER_ERRORS = dict(zip("ڕڵۆێ", "رلوی"))
LETTER_ADDITIONS = {plain: marked for marked, plain in LETTER_ERRORS.items()}
RANKED_SLIPS = (
    "missing ۆ", "added ۆ", "missing ێ", "added ێ", "omitted ە",
    "single و", "double و", "missing ڕ", "added ڕ", "missing ڵ", "added ڵ",
    "ا for ە", "single ی", "double ی",
)
SLIP_ORDER = {kind: i for i, kind in enumerate(RANKED_SLIPS)}
TRUSTED_SLIPS = {"missing ۆ", "missing ێ", "missing ڵ", "missing ڕ", "single و", "omitted ە"}
REVIEWED_REAL_FORMS = {
    "ببی": "subjunctive of being",
    "بڵی": "subjunctive of saying in the second person",
    "بڵین": "first-person plural of saying",
    "بینن": "verb of seeing",
    "نەبیت": "negative second-person form of being",
    "هەبیت": "second-person form of existing",
    "پێکهاتی": "second-person inflection of پێکهاتن",
    "بردم": "first-person past of carrying or taking",
    "کۆبووە": "completed form of the shorter verb کۆبوون",
    "گەشی": "nominal or adjectival inflection of گەش",
    "هەلە": "nominal predicate of هەل, an opportunity",
    "گشتە": "inflected form of گشت",
    "ماوی": "remaining, as well as a name and a possible dropped vowel",
    "زنجیری": "adjective or inflection of زنجیر",
    "سەرچاوی": "adjective formed from سەرچاو",
    "ژماری": "inflection of counting",
    "ڕێژی": "inflection of pouring",
    "خەلاتی": "inflection of the word for a reward under a conventional variant",
    "خوی": "independent place name",
    "سلیمانی": "surname of Soleimani as well as a spelling of the city",
    "گۆرەپانی": "inflected proper name in the lexicon",
    "قاسملو": "surname spelling used alongside قاسملوو",
    "ئەحمد": "conventional spelling of a personal name",
    "محمەد": "conventional spelling of a personal name",
    "عەبدوللا": "conventional spelling of a personal name",
    "عەبدوڵلا": "conventional spelling of a personal name",
    "کەناڵ": "independent lexical spelling for channel",
    "خالە": "nominal predicate of خال, a maternal uncle or mole",
    "خالێکی": "indefinite inflection of خال, a maternal uncle or mole",
    "شارەکی": "adjective formed from شار",
    "سەرەکییەکی": "indefinite form of سەرەکی",
    "مابووە": "completed form of the shorter verb مان",
    "داووم": "first-person perfect of giving",
    "دوناڵد": "transliteration of the name Donald",
    "لەندن": "transliteration of London",
    "ئەردوغان": "transliteration of the surname Erdoğan",
    "ئینترنێت": "established Internet loan spelling",
}
REVIEWED_NEIGHBORS = (
    ("before", "دیت", "دێت", ("پێک", "بەکار", "بەدی", "بەدەست")),
    ("before", "دین", "دێن", ("پێک", "بەکار")),
    ("before", "نیو", "نێو", ("خستە", "دەخاتە", "بخاتە", "هاتە", "کەوتە", "دەکەوێتە",
                            "چووە", "بچێتە", "دەچێتە", "بچنە", "دەچنە", "چوونە")),
    ("before", "بکڕێت", "بکرێت", ("دروست", "دابین")),
    ("after", "نیو", "نێو", ("لیستی",)),
)
FOREIGN_ERRORS = {
    "س": "صث", "ز": "ضظذ", "ت": "ط", "ە": "ة", "ۆ": "ؤ", "و": "ؤ",
}
KEY_ROWS = ("قوەرتیئحۆپ", "اسدفگهژکل", "زخجڤبنم")
BESIDE = defaultdict(set)
for row in KEY_ROWS:
    for a, b in zip(row, row[1:]):
        BESIDE[a].add(b)
        BESIDE[b].add(a)

PREFIXES = ("دە", "نا", "نە", "ب", "ئە")
ENDINGS = ("تر", "ترین", "ەکان", "ەکە", "یش")
FREE_BOUNDARIES = ("و", "لە", "بە", "بۆ", "تا", "لەگەڵ")
MIN_DOMAINS = 5
EMPTY = (0, 0, 0)
DEMO_BAD, DEMO_GOOD = "بێهەلە", "بێهەڵە"


def canonical(word):
    return unicodedata.normalize("NFC", word).translate(CANON).replace(SEQ, "ە")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    staged = path.with_name(path.name + ".tmp")
    with staged.open("w", encoding="utf-8") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    staged.replace(path)


def dictionary_words(path, hunspell=False):
    words = set()
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.startswith("#") or not line.strip():
                continue
            fields = line.strip().split()
            spelling = fields[0].split("/", 1)[0] if hunspell else fields[0]
            if spelling.isalpha():
                words.add(canonical(spelling))
    return words


class HunspellBatch:
    """Share one dictionary handle and cache across both generation phases."""

    def __init__(self, library, prefix, cache):
        paths = [prefix.with_suffix(ext) for ext in (".aff", ".dic")]
        self.engine, library_signature = load_hunspell(library)
        self.signature = None
        self.cache = cache
        self.results = {}
        if library_signature is not None:
            dictionary_signatures = [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
            self.signature = ":".join([library_signature, *dictionary_signatures])
            saved = read_json(cache) if cache.exists() else {}
            if saved.get("dictionary") == self.signature:
                self.results = saved["words"]
        self.engine.Hunspell_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        self.engine.Hunspell_create.restype = ctypes.c_void_p
        self.engine.Hunspell_spell.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        self.engine.Hunspell_spell.restype = ctypes.c_int
        self.engine.Hunspell_destroy.argtypes = [ctypes.c_void_p]
        self.engine.Hunspell_destroy.restype = None
        descriptions = ctypes.POINTER(ctypes.POINTER(ctypes.c_char_p))
        self.engine.Hunspell_analyze.argtypes = [ctypes.c_void_p, descriptions, ctypes.c_char_p]
        self.engine.Hunspell_analyze.restype = ctypes.c_int
        self.engine.Hunspell_free_list.argtypes = [ctypes.c_void_p, descriptions, ctypes.c_int]
        self.engine.Hunspell_free_list.restype = None
        self.handle = self.engine.Hunspell_create(*(str(p).encode() for p in paths))
        if not self.handle:
            raise RuntimeError("Could not load KurdishHunspell")

    def check(self, words):
        for word in words - self.results.keys():
            self.results[word] = bool(self.engine.Hunspell_spell(self.handle, word.encode()))
        return {word for word in words if self.results[word]}

    def analyses(self, word):
        rows = ctypes.POINTER(ctypes.c_char_p)()
        count = self.engine.Hunspell_analyze(self.handle, ctypes.byref(rows), word.encode())
        try:
            return tuple(rows[i].decode() for i in range(count))
        finally:
            if count:
                self.engine.Hunspell_free_list(self.handle, ctypes.byref(rows), count)

    def close(self):
        self.engine.Hunspell_destroy(self.handle)
        if self.signature is not None:
            write_json(self.cache, {"dictionary": self.signature, "words": dict(sorted(self.results.items()))})


def initial_alternate(word):
    if word.startswith(("ر", "ڕ")):
        return ("ڕ" if word[0] == "ر" else "ر") + word[1:]
    return word


def regular_variants(word):
    for i, char in enumerate(word):
        start, end = word[:i], word[i + 1:]
        if char in LETTER_ERRORS and (i or char != "ڕ"):
            yield start + LETTER_ERRORS[char] + end, f"missing {char}"
        if char in LETTER_ADDITIONS and (i or char != "ر"):
            marked = LETTER_ADDITIONS[char]
            yield start + marked + end, f"added {marked}"
        for other in FOREIGN_ERRORS.get(char, ""):
            yield start + other + end, f"loan {other}"
        if char in "وی":
            if end.startswith(char):
                yield start + end, f"single {char}"
            elif not start.endswith(char):
                yield start + char + char + end, f"double {char}"
        if char == "ە" and i and end:
            yield start + end, "omitted ە"
            yield start + "ا" + end, "ا for ە"
    if word.startswith(("ئا", "ئە", "ئێ", "ئۆ", "ئو", "ئی")):
        yield word[1:], "initial ئ"
    if word.startswith("ئا"):
        for replacement in "آأإ":
            yield replacement + word[2:], f"initial {replacement}"


def trusted_variants(word):
    edits = []
    marks = {}
    for i, char in enumerate(word):
        if char in LETTER_ERRORS and (i or char != "ڕ"):
            marks[i] = LETTER_ERRORS[char]
            edits.append((i, marks[i], f"missing {char}"))
        elif char == "و" and word[i + 1:i + 2] == "و":
            edits.append((i, "", "single و"))
        elif char == "ە" and 0 < i < len(word) - 1:
            edits.append((i, "", "omitted ە"))
    for i, replacement, kind in edits:
        yield word[:i] + replacement + word[i + 1:], kind
    for (i, first, _), (j, second, _) in combinations(edits, 2):
        if j == i + 1 and first == second == "" and word[i:j + 1] == "وو":
            continue
        yield word[:i] + first + word[i + 1:j] + second + word[j + 1:], "two trusted slips"
    if len(marks) > 2:
        yield "".join(marks.get(i, char) for i, char in enumerate(word)), "all marks omitted"


def trusted_candidates(uni, roots, observed):
    """Return candidates meeting the edited and web ratios before lexical review."""
    candidates = defaultdict(set)
    for good, (wiki, web, _) in uni.items():
        if wiki < 20 or not 3 <= len(good) <= 20 or not WORD.fullmatch(good):
            continue
        for bad, kind in trusted_variants(good):
            if len(bad) < 3 or bad.endswith("ه") or bad not in observed:
                continue
            alternate = initial_alternate(bad)
            for form in {bad, alternate}:
                bad_wiki, bad_web, _ = uni.get(form, EMPTY)
                if bad_wiki * (300 if form in roots else 60) > wiki or bad_web * 5 > web:
                    break
            else:
                candidates[bad].add((good, kind))
    return candidates

def typing_variants(word):
    for i, char in enumerate(word):
        start, end = word[:i], word[i + 1:]
        if start and end:
            yield start + end, "key omission"
        if char not in "ەهوی" and not start.endswith(char) and not end.startswith(char):
            yield start + char + char + end, "key double"
        if end and char != end[0]:
            yield start + end[0] + char + end[1:], "key transpose"
        for other in BESIDE[char]:
            yield start + other + end, "key neighbor"


VOWELS = "اەۆێ"
AMBIGUOUS = "وی"
CONSONANTS = "".join(c for c in ALPHABET if c not in VOWELS + AMBIGUOUS + "ئه")
MID_CONTEXTS = (
    (("ئ",), (ALPHABET + "ءآأإؤةثذصضطظ",)),
    ((CONSONANTS,), (CONSONANTS,)),
    ((CONSONANTS,), (AMBIGUOUS,)),
    ((AMBIGUOUS,), (CONSONANTS + AMBIGUOUS,)),
    (("^", "ه"), (CONSONANTS + AMBIGUOUS,)),
    ((CONSONANTS + AMBIGUOUS,), ("ه", VOWELS + AMBIGUOUS)),
)


def mid_matches(word, index, left, right):
    before = ("^" + word[:index])[-len(left):]
    after = word[index + 1:index + 1 + len(right)]
    return (len(before) == len(left) and len(after) == len(right)
            and all(c in allowed for c, allowed in zip(before, left))
            and all(c in allowed for c, allowed in zip(after, right)))


def derive_heh(uni, roots, foreign, engine):
    observed = {word for word in uni if "ه" in word and len(word) <= 24 and word.isalpha()}
    targets = {word for word, (wiki, web, hosts) in uni.items()
               if "ە" in word and len(word) <= 24 and WORD.fullmatch(word)
               and (wiki or web >= 30 and hosts >= 8)}
    heh_roots = {word for word in roots if "ه" in word}
    accepted = engine.check(observed | targets | heh_roots)
    compared = observed | heh_roots
    all_forms = defaultdict(set)
    for good in targets:
        sites = [i for i, c in enumerate(good) if c == "ە" and i]
        for n in range(1, len(sites) + 1):
            for edits in combinations(sites, n):
                chars = list(good)
                for i in edits:
                    chars[i] = "ه"
                bad = "".join(chars)
                if bad in compared:
                    all_forms[bad].add(good)
                alternate = initial_alternate(bad)
                if alternate != bad and alternate in compared:
                    all_forms[alternate].add(good)

    protected, related, wiki_alternate = {}, {}, {}
    for word in compared:
        wiki, web, _ = uni.get(word, EMPTY)
        candidates = all_forms.get(word, ())
        best = max(candidates, key=lambda w: (*uni[w][:2], w), default="")
        other_wiki, other_web, _ = uni.get(best, EMPTY)
        wiki_alternate[word] = best
        edited_family = False
        if wiki <= 1 and best in accepted and word.count("ه") >= 2:
            for trim in range(1, min(4, len(word) - 2)):
                if word[-trim:] != best[-trim:]:
                    break
                source, target = word[:-trim], best[:-trim]
                sw, sv, _ = uni.get(source, EMPTY)
                tw, tv, _ = uni.get(target, EMPTY)
                if (source in roots and target in roots and sw <= 1
                        and tw >= max(30, 30 * sw) and tv >= sv):
                    edited_family = True
                    break
        # The dictionary includes a few heh spellings that compete with an
        # overwhelmingly dominant, established Kurdish vowel spelling.
        dominated = (edited_family or (wiki <= 1 and other_wiki >= max(8, wiki * 12) and best in accepted
                      and (other_web >= 20 or other_wiki >= 40)
                      and (not wiki or other_web >= 3 * web))
                     or (wiki < 20 and other_wiki >= max(45, 3 * wiki)
                         and (len(word) <= 2 or other_web >= 3 * web)))
        if word in accepted and not dominated:
            protected[word] = "KurdishHunspell"
        elif wiki >= (50 if len(word) <= 2 else 4 if word in foreign else 6) and (
            wiki * (5 if wiki >= 10 else 2) >= other_wiki
        ):
            protected[word] = "edited Kurdish Wikipedia use"
        elif len(word) > 2 and word in foreign and wiki >= 2 and not other_wiki:
            protected[word] = "foreign word attested in Kurdish Wikipedia without a vowel alternative"
        else:
            plausible = {
                good for good in candidates
                if (good in accepted or uni[good][0] >= 6 and uni[good][2] >= 4)
                and (edited_family and good == best or uni[good][0] >= max(2, wiki * 5)
                     or not wiki and good in accepted and uni[good][1] >= 30)
            }
            if plausible:
                top = max(plausible, key=lambda w: (*uni[w][:2], w))
                tw, tv, _ = uni[top]
                related[word] = {w for w in plausible if w == top
                                 or tw < 12 * max(1, uni[w][0]) or tv < 4 * max(1, uni[w][1])}

    def context_sites(word):
        return [i for i in range(len(word) - 1) if word[i] == "ه"
                and any(mid_matches(word, i, *context) for context in MID_CONTEXTS)]

    middle_protected = {word for word in protected if context_sites(word)}
    not_after = ["ا", "ە"]
    finals = {word: reason for word, reason in protected.items()
              if word.endswith("ه") and word[-2:-1] not in not_after}
    finals["ه"] = "isolated letter, no preceding letter"

    replacements, residual, residual_support = {}, defaultdict(set), Counter()
    stats = [[0] * 8 for _ in range(len(MID_CONTEXTS) + 1)]
    for word in observed:
        wiki, web, _ = uni[word]
        choices = related.get(word, ())
        indices = [] if word in middle_protected else context_sites(word)
        for i in range(len(word) - 1):
            if word[i] != "ه":
                continue
            for j, context in enumerate((*MID_CONTEXTS, (("^",), (CONSONANTS,)))):
                if not mid_matches(word, i, *context):
                    continue
                row = stats[j]
                if word in protected:
                    row[2] += wiki
                    row[3] += web
                    row[6] += 1
                elif choices and all(c[i] == "ە" for c in choices):
                    row[0] += wiki
                    row[1] += web
                    row[7] += 1
                else:
                    row[4] += wiki
                    row[5] += web
        if word.endswith("ه") and word[-2:-1] not in not_after and word not in finals:
            if WORD.fullmatch(word):
                indices.append(len(word) - 1)
        chars = list(word)
        for i in indices:
            chars[i] = "ە"
        runtime = "".join(chars)
        consistent = {good for good in choices if all(good[i] == "ە" for i in indices)}
        chosen = next(iter(consistent)) if len(consistent) == 1 else runtime
        normalized = (word[0] + chosen[1:] if chosen[0] in "رڕ" and word[0] in "رڕ" else chosen)
        if word != normalized:
            replacements[word] = normalized
        if (runtime != normalized and "ه" in runtime[:-1]
                and (uni.get(chosen, EMPTY)[0] >= 6 or uni.get(chosen, EMPTY)[1] >= 120)
                and (web >= 8 or wiki)):
            residual[runtime].add(normalized)
            residual_support[runtime] += web + 4 * wiki

    final_rules = {"right": "ە", "not_after": not_after, "not_words": sorted(finals)}
    mid_rules = {"right": "ە", "contexts": MID_CONTEXTS, "not_words": sorted(middle_protected)}
    diagnostics = {
        "context_columns": ["known vowel wiki", "known vowel web", "protected wiki", "protected web",
                            "unresolved wiki", "unresolved web", "protected types", "known vowel types"],
        "context_evidence": [[*context, row] for context, row in zip(
            (*MID_CONTEXTS, (("^",), (CONSONANTS,))), stats
        )],
        "final_protection": {
            word: [reason, uni.get(word, EMPTY), uni.get(wiki_alternate.get(word), EMPTY)]
            for word, reason in sorted(finals.items())
        },
        "middle_protection": {
            word: [protected[word], uni.get(word, EMPTY), uni.get(wiki_alternate.get(word), EMPTY)]
            for word in sorted(middle_protected)
        },
    }
    return final_rules, mid_rules, replacements, residual, residual_support, diagnostics


def fold_counts(uni, pairs, replacements):
    unigrams = dict(uni)
    for word, target in replacements.items():
        # Read the source rows from the original counts so chains apply once.
        unigrams.pop(word, None)

    def accumulate(table, key, row):
        old = table.get(key)
        if old is None:
            table[key] = row
        else:
            # Distinct hosts can overlap. Their maximum is a valid lower bound.
            table[key] = (old[0] + row[0], old[1] + row[1], max(old[2], row[2]))

    for word, target in replacements.items():
        accumulate(unigrams, target, uni[word])
    folded_pairs = {}
    for phrase, row in pairs.items():
        left, _, right = phrase.partition(" ")
        a, b = replacements.get(left, left), replacements.get(right, right)
        accumulate(folded_pairs, a + " " + b, row)
    return unigrams, folded_pairs


def build(counts, dictionary, arabic_path, engine, max_wrong):
    persian = dictionary_words(HAZM)
    arabic = dictionary_words(arabic_path, hunspell=True)
    foreign = persian | arabic
    roots = dictionary_words(dictionary.with_suffix(".dic"), hunspell=True)
    final_rules, mid_rules, replacements, residual, _, heh_details = derive_heh(
        counts["uni"], roots, foreign, engine
    )
    uni, pairs = fold_counts(counts["uni"], counts["pairs"], replacements)

    def count(word):
        return uni.get(word, EMPTY)

    def score(word):
        wiki, web, _ = count(word)
        return 4 * wiki + web

    def independent(word):
        wiki, web, domains = count(word)
        return wiki >= 15 and web >= 100 and domains >= 12

    def rarer(bad, good, wiki_ratio, web_ratio):
        aw, av, ad = count(bad)
        bw, bv, bd = count(good)
        return (
            (not aw or aw * wiki_ratio <= bw)
            and (not av or av * web_ratio <= bv)
            and (ad < 4 or ad * 2 <= bd or av * web_ratio * 3 <= bv)
        )

    def well_formed(word):
        return 2 <= len(word) <= 20 and bool(WORD.fullmatch(word))

    vocabulary = {word for word, (wiki, web, domains) in uni.items() if well_formed(word)
                  and wiki + web >= 20 and (wiki >= 2 or domains >= MIN_DOMAINS)}
    accepted_vocabulary = engine.check(vocabulary)
    known = {w for w in vocabulary if w in accepted_vocabulary or independent(w)}
    trusted = trusted_candidates(uni, roots, {w for w, (_, web, _) in uni.items() if web})
    prospects = defaultdict(set)
    checked = set()
    opportunities = Counter()

    def wiki_clear(bad, good):
        bw = count(good)[0]
        aw = max(count(bad)[0], count(initial_alternate(bad))[0])
        return bw >= 50 and aw * 200 < bw

    @cache
    def stems(word):
        analyses = engine.analyses(word)
        return ({token.removesuffix(":ts") for row in analyses
                 for token in row.split() if token.endswith(":ts")}
                | {lemma for row in analyses for lemma in re.findall(f"lem:([{ALPHABET}]+)", row)})

    def real_inflection(bad, good):
        source = stems(bad)
        target = stems(good)
        if source & target:
            return True
        competing = max((count(stem)[0] for stem in target), default=0)
        return any(stem in roots and count(stem)[0] >= max(3, competing / 20)
                   for stem in source)

    def plausible(bad, good, kind):
        if bad == good or initial_alternate(bad) == good or bad.endswith("ه"):
            return False
        if len(bad) < (2 if kind == "initial ئ" else 3):
            return False
        if bad in foreign or initial_alternate(bad) in foreign:
            return False
        # A second common word or a conventional initial reh form is evidence
        # against a whole-word rule, even if the dictionary missed it.
        if independent(bad) or bad in replacements:
            return False
        if independent(initial_alternate(bad)) and initial_alternate(bad) != bad:
            return False
        if kind in SLIP_ORDER:
            # Final ê is a productive nominal suffix, including in Kurmanji
            # names embedded in Sorani. Do not infer an izafe replacement.
            if kind == "added ێ" and bad.endswith("ێ") and bad[:-1] in known:
                return False
            if wiki_clear(bad, good):
                return True
            # A small canonical word can contribute unseen slips. For less
            # certain observed spellings, require a clear web imbalance too.
            return (not count(bad)[0] and not count(initial_alternate(bad))[0]
                    and good in accepted_vocabulary and rarer(bad, good, 1, 10))
        if not count(bad)[0] and not count(initial_alternate(bad))[0] and good in accepted_vocabulary:
            if kind.startswith("key "):
                return rarer(bad, good, 1, 25) and (kind != "key neighbor" or bad in uni)
            if kind != "ا for ە" and not kind.startswith(("loan ", "initial آ", "initial أ", "initial إ")):
                return rarer(bad, good, 1, 10)
        wiki, web, hosts = count(good)
        if wiki < 25 and (web < 130 or hosts < MIN_DOMAINS):
            return False
        if kind.startswith("key "):
            return score(good) >= 900 and bad in uni and rarer(bad, good, 250, 200)
        if kind.startswith(("loan ", "initial آ", "initial أ", "initial إ")):
            return bad in uni and rarer(bad, good, 12, 8)
        if kind in ("omitted ە", "ا for ە") or kind.startswith(("single ", "double ")):
            return rarer(bad, good, 30, 18) and (
                bad in uni or kind == "omitted ە" and good not in foreign and score(good) >= 1600
            )
        return rarer(bad, good, 25, 12)

    for good in known:
        available = set()
        for bad, kind in regular_variants(good):
            if kind in SLIP_ORDER and len(bad) >= 3:
                available.add(kind)
            if plausible(bad, good, kind):
                prospects[bad].add((good, kind))
            if kind.startswith("loan "):
                for i, char in enumerate(bad):
                    if char in LETTER_ERRORS and (i or char != "ڕ"):
                        combined = bad[:i] + LETTER_ERRORS[char] + bad[i + 1:]
                        if combined in uni and plausible(combined, good, kind):
                            prospects[combined].add((good, kind))
        for kind in available:
            opportunities[kind] += count(good)[1]
        if len(good) >= 5 or len(good) == 4 and score(good) >= 100:
            for bad, kind in typing_variants(good):
                if plausible(bad, good, kind):
                    prospects[bad].add((good, kind))

    # The only possible run-together rules have a preposition at the boundary
    # and are well attested as separate words in both corpora.
    joined_candidates = {}
    for phrase, evidence in pairs.items():
        left, space, right = phrase.partition(" ")
        if left not in FREE_BOUNDARIES or not space or not WORD.fullmatch(right):
            continue
        bad = left + right
        if not (bad not in foreign and evidence[0] >= 6 and evidence[1] >= 40 and evidence[2] >= 6):
            continue
        if bad not in uni and (evidence[0] < 35 or evidence[1] < 120 or evidence[2] < 15):
            continue
        if count(bad)[0] * 60 <= evidence[0] and count(bad)[1] * 10 <= evidence[1]:
            joined_candidates.setdefault(bad, set()).add(phrase)
            checked.update((left, right, bad))

    # All attested slips take part in process learning. Bound the unseen
    # shortlist before consulting the lexicon to keep a clean build tractable.
    unseen_types = defaultdict(list)
    for bad, options in prospects.items():
        if bad not in uni:
            for kind in {kind for _, kind in options}:
                best = max(score(good) for good, k in options if k == kind)
                unseen_types[kind].append((-best, len(bad), bad))
    shortlisted = set().union(*(
        {bad for _, _, bad in sorted(bucket)[:max_wrong if kind in SLIP_ORDER else 2000]}
        for kind, bucket in unseen_types.items()
    ))
    for bad in set(prospects) - uni.keys() - shortlisted:
        del prospects[bad]
    checked.update(prospects)
    checked.update(trusted)
    checked.update(residual)
    checked.update(initial_alternate(word) for word in checked.copy())
    accepted = engine.check(checked)
    # Proper names and their inflections admit more transliteration variation.
    # Morphological tags come from Hunspell rather than inferred suffix removal.
    names = {word for word in accepted_vocabulary if any("po:propn" in row for row in engine.analyses(word))}

    # Treat a word as unsafe to mark when it consists of two independently
    # attested short words. Permit only explicitly measured boundary rules.
    def possible_compound(word):
        return any(
            word[:i] in known and word[i:] in known
            for i in range(2, len(word) - 1)
        )

    def trusted_option(bad, good):
        # Sorani marks person with یت/ێت or ین/ێن, including before enclitics.
        # Hunspell sometimes misses the valid ی form of a conjugated verb.
        verb = any("po:verb" in row.split() for row in engine.analyses(good))
        ending = re.search(r"ێ[تن](?:ەوە|ە|یش)?$", good)
        person = good[:ending.start()] + "ی" + good[ending.start() + 1:] if ending else good
        if (ending and bad == person and (verb or "دە" in good[:-2]
                or good.startswith(("نە", "نا", "هەب", "بب", "بک", "بگ")))):
            return False
        if good.startswith("دە") and (verb or ending or re.fullmatch(r"دە.{1,2}ەن", good)):
            if bad in {"د" + good[2:], "د" + person[2:]}:
                return False  # Badini present prefix د
        if good.endswith("ەوە") and bad == good[:-2]:
            return False  # The shorter verb can have its own completed form.
        if bad in foreign and count(bad)[0] >= 100:
            return False
        return not (bad in names and good in names)

    # Learn which processes recur across distinct stems and domains.
    support = Counter()
    slip_tokens = Counter()
    affix_overrides = set()
    proposed = {}
    for bad, candidates in prospects.items():
        alternate = initial_alternate(bad)
        if possible_compound(bad) or any(w in roots and sum(count(w)[:2]) for w in (bad, alternate)):
            continue
        veto = bool({bad, alternate} & accepted)
        candidates = {(good, kind) for good, kind in candidates if good in known
                      and not (good in names and count(bad)[0] and (
                          kind.startswith(("key ", "single ", "double ", "missing "))
                          or kind in ("omitted ە", "ا for ە")
                      ))}
        if veto:
            strict = {(good, kind) for good, kind in candidates if kind in SLIP_ORDER
                      and wiki_clear(bad, good) and not real_inflection(bad, good)}
            if len({good for good, _ in strict}) != 1:
                continue
            candidates = strict
            affix_overrides.add(bad)
        if candidates:
            proposed[bad] = candidates
            if count(bad)[1] and (count(bad)[0] or count(bad)[2] >= 2):
                support.update({kind for _, kind in candidates})
                evidenced = {(good, kind) for good, kind in candidates
                             if kind in SLIP_ORDER and wiki_clear(bad, good)}
                if bad not in trusted and len({good for good, _ in evidenced}) == 1:
                    share = count(bad)[1] / len(evidenced)
                    for _, kind in evidenced:
                        slip_tokens[kind] += share

    # Trust the edited contrast for common slips, even when Hunspell can
    # construct the token or it is widespread in unedited text.
    trusted_options = {}
    for bad, options in trusted.items():
        if bad in REVIEWED_REAL_FORMS or any(not trusted_option(bad, good) for good, _ in options):
            proposed.pop(bad, None)
            continue
        trusted_options[bad] = options
        proposed[bad] = options
        kinds = {kind for _, kind in options}
        if len({good for good, _ in options}) == 1:
            for kind in kinds & TRUSTED_SLIPS:
                slip_tokens[kind] += count(bad)[1] / len(kinds)

    rates = {kind: slip_tokens[kind] / max(1, opportunities[kind]) for kind in RANKED_SLIPS}

    # Find plausible one-letter rivals among common words, including rivals
    # outside the selected error processes.
    shapes = defaultdict(set)
    for word in known:
        if score(word) >= 350:
            for i in range(len(word)):
                shapes[word[:i], word[i + 1:]].add(word)

    wrong, classes = {}, {}
    for bad, options in proposed.items():
        if bad in REVIEWED_REAL_FORMS or bad.endswith(("مانن", "تانن", "یانن")):
            continue
        options = {
            (good, kind) for good, kind in options
            if (bad in trusted_options or support[kind] >= (3 if kind.startswith(("initial ", "loan ")) else 8))
            and not (kind == "key neighbor" and bad.endswith("ت") and good == bad[:-1] + "ی")
        }
        fixes = {good for good, _ in options}
        if not fixes:
            continue
        if len(fixes) != 1:
            wrong[bad] = ""
        else:
            good = next(iter(fixes))
            rivals = {rival for i in range(len(bad)) for rival in shapes.get(
                (bad[:i], bad[i + 1:]), ()
            )}
            kinds = {kind for _, kind in options}
            systematic = bad in trusted_options or any(kind.startswith("missing ") for kind in kinds)
            unclear = not systematic and any(
                score(rival) * 2 >= score(good) for rival in rivals - {good}
            )
            wrong[bad] = "" if unclear else good
        classes[bad] = sorted({kind for _, kind in options})
    for bad, phrases in joined_candidates.items():
        options = {phrase for phrase in phrases if all(word in known or word == "و" for word in phrase.split())}
        if bad not in accepted and len(options) == 1:
            spaced = next(iter(options))
            if bad in wrong and wrong[bad] != spaced:
                wrong[bad] = ""
            else:
                wrong[bad] = spaced
            classes.setdefault(bad, []).append("closed compound")

    for bad, fixes in residual.items():
        if bad not in accepted and not possible_compound(bad):
            if bad in wrong and wrong[bad] not in fixes:
                fixes.add(wrong[bad])
            wrong[bad] = next(iter(fixes)) if len(fixes) == 1 else ""
            classes.setdefault(bad, []).append("middle ه word list")

    wrong.pop(DEMO_GOOD, None)
    if wrong.get(DEMO_BAD) != DEMO_GOOD:
        wrong[DEMO_BAD] = DEMO_GOOD
        classes[DEMO_BAD] = ["font name exception"]

    def expected(bad):
        estimates = [(max(count(good)[1], count(good)[0]) * rates[kind], -SLIP_ORDER[kind])
                     for good, kind in proposed.get(bad, ()) if kind in SLIP_ORDER]
        rate, rank = max(estimates, default=(0, 0))
        return -rate, -rank, bad

    # Preserve the independently reviewed heh fallback and font-name fixture.
    selected = {w for w in wrong if "middle ه word list" in classes[w]}
    selected.add(DEMO_BAD)
    observed = {w for w in wrong.keys() - selected if count(w)[1]}
    selected.update(sorted(observed, key=lambda w: (-count(w)[1], w))[:max(0, max_wrong - len(selected))])
    unseen = {w for w in wrong.keys() - selected - observed
              if SLIP_ORDER.keys() & set(classes[w])}
    selected.update(sorted(unseen, key=expected)[:max(0, max_wrong - len(selected))])
    wrong = {w: wrong[w] for w in selected}

    next_join, prev_join = defaultdict(list), defaultdict(list)
    for phrase, (wiki, web, domains) in pairs.items():
        left, space, right = phrase.partition(" ")
        if not space or not (WORD.fullmatch(left) and WORD.fullmatch(right)):
            continue
        joined = left + right
        jw, jv, jd = count(joined)
        if (joined not in known or wiki + web < 4 or domains < 2
                or jw < max(30, wiki * 30) or jv < max(140, web * 35) or jd < 10):
            continue
        # The sequence needs evidence as a productive attachment and has to
        # prefer this join over a legitimate independent-word construction.
        if left in PREFIXES and len(right) >= 2 and left in ("دە", "ئە", "نا", "نە"):
            next_join[left].append(right)
        if right in ENDINGS and len(left) >= 3:
            prev_join[right].append(left)
    for joined in known & accepted_vocabulary:
        if not joined.startswith("دە") or not 4 <= len(joined) <= 6:
            continue
        rest = joined[2:]
        wiki, web, domains = count(joined)
        sw, sv, _ = pairs.get("دە " + rest, EMPTY)
        if wiki >= max(10, 30 * sw) and web >= max(800, 35 * sv) and domains >= 100:
            if any("po:verb" in row.split() for row in engine.analyses(joined)) and count(rest)[1] * 2 < web:
                next_join["دە"].append(rest)

    near, near_evidence = [], []
    for direction, bad, good, neighbors in REVIEWED_NEIGHBORS:
        for neighbor in neighbors:
            before = direction == "before"
            corrected = pairs.get(f"{neighbor} {good}" if before else f"{good} {neighbor}", EMPTY)
            mistaken = pairs.get(f"{neighbor} {bad}" if before else f"{bad} {neighbor}", EMPTY)
            if (corrected[0] >= 6 or corrected[1] >= 200) and corrected[1] >= 25 and corrected[2] >= 15 and (
                mistaken[0] * 12 <= corrected[0] and mistaken[1] * 12 <= corrected[1]
            ):
                row = [direction, neighbor, bad, good]
                near.append(row)
                near_evidence.append([row, mistaken, corrected])
    out = {
        "codes": CODES,
        "code_seqs": [[SEQ, "ە"]],
        "code_finals": {"ه": final_rules},
        "code_mids": {"ه": mid_rules},
        "wrong": dict(sorted(wrong.items())),
        "near": sorted(near),
        "join_next": {word: sorted(set(neighbors)) for word, neighbors in sorted(next_join.items())},
        "join_prev": {word: sorted(set(neighbors)) for word, neighbors in sorted(prev_join.items())},
    }
    diagnostics = {
        "observed_pool": len(observed),
        "observed_selected": len(selected & observed),
        "trusted_pool": [len(trusted), sum(count(w)[1] for w in trusted)],
        "trusted_selected": [len(selected & trusted.keys()), sum(count(w)[1] for w in selected & trusted.keys())],
        "support": dict(sorted(support.items())),
        "slip_rates": {k: [slip_tokens[k], opportunities[k], rates[k]] for k in RANKED_SLIPS},
        "near_evidence": near_evidence,
        "affix_overrides": {w: [wrong[w], count(w), count(wrong[w])]
                            for w in sorted(selected & affix_overrides) if wrong[w]},
        "wrong_classes": {word: classes[word] for word in sorted(wrong)},
        **heh_details,
    }
    return out, diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--counts", type=Path, default=DATA / "counts-ckb.json")
    parser.add_argument("--output", type=Path, default=ROOT / "rules/ckb.json")
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--hunspell", type=Path, help="path to the Hunspell shared library")
    parser.add_argument("--diagnostics", type=Path)
    parser.add_argument("--max-wrong", type=int, default=50000)
    args = parser.parse_args()
    engine = HunspellBatch(args.hunspell, DICTIONARY, args.cache)
    try:
        rules, diagnostics = build(read_json(args.counts), DICTIONARY, ARABIC, engine, args.max_wrong)
    finally:
        engine.close()
    write_json(args.output, rules)
    if args.diagnostics:
        write_json(args.diagnostics, diagnostics)
    print({key: len(value) for key, value in rules.items()})
    print("final-h exemptions", len(rules["code_finals"]["ه"]["not_words"]))


if __name__ == "__main__":
    main()
