#!/usr/bin/env python3
"""Revise the Sorani rules from release c05ad1b using training counts.

Inputs are data/counts-ckb.json, data/inputs/ckb-Arab.aff, its dictionary,
rules/reviewed_ckb.json, data/inputs/ckb-titles.gz, and rules/ckb.json from
release c05ad1b. Wikipedia titles help protect names. The Wiktionary list
is evidence for editorial review.
Hunspell uses the installed library or an explicit --hunspell path.
data/ckb-hunspell-cache.json is a disposable lookup cache.
The Persian and Arabic dictionaries in data/inputs screen regional variants.
"""

import argparse
import bz2
from collections import defaultdict
import ctypes
import gzip
import hashlib
from html import unescape
from itertools import combinations
import json
from pathlib import Path
import re
import subprocess
import unicodedata

from hunspell_library import load_hunspell

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
INPUTS = DATA / "inputs"
DICTIONARY = INPUTS / "ckb-Arab"
CACHE = DATA / "ckb-hunspell-cache.json"
TITLES = INPUTS / "ckb-titles.gz"
WIKTIONARY = INPUTS / "kuwiktionary-20261201.xml.bz2"
REVIEWED = ROOT / "rules/reviewed_ckb.json"

CODES = dict(zip("يىك", "ییک"))
SEQ = "ه\u200c"
CANON = str.maketrans(CODES | {"ھ": "ه", "ـ": None, **dict.fromkeys("ًٌٍَُِّْٰ")})
ALPHABET = "ئابپتجچحخدرڕزژسشعغفڤقکگلڵمنهەوۆیێ"
WORD = re.compile(f"[{ALPHABET}]+")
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
EMPTY = (0, 0, 0)
NOMINAL_ENDINGS = ("", "ێک", "یەک", "ەکە", "کە", "ەکان", "کان", "ان", "یان", "انی", "یانی", "انە", "یانە", "ی", "یی")
CLITICS = ("", "م", "ت", "ی", "مان", "تان", "یان", "ن", "ە", "دا", "ەوە", "یش")
HEH_PREFIXES = ("بە", "لە", "بێ", "هاو", "نا", "نە", "دە", "پێ", "سەر")
EXTRA_HEH_PREFIXES = ("و", "هە")
INFLECTIONS = set(NOMINAL_ENDINGS + CLITICS) - {""}
FLAT_MARKS = {"ڕ": "ر", "ڵ": "ل", "ێ": "ی", "ۆ": "و", "وو": "و"}
FLAT_PATTERN = re.compile("وو|[ڕڵێۆ]")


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


def reference_words():
    with gzip.open(TITLES, "rt", encoding="utf-8") as stream:
        titles = {word for line in stream for word in WORD.findall(canonical(line)) if len(word) >= 3}
    with bz2.open(WIKTIONARY, "rt", encoding="utf-8") as stream:
        entries = {word for line in stream if line.lstrip().startswith("<title>")
                   and WORD.fullmatch(word := canonical(unescape(line.strip()[7:-8])))}
    return titles | entries


def nominal_forms(stem):
    bases = {stem + ending for ending in NOMINAL_ENDINGS}
    if stem.endswith("ی"):
        bases.update(stem + "ی" + ending for ending in ("ە", "ەکە", "ەکان", "ەکی"))
    yield from (base + clitic for base in bases for clitic in CLITICS)
    yield from (base + "ش" for base in bases if base.endswith(("ا", "و", "ۆ", "ە", "ی", "ێ")))
    yield from (base + poss + tail
                for base in bases if base.endswith(("کە", "کان"))
                for poss in ("م", "ت", "ی", "مان", "تان", "یان") for tail in ("دا", "ەوە", "یش"))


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


def released_rules():
    source = subprocess.check_output(
        ["git", "show", "c05ad1b:rules/ckb.json"], cwd=ROOT,
    )
    return json.loads(source)


def heh_positions(word, contexts):
    for i, char in enumerate(word[:-1]):
        if char != "ه":
            continue
        for left, right in contexts:
            before = ("^" + word[:i])[-len(left):]
            after = word[i + 1:i + 1 + len(right)]
            if (len(before) == len(left) and len(after) == len(right)
                    and all(char in allowed for char, allowed in zip(before, left))
                    and all(char in allowed for char, allowed in zip(after, right))):
                yield i
                break


def stem_protections(release, uni, roots, reviewed):
    final = release["code_finals"]["ه"].copy()
    middle = release["code_mids"]["ه"].copy()
    old_middle = set(middle["not_words"])
    old_final = set(final["not_words"])
    contexts = middle["contexts"]
    vetted = {canonical(stem) for stem in reviewed}
    stems = vetted | {word for word in (old_middle | old_final) & roots
                      if len(word) >= 4 and uni.get(word, EMPTY)[0] >= 20}
    bases = stems | {prefix + stem for prefix in HEH_PREFIXES for stem in vetted}
    bases.update(word for word in roots
                 if "ه" in word and uni.get(word, EMPTY)[0] >= 6 and any(stem in word for stem in vetted))
    families = {form for stem in bases for form in nominal_forms(stem)}
    middle_words = old_middle | {word for word in families if any(True for _ in heh_positions(word, contexts))}
    final_words = old_final | {word for word in families if word.endswith("ه")}
    middle["not_words"] = sorted(middle_words)
    final["not_words"] = sorted(final_words)
    prefixes = (*HEH_PREFIXES, *EXTRA_HEH_PREFIXES)
    joined = {(prefix, stem) for prefix in prefixes for stem in vetted}
    starters = bases | {prefix + stem for prefix, stem in joined}
    starters.update(prefix + "\u200c" + stem for prefix, stem in joined)
    # Short stems can also be the beginning of unrelated words.
    short = {stem for stem in vetted if len(stem) <= 5}
    limited = short | {prefix + separator + stem for prefix, stem in joined if stem in short
                       for separator in ("", "\u200c")}
    middle["stems"] = [
        [stem, [i for i, char in enumerate(stem) if char == "ه"], stem in limited]
        for stem in sorted(starters)
    ]
    middle["endings"] = sorted({*nominal_forms(""), *(tail[1:] for tail in nominal_forms("ی"))})
    return final, middle, stems, families


def compact_heh_exceptions(final, middle):
    """Keep lexical exceptions whose real positions are not covered by a stem."""
    endings = set(middle["endings"])
    stems = {stem: (positions, limited) for stem, positions, limited in middle["stems"]}
    lengths = sorted({len(stem) for stem in stems}, reverse=True)

    def protected(word):
        for length in lengths:
            if (spec := stems.get(word[:length])) and length <= len(word):
                positions, limited = spec
                if not limited or word[length:] in endings:
                    return positions
        return ()

    middle["not_words"] = [word for word in middle["not_words"]
                           if not set(heh_positions(word, middle["contexts"])) <= set(protected(word))
                           or word.startswith("ه") and 0 not in protected(word)]
    final["not_words"] = [word for word in final["not_words"] if len(word) - 1 not in protected(word)]


def classify(source, target):
    if " " in target:
        return "spacing"
    if not target:
        return "unresolved"
    aliases = str.maketrans("هڕڵۆێ", "ەرلوی")
    def flat(word):
        return re.sub(r"و+", "و", canonical(word).translate(aliases))
    return "spelling" if flat(source) == flat(target) else "typo"


def nearby_real_stem(word, target, roots, uni):
    # The rare tail needs an independently attested stem and a real ending.
    count = lambda value: uni.get(value, EMPTY)[0]
    for ending in sorted(INFLECTIONS, key=lambda value: (-len(value), value)):
        if not word.endswith(ending) or len(word) < len(ending) + 3:
            continue
        source = word[:-len(ending)]
        length = len(source)
        for i in range(length):
            before, after = source[:i], source[i + 1:]
            neighbors = [before + after]
            neighbors.extend(before + char + after for char in ALPHABET if char != source[i])
            neighbors.extend(source[:i] + char + source[i:] for char in ALPHABET)
            if i + 1 < length:
                neighbors.append(before + source[i + 1] + source[i] + source[i + 2:])
            for neighbor in neighbors:
                if neighbor in roots and count(neighbor) >= 20 and not target.startswith(neighbor):
                    return neighbor
        for char in ALPHABET:
            neighbor = source + char
            if neighbor in roots and count(neighbor) >= 20 and not target.startswith(neighbor):
                return neighbor
    return None


def initial_reh(text):
    return re.sub(r"(^|[^\wـ\u200c\u200d])ر(?=[^\W\d_])", r"\1ڕ", text)


def flat_variants(word):
    marks = [match for match in FLAT_PATTERN.finditer(word)
             if not (match.start() == 0 and match[0] == "ڕ")]
    for match in marks:
        yield word[:match.start()] + FLAT_MARKS[match[0]] + word[match.end():]
    if len(marks) > 1:
        parts = []
        end = 0
        for match in marks:
            parts.extend((word[end:match.start()], FLAT_MARKS[match[0]]))
            end = match.end()
        yield "".join(parts) + word[end:]


def spelling_uses(uni, word):
    count = uni.get(word, EMPTY)
    if word.startswith("ڕ"):
        alternate = uni.get("ر" + word[1:], EMPTY)
        return count[0] + alternate[0], count[1] + alternate[1]
    return count[:2]


def flat_candidates(uni, engine):
    """Propose observed omissions from spellings attested in edited text."""
    candidates = defaultdict(set)
    eligible = set()
    needs_dictionary = set()
    for raw, (wiki, web, _) in uni.items():
        if (wiki < 5 and web < 20) or not FLAT_PATTERN.search(raw) or not WORD.fullmatch(raw):
            continue
        target = initial_reh(raw)
        edited, training = spelling_uses(uni, target)
        if edited >= 20:
            eligible.add(target)
        elif training >= 20:
            needs_dictionary.add(target)
    eligible.update(engine.check(needs_dictionary - eligible))
    for target in eligible:
        for flat in flat_variants(target):
            if sum(spelling_uses(uni, flat)) >= 3:
                candidates[flat].add(target)
    return candidates


def add_flat_spellings(rules, uni, reviewed, protected, engine, spelling_key):
    wrong = rules["wrong"]
    candidates = flat_candidates(uni, engine)
    approved = reviewed.get("flat_spellings", {})
    blocked = set(map(initial_reh, protected)) | set(reviewed.get("flat_no_whole", ()))
    blocked.update(reviewed.get("flat_variants_to_keep", ()))
    roots = set(map(initial_reh, dictionary_words(DICTIONARY.with_suffix(".dic"), hunspell=True)))
    with gzip.open(TITLES, "rt", encoding="utf-8") as stream:
        titles = {initial_reh(word) for line in stream for word in WORD.findall(canonical(line))}

    suffixes = ("ێک", "ێکی", "ێکدا", "ێکە", "ێکیش")
    verb_tails = ("ووە", "ووەتە", "ووەتەوە", "ووەوە", "ووەتی", "وویەتی", "وونەتەوە",
                  "ووین", "وونەوە", "بوونی", "بوونەوەی", "بوونەوەکە")

    def productive_edit(source, target):
        for bad, good in reviewed.get("flat_stems", {}).items():
            if source.startswith(bad) and good + source[len(bad):] == target:
                return True
        for suffix in suffixes:
            if target.endswith(suffix):
                stem = target[:-len(suffix)]
                if source == stem + "ی" + suffix[1:] and (stem in roots or spelling_uses(uni, stem)[0] >= 20):
                    return True
        return any(target.endswith(tail) and source == target[:-len(tail)] + tail.replace("وو", "و", 1)
                   for tail in verb_tails)

    def options(source):
        wiki, web = spelling_uses(uni, source)
        if source in roots or source in titles or len(source) < 4:
            return ()
        readings = {target: spelling_uses(uni, target) for target in candidates[source]}
        return tuple(target for target, (edited, training) in readings.items()
                if edited >= max(20, 12 * wiki) and training >= 2 * web
                and (productive_edit(source, target) or len(source) >= 5 and edited >= max(50, 20 * wiki))
                and re.sub(r"یت(?=(?:ەوە|ە)?$)", "ێت", source) != target
                and all(other == target or edited >= 5 * other_edited and training >= 5 * other_training
                        for other, (other_edited, other_training) in readings.items()))

    tentative = {source: targets[0] for source in sorted(candidates.keys() - wrong.keys() - blocked)
                 if len(targets := options(source)) == 1}
    accepted = engine.check(set(tentative))
    additions = {bad: good for bad, good in tentative.items()
                 if bad not in accepted and ("ه" not in bad or spelling_key(bad) == bad)
                 and not any("po:propn" in row.split() for row in engine.analyses(bad))
                 and (productive_edit(bad, good) or any(
                     {"po:noun", "po:adj", "po:adv", "po:verb"}.intersection(row.split())
                     and "po:propn" not in row.split() for row in engine.analyses(good)))}
    reviewed_keys = set()
    for bad, good in approved.items():
        if bad in candidates and good in candidates[bad] and bad not in blocked:
            key = spelling_key(bad)
            if key == bad or (key not in blocked and key not in roots and spelling_uses(uni, key)[0] == 0
                              and wrong.get(key, good) == good):
                additions[key] = good
                reviewed_keys.add(key)

    for source in reviewed.get("flat_no_whole", ()):
        wrong.pop(source, None)
    targets = {word for target in wrong.values() for word in target.split()}
    additions = {bad: good for bad, good in additions.items()
                 if good not in wrong and good not in additions and (bad not in targets or bad in reviewed_keys)}
    reviewed_targets = additions.keys() & targets
    for bad, good in wrong.items():
        words = good.split()
        if reviewed_targets.intersection(words):
            wrong[bad] = " ".join(additions.get(word, word) for word in words)
    wrong.update(additions)

    rules["wrong"] = dict(sorted(wrong.items()))
    for row in reviewed.get("flat_near", ()):
        _, neighbor, source, target = row
        if source not in wrong and target not in wrong and source != target:
            rules["near"].append(row)
    return len(candidates), len(additions)


def normalize_reh(rules, uni, roots):
    """Use the same spelling key as the initial letter rule."""
    normalized = defaultdict(set)
    for word, target in rules["wrong"].items():
        key, right = initial_reh(word), initial_reh(target)
        if key != right:
            normalized[key].add(right)
        parts = right.split()
        if len(parts) > 1 and parts[0] == "و" and parts[1].startswith("ڕ"):
            if "".join(parts) == key:
                offset = len(parts[0])
                alternate = key[:offset] + "ر" + key[offset + 1:]
                wiki, web, _ = uni.get(alternate, EMPTY)
                if not wiki and web >= 12 and alternate not in roots:
                    normalized[alternate].add(right)
    rules["wrong"] = {word: next(iter(targets)) for word, targets in sorted(normalized.items())
                      if len(targets) == 1}
    rules["near"] = [[side, *map(initial_reh, fields[:3]), *fields[3:]]
                     for side, *fields in rules["near"]]
    for field in ("join_next", "join_prev"):
        joins = defaultdict(set)
        for word, partners in rules[field].items():
            joins[initial_reh(word)].update(map(initial_reh, partners))
        rules[field] = {key: sorted(values) for key, values in sorted(joins.items())}
    for field in ("code_finals", "code_mids"):
        for spec in rules[field].values():
            spec["not_words"] = sorted(set(map(initial_reh, spec["not_words"])))
            if "stems" in spec:
                spec["stems"] = [[initial_reh(stem), *data] for stem, *data in spec["stems"]]
    rules.update(initial_reh=True, remove_zwnj=True)


def regional_flat(word):
    return re.sub(r"وو|[ڕڵێۆ]", lambda match: FLAT_MARKS[match[0]], word)


def add_regional_spellings(rules, uni, reviewed, protected, spelling_key, engine):
    regional = reviewed["regional"]
    foreign = dictionary_words(INPUTS / "hazm-words.dat")
    foreign.update(dictionary_words(INPUTS / "ar.dic", hunspell=True))
    wrong = rules["wrong"]
    proposals = defaultdict(set)
    regional_verbs = set()
    for stem in regional["verb_stems"]:
        for ending in regional["verb_endings"]:
            tail = stem + ending
            right = "ئە" + tail
            if sum(spelling_uses(uni, right)) or stem in regional["productive_stems"]:
                regional_verbs.add(right)
                for part in {tail, regional_flat(tail), *flat_variants(tail)}:
                    proposals["ا" + part].add(right)

    for right in regional["initial_words"]:
        for word in {right, regional_flat(right), *flat_variants(right)}:
            if word.startswith("ئا"):
                proposals["آ" + word[2:]].add(right)
                proposals["ا" + word[2:]].add(right)
            elif word[:2] in ("ئە", "ئێ", "ئی", "ئو", "ئۆ"):
                proposals["ا" + word[2:]].add(right)
                if word[:2] in ("ئێ", "ئی"):
                    for prefix in ("ای", "إی", "إ"):
                        proposals[prefix + word[2:]].add(right)
                elif word.startswith("ئە"):
                    proposals["أ" + word[2:]].add(right)
                else:
                    proposals["او" + word[2:]].add(right)
            if word[1:2] in "ەۆ":
                proposals["ا" + word[1:]].add(right)

    for right in regional["missing_vowel"]:
        for word in {right, regional_flat(right)}:
            for pos, char in enumerate(word):
                if char == "ە" and 0 < pos < len(word) - 1:
                    proposals[word[:pos] + word[pos + 1:]].add(right)

    for right, (wiki, web, _) in uni.items():
        if (wiki >= 20 and len(right) > 2 and right[0] == "ئ"
                and right[1] in "اەێیوۆ" and WORD.fullmatch(right)):
            target = initial_reh(right)
            for form in {target, regional_flat(target)}:
                for prefix in ("ا", "ای") if right[1] in "ێی" else ("ا",):
                    source = prefix + form[2:]
                    if source in proposals:
                        proposals[source].add(target)
        # A silent vowel also disappears in inflected forms and compounds.
        if (wiki < 80 or web < 80 or len(right) < 6 or not WORD.fullmatch(right)
                or not (right in regional_verbs or right.startswith(("دە", "نا", "بە", "لە", "هە", "نە", "گە")))):
            continue
        target = initial_reh(right)
        for pos, char in enumerate(target[1:-1], 1):
            if char != "ە":
                continue
            source = target[:pos] + target[pos + 1:]
            edited, training = spelling_uses(uni, source)
            if edited <= 1 and 5 <= training <= web // 8:
                proposals[source].add(target)

    for right in regional["letter_words"]:
        for normal in {right, regional_flat(right), *flat_variants(right)}:
            for pos, char in enumerate(normal):
                for old in {"ە": "ة", "ۆ": "ؤ", "ێ": "ئ"}.get(char, ""):
                    proposals[normal[:pos] + old + normal[pos + 1:]].add(right)

    blocked = foreign | protected | set(regional["keep"]) | regional_verbs
    map_candidates = {source for source in proposals if source[0] not in "اآأإ"
                      and not any(char in source for char in "ةؤ")}
    accepted = engine.check(map_candidates - blocked)

    def changes_person(source, target):
        if not re.search(r"یت(?:ەوە|ە)?$", source) or not re.search(r"ێت(?:ەوە|ە)?$", target):
            return False
        alternate = re.sub(r"ێت(?=(?:ەوە|ە)?$)", "یت", target)
        return (target in regional_verbs or alternate in regional_verbs or
                any("po:verb" in row.split() for row in engine.analyses(alternate)))

    additions = {}
    for source, targets in sorted(proposals.items()):
        source = initial_reh(source)
        if (source in blocked or source in accepted or source.startswith("ال")
                or source in map_candidates and spelling_uses(uni, source)[0] >= 5
                or spelling_key(source) != source):
            continue
        if len(targets) != 1:
            if source[0] in "اأ" and targets <= regional_verbs:
                additions[source] = ""
            continue
        target = next(iter(targets))
        if changes_person(source, target):
            # The flat third-person ending is also a live second-person ending.
            if source.startswith(("ا", "أ")):
                additions[source] = ""
            continue
        if source != target and target not in wrong and spelling_key(target) == target:
            if source not in wrong or wrong[source] in ("", target):
                additions[source] = target
    for source, target in regional["reviewed_words"].items():
        if source not in protected and not source.startswith("ال") and target not in wrong:
            additions[source] = target
    for word in regional_verbs | set(regional["keep"]):
        wrong.pop(word, None)
    for word in tuple(wrong):
        if word.startswith("ال"):
            del wrong[word]
    wrong.update(additions)

    phrases = {}
    for right in regional["syllable_words"]:
        variants = {right, regional_flat(right), *flat_variants(right)}
        for word in sorted(variants):
            hehs = [i + 1 for i, char in enumerate(word[:-1]) if char == "ە"]
            for size in (1, 2):
                for cuts in combinations(hehs, size):
                    parts = [word[a:b] for a, b in zip((0, *cuts), (*cuts, len(word)))]
                    if not all(part in regional["syllables"] for part in parts[:-1]):
                        continue
                    if size == 1 and parts[0] in regional["ambiguous_heads"].get(parts[-1], ()):
                        continue
                    prefix = [part.replace("ە", "ه") for part in parts[:-1]]
                    tail = parts[-1]
                    if not tail or tail in regional["keep_tails"]:
                        continue
                    for end in {tail, tail.replace("ە", "ه")}:
                        source = " ".join((*prefix, end))
                        phrases.setdefault(source, set()).add(right)
    for prefix, tails in regional["detached_verbs"].items():
        for tail in tails:
            right = prefix + tail
            if right in wrong:
                continue
            for loose in {prefix, prefix.replace("ە", "ه")}:
                phrases.setdefault(loose + " " + tail, set()).add(right)
    for source, targets in tuple(phrases.items()):
        key = " ".join(initial_reh(spelling_key(part)) for part in source.split())
        phrases.setdefault(key, set()).update(targets)
    join = {}
    for source, targets in sorted(phrases.items()):
        if len(targets) != 1 or targets.intersection(wrong):
            continue
        target = next(iter(targets))
        if changes_person(canonical(source), target):
            continue
        prefix, *tails = source.split()
        if prefix in ("دە", "ده") and len(tails) == 1 and any(
                "po:noun" in row.split() for row in engine.analyses(tails[0])):
            continue
        if (prefix.translate(str.maketrans("ه", "ە")) in ("لە", "بە", "کە", "نە", "وە", "مە")
                and len(tails) == 1 and (spelling_uses(uni, tails[0])[0] >= 20
                                         or engine.analyses(tails[0]))):
            continue
        joined = spelling_key(initial_reh(source.replace(" ", "")))
        if joined != target and joined not in wrong and spelling_uses(uni, joined)[0] >= 5:
            continue
        join[source] = target
    rules["wrong"] = dict(sorted(wrong.items()))
    finals = rules["code_finals"]["ه"]
    finals["not_words"] = sorted(set(finals["not_words"]) |
                                 {word for word in regional["keep"] if word.endswith("ه")})
    for row in regional["near"]:
        if row[3] not in wrong:
            rules["near"].append(row)
    rules["regional"] = {"join": join, "foreign": regional["foreign_cues"],
                         "keep_initial": regional["keep_initial"]}
    return len(additions), len(join)


def add_everyday_spellings(rules, counts, reviewed, protected, spelling_key, engine):
    """Expand common spelling families and disambiguate frequent short words."""
    spec = reviewed["everyday"]
    uni = counts["uni"]
    wrong = rules["wrong"]
    near = rules["near"]
    region = rules["regional"]
    approved = {}
    for bad, good in spec["stems"].items():
        for source in nominal_forms(bad):
            approved[source] = good + source[len(bad):]
    stems = dict(reviewed.get("flat_stems", {})) | spec["productive"]
    for target, (edited, _, _) in uni.items():
        if edited < 5 or not WORD.fullmatch(target):
            continue
        target = initial_reh(target)
        variants = flat_variants(target)
        for source in variants:
            if (any(target.startswith(good) and bad + target[len(good):] == source
                    for bad, good in stems.items())
                    or "بوون" in target and source == target.replace("بوون", "بون", 1)):
                approved.setdefault(source, target)
    for source, target in sorted(approved.items()):
        if source in protected and source not in spec["stems"]:
            continue
        if (source in spec["preferred"]
                or spelling_uses(uni, target)[0] >= max(5, 20 * spelling_uses(uni, source)[0])):
            if (target not in wrong and spelling_key(source) == source and wrong.get(source, target) in ("", target)
                    and not any("po:propn" in row.split() for row in engine.analyses(source))):
                wrong[source] = target
    for bad, good in spec["regional_verbs"].items():
        for target, (edited, web, _) in uni.items():
            if target.startswith(good) and edited + web and WORD.fullmatch(target) and target not in wrong:
                if target[len(good):] not in spec["verb_endings"]:
                    continue
                source = bad + target[len(good):]
                if source not in protected and wrong.get(source, target) in ("", target):
                    wrong[source] = target
        wrong[bad] = good
    smell_forms = set(spec["smell"])
    for stem in ("گوڵ", "عەتر"):
        smell_forms.update(stem + ending for ending in NOMINAL_ENDINGS)
        smell_forms.update(form for form in nominal_forms(stem) if form in uni)
    for ending in spec["being_endings"]:
        for prefix in ("", "نە"):
            wrong[prefix + "بون" + ending] = prefix + "بوون" + ending
        near.extend(["after", form, "بون" + ending, ""] for form in sorted(smell_forms))
    keep = region.setdefault("keep_contexts", [])
    keep.extend(spec["keep_contexts"])
    wrong["هەلە"] = "هەڵە"
    for word, target in sorted(wrong.items()):
        if not word.startswith("هەلە") or target != "هەڵە" + word[len("هەلە"):]:
            continue
        keep.extend([cue, word, ""] for cue in spec["chance_before"])
        keep.extend(["", word, cue] for cue in spec["chance"])
        keep.append(["", word, "بۆ"])
        if word != "هەلە":
            keep.extend(["", word, cue] for cue in ("باشە", "زێڕین"))
    for word in ("بەڕیز", "بەرێز"):
        keep.extend(["", word, cue] for cue in spec["row_followers"])
    for word in ("بو", "باشه"):
        wrong.pop(word, None)
    region["terminal_be"] = True
    near[:] = [row for row in near if row[2] != "بو"]
    counts_by_neighbor = defaultdict(lambda: [0, 0])
    for pair, (edited, _, _) in counts["pairs"].items():
        if edited < 1 or "بو" not in pair and "بۆ" not in pair:
            continue
        first, second = pair.split(" ", 1)
        if first in ("بۆ", "بوو"):
            counts_by_neighbor["after", initial_reh(second)][first == "بوو"] += edited
        if second in ("بۆ", "بوو"):
            counts_by_neighbor["before", initial_reh(first)][second == "بوو"] += edited
    for (side, neighbor), (purpose, past) in sorted(counts_by_neighbor.items()):
        if neighbor in wrong or not WORD.fullmatch(neighbor):
            continue
        if purpose >= max(20, 20 * past) and (
                side == "after" and neighbor not in spec["cleft_followers"]
                or side == "before" and neighbor in spec["purpose_cues"]):
            near.append([side, neighbor, "بو", "بۆ"])
        if past >= max(20, 20 * purpose) and (side == "before" or neighbor in spec["clause_cues"]):
            near.append([side, neighbor, "بو", "بوو"])
    left = set(spec["copula_questions"])
    near[:] = [row for row in near if not (row[0] == "before" and row[2] == "بو" and row[1] in left)]
    near.extend(["before", cue, "بو", "بوو"] for cue in sorted(left))
    rules["near_prefer_left"] = {"بو": sorted(left)}
    rules["near_between"] = sorted(
        [(cue, "بو", following, "بۆ") for cue in left for following in spec["copula_pronouns"]]
        + [(cue, "بو", following, "بوو") for cue in left for following in spec["copula_followers"]]
        + [(cue, "بو", "*", "") for cue in left - set(spec["copula_always_past"])]
    )

    wrong.pop("سالی", None)
    wrong.pop("سنور", None)
    calendar = set(spec["calendar_followers"])
    for pair, (edited, web, _) in counts["pairs"].items():
        first, _, second = pair.partition(" ")
        if first == "ساڵی" and edited and edited + web >= 30 and WORD.fullmatch(second):
            uses = spelling_uses(uni, second)[1]
            if uses and 12 * web >= uses:
                calendar.add(initial_reh(second))
    near.extend(["after", cue, "سالی", "ساڵی"] for cue in sorted(calendar))
    near.append(["after", "0", "سالی", "ساڵی"])
    near.extend(["before", cue, "سنور", "سنوور"] for cue in spec["border_cues"])
    her_followers = set(spec["her_followers"])
    for pair, (edited, web, _) in counts["pairs"].items():
        first, _, second = pair.partition(" ")
        if first == "هەر" and edited >= 5 and web >= 20 and WORD.fullmatch(second) and re.search("[ەێۆڵڕ]", second):
            her_followers.add(initial_reh(second))
    near.extend(["after", cue, "هر", "هەر"] for cue in sorted(her_followers))

    for phrase, right in spec["join"].items():
        region["join"][phrase] = right
        key = " ".join(spelling_key(part) for part in phrase.split())
        region["join"][key] = right
    for phrase, target in list(region["join"].items()):
        if target == "یەکە":
            del region["join"][phrase]
    near.extend(spec["near"])
    persian_verbs = {prefix + stem + ending for prefix in ("می", "نمی") for stem in spec["persian_stems"]
                     for ending in ("م", "ی", "د", "یم", "ید", "ند")}
    region["foreign"] = sorted(set(region["foreign"]) | set(spec["foreign"]) | persian_verbs)
    region["foreign_prefixes"] = ["و", "ف"]
    region["unfold_ta"] = True
    finals = rules["code_finals"]["ه"]
    finals["not_words"] = sorted(set(finals["not_words"]) | {"باشه", "چه"})
    arabic = dictionary_words(INPUTS / "ar.dic", hunspell=True)
    frequent_ta = set(reviewed["regional"]["letter_words"]) | set(spec["ta_words"])
    for target, (edited, _, _) in uni.items():
        if edited < 20 or "ە" not in target or not WORD.fullmatch(target) or target in wrong:
            continue
        variants = {target.replace("ە", "ة")}
        variants.update(target[:i] + "ة" + target[i + 1:] for i, letter in enumerate(target) if letter == "ە")
        for source in variants - arabic - protected:
            if source in uni or target in frequent_ta:
                wrong.setdefault(initial_reh(source), initial_reh(target))
    for source, target in list(wrong.items()):
        if target and "ە" in source:
            variants = {source.replace("ە", "ة")}
            variants.update(source[:i] + "ة" + source[i + 1:] for i, char in enumerate(source) if char == "ە")
            for variant in variants - protected - arabic:
                if sum(spelling_uses(uni, variant)):
                    wrong.setdefault(variant, target)
    for word in spec["arabic_function_forms"]:
        wrong.pop(word, None)
        wrong.pop(word.replace("ة", "ە"), None)
    wrong.update(spec["direct"])
    middle = rules["code_mids"]["ه"]
    middle["not_words"] = sorted(set(middle["not_words"]) | set(spec["keep_medial_heh"]))
    # Earlier corrections can point to spellings newly accepted as slips.
    for bad, good in list(wrong.items()):
        seen = {bad}
        while good in wrong and wrong[good] and good not in seen:
            seen.add(good)
            good = wrong[good]
        wrong[bad] = good if good not in wrong else ""
    rules["wrong"] = dict(sorted(wrong.items()))
    rules["near"] = sorted({tuple(row) for row in near})


def build(counts, release, engine):
    reviewed = read_json(REVIEWED)
    uni = counts["uni"]
    roots = dictionary_words(DICTIONARY.with_suffix(".dic"), hunspell=True)
    final, middle, heh_stems, heh_families = stem_protections(release, uni, roots, reviewed["real_heh_stems"])
    final_words = set(final["not_words"])
    middle_words = set(middle["not_words"])
    reviewed_forms = REVIEWED_REAL_FORMS | reviewed["protected_forms"]
    families = {form: reason for stem, reason in sorted(reviewed["protected_stems"].items())
                for form in nominal_forms(stem)}
    restored_stems = reviewed.get("restored_spelling_stems", {})
    restored = {form for stem in restored_stems for form in nominal_forms(stem)}
    restored.update(reviewed.get("restored_spellings", ()))

    def spelling_key(word):
        chars = list(canonical(word))
        raw = "".join(chars)
        if raw not in middle_words:
            for i in heh_positions(raw, middle["contexts"]):
                chars[i] = "ە"
        if raw.endswith("ه") and raw not in final_words and raw[-2:-1] not in final["not_after"]:
            chars[-1] = "ە"
        return "".join(chars)

    dropped, wrong = {}, {}
    for bad, good in release["wrong"].items():
        reason = reviewed_forms.get(bad) or families.get(bad)
        kind = classify(bad, good)
        if not reason and (bad in middle_words or bad in heh_families and bad in roots) and kind != "spacing":
            # A spelling exception can still carry a typo elsewhere. Only veto
            # a whole-word rewrite that changes letters inside the known stem.
            if good and bad.replace("ه", "ە") == good.replace("ه", "ە"):
                reason = "Real heh in a protected stem"
        if (not reason and good and bad.endswith(("یی", "نن"))
                and good == bad[:-1] and (good in roots or uni.get(good, EMPTY)[0] >= 10)):
            reason = "Possible ezafe or plural copula"
        if (not reason and good and bad.endswith("و") and not good.endswith("و")
                and " " not in good
                and (bad[:-1] in roots or classify(bad[:-1], good) == "spelling")):
            reason = "Possible attached conjunction"
        if not reason and good and (ending := re.search(r"ی[تن]?(?:ەوە|ە|یش)?$", bad)):
            alternative = bad[:ending.start()] + "ێ" + bad[ending.start() + 1:]
            if good == alternative and any("po:verb" in row.split() for row in engine.analyses(good)):
                reason = "Possible verb person contrast"
        if (not reason and kind == "typo" and sum(uni.get(bad, EMPTY)[:2]) < 5):
            if alternate := nearby_real_stem(bad, good, roots, uni):
                reason = f"Rare consonant edit near stem {alternate}"
        if reason and not (kind == "spelling" and bad in restored):
            dropped[bad] = reason
        else:
            wrong[bad] = good

    for bad, good in restored_stems.items():
        if bad not in wrong and classify(bad, good) == "spelling" and uni.get(good, EMPTY)[0] >= 20:
            wrong[bad] = good

    # Consider new rules only with an attested correction in edited text.
    additions = {}
    for good, (wiki, web, _) in uni.items():
        if wiki < 80 or web < 50 or not WORD.fullmatch(good):
            continue
        variants = []
        if "بوو" in good:
            variants.append((good.replace("بوو", "بو", 1), "double waw"))
        if re.search(r"ییە(?:کە|کان|کی|وە)?$", good):
            variants.append((re.sub(r"یی(?=ە(?:کە|کان|کی|وە)?$)", "ی", good), "linker"))
        for bad, kind in variants:
            bw, bv, _ = uni.get(bad, EMPTY)
            if (bad not in release["wrong"] and bad not in reviewed_forms and bad not in families
                    and bv >= 8 and bw * 300 <= wiki and bv * 10 <= web):
                additions.setdefault(bad, set()).add((good, kind))

    accepted = engine.check(set(additions))
    added = {}
    for bad, options in additions.items():
        targets = {good for good, _ in options}
        if bad not in accepted and len(targets) == 1:
            added[bad] = next(iter(targets))
    wrong.update(added)
    # A heh correction may expose a spacing rule. Carry both changes through
    # when the follow-up only splits the same letters or changes spelling.
    def clean_target(bad, good):
        allow_spelling = (classify(bad, good) == "spacing"
                          or bad.replace("ه", "ە") == good.replace("ه", "ە"))
        result = []
        agenda = good.split()[::-1]
        visited = {bad}
        while agenda:
            word = agenda.pop()
            if spelling_key(word) != word:
                return None
            if word not in wrong:
                result.append(word)
                continue
            fix = wrong[word]
            spacing_only = fix.replace(" ", "") == word
            if (not fix or not allow_spelling or word in visited
                    or not (spacing_only or classify(word, fix) == "spelling")):
                return None
            visited.add(word)
            agenda.extend(fix.split()[::-1])
        return " ".join(result)

    clean = {}
    for bad, good in wrong.items():
        target = clean_target(bad, good) if good else good
        if target is None:
            dropped[bad] = f"Correction would still be marked at {good}"
        else:
            clean[bad] = target
    wrong = clean

    middle["not_words"] = sorted(middle_words)
    final["not_words"] = sorted(final_words)

    # Select only the verb attachments reviewed for a numeral reading.
    joins = {}
    for prefix, tails in reviewed.get("join_next", {}).items():
        approved = [tail for tail in tails if prefix + tail not in wrong
                    and spelling_key(tail) == tail and tail not in wrong
                    and spelling_key(prefix + tail) == prefix + tail]
        if approved:
            joins[prefix] = approved
    near = [row for row in reviewed.get("near", ())
            if all(word not in wrong and spelling_key(word) == word for word in (row[1], row[3]))]

    cost = {}
    for word in (middle_words - set(release["code_mids"]["ه"]["not_words"])) & uni.keys():
        if word in release["wrong"] and word in wrong:
            continue
        variants = []
        for i in heh_positions(word, middle["contexts"]):
            candidate = word[:i] + "ە" + word[i + 1:]
            if uni.get(candidate, EMPTY)[0] >= max(20, 8 * uni[word][0]):
                variants.append(candidate)
        if len(variants) == 1:
            cost[word] = [variants[0], uni[word][1]]

    compact_heh_exceptions(final, middle)
    result = {**release, "code_finals": {"ه": final}, "code_mids": {"ه": middle},
              "wrong": dict(sorted(wrong.items())), "near": near, "join_next": joins, "join_prev": {}}
    normalize_reh(result, uni, roots)
    flat_stats = add_flat_spellings(result, uni, reviewed,
                                    reviewed_forms.keys() | families.keys(), engine, spelling_key)
    regional_stats = add_regional_spellings(result, uni, reviewed,
                                            reviewed_forms.keys() | families.keys(), spelling_key, engine)
    add_everyday_spellings(result, counts, reviewed, reviewed_forms.keys() | families.keys(), spelling_key, engine)
    wrong = result["wrong"]
    diagnostics = {
        "dropped": {word: dropped.get(word, "Ambiguous real heh spelling")
                    for word in sorted(release["wrong"].keys() - wrong.keys())},
        "added": {word: wrong[word] for word in sorted(wrong.keys() - release["wrong"].keys())},
        "heh_stems": sorted(heh_stems),
        "heh_training_cost": dict(sorted(cost.items())),
        "flat_spellings": flat_stats,
        "regional_spellings": regional_stats,
    }
    return result, diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--counts", type=Path, default=DATA / "counts-ckb.json")
    parser.add_argument("--output", type=Path, default=ROOT / "rules/ckb.json")
    parser.add_argument("--cache", type=Path, default=CACHE)
    parser.add_argument("--hunspell", type=Path, help="path to the Hunspell shared library")
    parser.add_argument("--diagnostics", type=Path)
    args = parser.parse_args()
    engine = HunspellBatch(args.hunspell, DICTIONARY, args.cache)
    try:
        rules, diagnostics = build(read_json(args.counts), released_rules(), engine)
    finally:
        engine.close()
    write_json(args.output, rules)
    if args.diagnostics:
        write_json(args.diagnostics, diagnostics)
    print({key: len(value) if isinstance(value, (dict, list)) else value for key, value in rules.items()})


if __name__ == "__main__":
    main()
