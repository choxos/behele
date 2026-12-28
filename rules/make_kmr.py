#!/usr/bin/env -S .venv/bin/python -B
"""Generate rules/kmr.json from training counts and lexical inputs.

Read data/counts-kmr.json, dictionaries and FrequencyWords lists from
data/inputs, and reviewed decisions from rules/reviewed_kmr.json.
See rules/fetch.sh and THIRD_PARTY.md for source revisions. Hunspell uses
the installed library or an explicit --hunspell path. Lookup caches live
in data/. Capitalized and lowercase lookups use the original affix rules.
"""

import argparse
import bz2
import ctypes
import hashlib
import itertools
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from unicodedata import normalize

from hunspell_library import load_hunspell

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
INPUTS = DATA / "inputs"
DICT = INPUTS / "kmr-Latn"
REVIEWED = ROOT / "rules/reviewed_kmr.json"
HAWAR = re.compile(r"[abcçdefgêhîijklmnopqrsştuûvwxyz]{2,32}\Z")
PLAIN = dict(zip("êîûçş", "eiucs"))
ADD_ACCENT = {"e": "ê", "i": "î", "u": "û"}
TURKISH = {"i": "ı", "î": "ı", "g": "ğ", "o": "ö", "u": "ü", "û": "ü"}
LOOKALIKES = {"ș": "ş"}
PREFIXES = ("di", "na", "ne", "bi", "nî", "ve")
PREPOSITIONS = ("ji", "li", "di", "bi")
SPACING_PARTS = frozenset(PREPOSITIONS + PREFIXES)
NAME_ENDINGS = ("ên", "ê", "yên", "yê", "iyan", "yan")
KEY_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
NEIGHBOR = {
    char: row[max(0, i - 1):i] + row[i + 1:i + 2]
    for row in KEY_ROWS for i, char in enumerate(row)
}
ZERO = (0, 0, 0)
WIKTIONARY = INPUTS / "kuwiktionary-20261201.xml.bz2"
TURKISH_CASE = str.maketrans({"İ": "i"})
HAWAR_FOLD = str.maketrans(PLAIN)
NOMINAL_ENDINGS = ("a", "ê", "e", "ên", "an", "ya", "ye", "yê", "yên", "yan", "ek", "eke", "ekê", "ekî", "î")
PERSON_ENDINGS = ("im", "î", "e", "in")


def write_json(path, obj):
    pending = path.with_name(path.name + ".tmp")
    pending.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    pending.replace(path)


def foreign_words(directory, languages=("en", "tr", "de", "fr", "sv")):
    words = set()
    for language in languages:
        for line in (directory / f"{language}_50k.txt").read_text(encoding="utf-8").splitlines():
            word, _, _ = line.rpartition(" ")
            words.add(word.lower())
            if language == "tr":
                # Corpus and font case matching also equate ASCII I with i.
                words.add(word.lower().replace("ı", "i").replace("i\u0307", "i"))
    return words


def hunspell_batch(words, hunspell, cache_path, dictionary=DICT):
    files = [dictionary.with_suffix(ext) for ext in (".aff", ".dic")]
    library, library_signature = hunspell
    signature = None
    cache = {}
    if library_signature is not None:
        digest = hashlib.sha256()
        for file in files:
            digest.update(file.read_bytes())
        digest.update(library_signature.encode("ascii"))
        signature = digest.hexdigest()
        if cache_path.exists():
            previous = json.loads(cache_path.read_text(encoding="utf-8"))
            if previous["signature"] == signature:
                cache = previous["words"]
    pending = sorted(words - cache.keys())
    if pending:
        library.Hunspell_create.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        library.Hunspell_create.restype = ctypes.c_void_p
        library.Hunspell_spell.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        library.Hunspell_spell.restype = ctypes.c_int
        library.Hunspell_get_dic_encoding.argtypes = [ctypes.c_void_p]
        library.Hunspell_get_dic_encoding.restype = ctypes.c_char_p
        library.Hunspell_destroy.argtypes = [ctypes.c_void_p]
        library.Hunspell_destroy.restype = None
        handle = library.Hunspell_create(*(str(file).encode() for file in files))
        if not handle:
            raise RuntimeError("Hunspell could not load KurdishHunspell")
        try:
            encoding = library.Hunspell_get_dic_encoding(handle).decode("ascii")
            for word in pending:
                capital = word.capitalize()
                if dictionary.name == "tr_TR" and word.startswith("i"):
                    capital = "İ" + word[1:]
                try:
                    cache[word] = any(
                        library.Hunspell_spell(handle, form.encode(encoding))
                        for form in dict.fromkeys((word, capital))
                    )
                except UnicodeEncodeError:
                    cache[word] = False
        finally:
            library.Hunspell_destroy(handle)
        if signature is not None:
            write_json(cache_path, {"signature": signature, "words": cache})
    print(f"Hunspell batch: {len(pending):,} checked, {len(words) - len(pending):,} cached.")
    return {word for word in words if cache[word]}


def dictionary_names(include_flattened=True):
    names = set()
    lowercase = set()
    with DICT.with_suffix(".dic").open(encoding="utf-8") as stream:
        next(stream)
        for row in stream:
            fields = row.split(maxsplit=1)
            if not fields:
                continue
            head = fields[0].partition("/")[0]
            if not head:
                continue
            if "po:propn" in row or head[0].isupper():
                names.add(head.lower())
            else:
                lowercase.add(head)
    names -= lowercase
    if not include_flattened:
        return names
    flattened = str.maketrans(PLAIN)
    return names | {name.translate(flattened) for name in names}


def dictionary_tags():
    tags = defaultdict(set)
    with DICT.with_suffix(".dic").open(encoding="utf-8") as stream:
        next(stream)
        for row in stream:
            fields = row.split()
            if fields:
                word = fields[0].partition("/")[0].lower()
                tags[word].update(tag for tag in fields[1:] if tag.startswith(("po:", "is:infinitive")))
    return tags


def protected_name(word, names):
    return word in names or any(
        word.endswith(ending) and word[:-len(ending)] in names for ending in NAME_ENDINGS
    )


def changes(word, table, limit=1):
    positions = [i for i, letter in enumerate(word) if letter in table]
    for size in range(1, min(limit, len(positions)) + 1):
        for chosen in itertools.combinations(positions, size):
            letters = list(word)
            for i in chosen:
                letters[i] = table[letters[i]]
            yield "".join(letters)


def lexical_inventory():
    """Read Kurdish lexical entries for rare consonant collisions."""
    with WIKTIONARY.open("rb") as stream:
        signature = hashlib.file_digest(stream, "sha256").hexdigest()
    cache = DATA / "kmr-wiktionary-lexical.json"
    entries = set()
    if cache.exists():
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved["sha256"] == signature:
            entries.update(saved["entries"])
    if not entries:
        title = None
        with bz2.open(WIKTIONARY) as stream:
            for line in stream:
                if line.startswith(b"    <title>"):
                    text = line.strip()[7:-8].decode("utf-8")
                    title = lexical_form(text) if text.isalpha() else None
                elif title and (b"{{ziman|ku}}" in line or b"{{ziman|kmr}}" in line):
                    if b"==" in line:
                        entries.add(title)
                        title = None
        write_json(cache, {"sha256": signature, "entries": sorted(entries)})
    return entries


def lexical_form(text):
    return normalize("NFC", text.translate(TURKISH_CASE).lower())


def rare_consonant_collision(word, fix, uni, lexical, real):
    """Check the narrow tail of ambiguous mechanical edits."""
    if not fix or " " in fix or sum(uni.get(word, ZERO)[:2]) >= 5:
        return None
    vowels = str.maketrans("", "", "aeêiîouûıüö")
    if word.translate(HAWAR_FOLD).translate(vowels) == fix.translate(HAWAR_FOLD).translate(vowels):
        return None
    for ending in NOMINAL_ENDINGS:
        if not word.endswith(ending) or not fix.endswith(ending):
            continue
        stem, intended = word[:-len(ending)], fix[:-len(ending)]
        if len(stem) < 3:
            continue
        alternatives = {stem}
        for i in range(len(stem) + 1):
            alternatives.update(stem[:i] + c + stem[i:] for c in "bcçdfghjklmnpqrsştvwxyz")
            if i < len(stem) and stem[i] not in "aeêiîouû":
                alternatives.add(stem[:i] + stem[i+1:])
                alternatives.update(stem[:i] + c + stem[i+1:] for c in "bcçdfghjklmnpqrsştvwxyz")
        plausible = {
            item for item in alternatives & lexical
            if item.translate(HAWAR_FOLD) != intended.translate(HAWAR_FOLD)
            and (item == stem or item + ending in real or sum(uni.get(item + ending, ZERO)[:2]) >= 3)
        }
        if plausible:
            return max(plausible, key=lambda item: (sum(uni.get(item, ZERO)[:2]), item))
    return None


def subtract_collisions(wrong, uni, lexical, real, decisions):
    reviewed_words = decisions["protected_words"]
    stems = decisions["protected_stems"]
    names = decisions["protected_names"]
    families = {**stems, **names}
    restored = {
        word: decision["fix"]
        for word, decision in decisions.get("reviewed_restorations", {}).items()
        if decision["mistakes"] == decision["passages"] == 10
    }
    verb_forms = {
        prefix + stem + ending: reason
        for stem, reason in decisions["variant_present_stems"].items()
        for prefix in ("", "di", "na", "ne", "bi", "b") for ending in PERSON_ENDINGS
    }
    dropped = {}
    for word, fix in wrong.items():
        if word in restored and restored[word] == fix:
            continue
        reason = reviewed_words.get(word) or families.get(word) or verb_forms.get(word)
        if not reason:
            for ending in NOMINAL_ENDINGS:
                if word.endswith(ending) and (stem := word[:-len(ending)]) in families:
                    reason = f"{stem}: {families[stem]}"
                    break
        if not reason:
            alternate = rare_consonant_collision(word, fix, uni, lexical, real)
            if alternate:
                reason = f"Rare consonant edit near real stem {alternate}"
        if reason:
            dropped[word] = reason
    return {word: fix for word, fix in wrong.items() if word not in dropped}, dropped


def spelling_candidates(uni, foreign):
    proposals = defaultdict(set)
    sources = set()
    for word, (wiki, web, hosts) in uni.items():
        if wiki + web < 25 or hosts < 2 or not HAWAR.fullmatch(word):
            continue
        sources.add(word)
        if len(word) >= 3:
            for variant in changes(word, PLAIN, 3):
                proposals[variant].add(("flattened", word))
            for variant in changes(word, ADD_ACCENT):
                if variant in uni or wiki + web >= 300:
                    proposals[variant].add(("added accent", word))
            for variant in changes(word, TURKISH, 2):
                if variant in uni:
                    proposals[variant].add(("Turkish keyboard", word))
        if wiki < 25 or wiki + web < 700 or len(word) < 5:
            continue
        # One visible mechanical edit, measured in the training counts.
        for i, letter in enumerate(word):
            edits = [word[:i] + word[i + 1:]]
            if i + 1 < len(word):
                edits.append(word[:i] + word[i + 1] + letter + word[i + 2:])
            edits.extend(word[:i] + key + word[i + 1:] for key in NEIGHBOR.get(letter, ""))
            for variant in edits:
                if variant != word and variant in uni and variant not in foreign:
                    internal = len(word) >= 6 and variant[:2] == word[:2] and variant[-2:] == word[-2:]
                    kind = "typing slip" if internal else "possible edit"
                    proposals[variant].add((kind, word))
    return sources, proposals


def common(row):
    wiki, web, hosts = row
    return wiki >= 20 and web >= 80 and hosts >= 14


def plausible_vocative(variant, word, real):
    if not variant.endswith("e") or not word.endswith("ê"):
        return False
    return variant[:-1] in real or variant.endswith("ye") and variant[:-2] in real


def possible_variant(variant, word):
    if variant[:-3] == word[:-3] and {variant[-3:], word[-3:]} in ({"iya", "îya"}, {"iye", "îye"}):
        return True
    # Present-tense and participial dialect endings can have the same stem.
    return any(
        variant.endswith(a) and word.endswith(b) and variant[:-len(a)] == word[:-len(b)]
        for a, b in (("ê", "e"), ("ên", "en"), ("îne", "ine"), ("îna", "ina"))
    )


def spelling_rules(uni, foreign, proposals, known, real, names):
    wrong = {}
    support = Counter()
    eligible = defaultdict(set)
    for variant, alternatives in proposals.items():
        if variant in real or variant in foreign or protected_name(variant, names) or len(variant) < 3:
            continue
        mw, mb, md = uni.get(variant, ZERO)
        for kind, word in alternatives:
            if word not in known or plausible_vocative(variant, word, real) or possible_variant(variant, word):
                continue
            ww, wb, wd = uni[word]
            if kind == "flattened":
                passes = (
                    ww >= 20 * mw and wb >= 14 * mb and wd >= 5 * md
                    and (mw + mb > 0 or word in real and ww + wb >= 60)
                )
            elif kind == "added accent":
                passes = (
                    word in real and ww >= 50 * mw and wb >= 45 * mb and wd >= 10 * md
                    and not protected_name(word, names)
                    and not any(variant.endswith(s) and word.endswith(t) for s, t in (("êk", "ek"), ("în", "in")))
                )
            elif kind == "Turkish keyboard":
                passes = (
                    word in real and ww >= 25 * mw and wb >= 20 * mb and wd >= 6 * md and ww >= 10
                    and not protected_name(word, names)
                    and (any(letter in PLAIN for letter in word) or word.startswith(("di", "na")))
                )
            elif kind == "typing slip":
                passes = (
                    word in real and ww >= 150 * mw and wb >= 100 * mb and wd >= 12 * md
                    and not protected_name(word, names)
                )
            else:
                continue
            # Wiki concentration relative to the anchor can reveal a different
            # word or a name that hardly appears in web prose.
            if mw >= 4 and mw * wb > 4 * max(ww, 1) * (mb + 5):
                continue
            if mw >= 20 and variant.isascii() and wb:
                expected_wiki = ww * mb / wb
                if mw > expected_wiki + 2 * math.sqrt(expected_wiki + 1):
                    continue
            if passes and wb >= 12 and (len(variant) > 3 or ww >= 100):
                eligible[variant].add((kind, word))
                if mw + mb:
                    support[kind, word] += 1

    # Productive transforms need multiple distinct examples in training.
    supported = {kind for kind, n in Counter(kind for kind, _ in support).items() if n >= 5}
    diagnostics = Counter()
    for variant, alternatives in eligible.items():
        matches = {(kind, word) for kind, word in alternatives if kind in supported}
        if not matches:
            continue
        fixes = {word for _, word in matches}
        # A competing real spelling can be less common and still prevent a fix.
        competing = {word for _, word in proposals[variant] if word in known}
        best = max(fixes, key=lambda word: (sum(uni[word][:2]), word))
        bw, bb, _ = uni[best]
        clear = all(
            bw >= 30 * uni[word][0] and bb >= 30 * uni[word][1]
            for word in competing - {best}
        )
        wrong[variant] = best if clear else ""
        for kind in {kind for kind, _ in matches}:
            diagnostics[kind] += 1
    print("Observed evidence by type:", dict(sorted(Counter(kind for kind, _ in support).items())))
    print("Output by type:", dict(sorted(diagnostics.items())))
    return wrong


def trusted_flattening(uni, pairs, foreign, tags, names, exact_names, protected, contextual):
    """Recover observed Hawar omissions with strong Wikipedia contrast."""
    candidates = defaultdict(set)
    alternatives = defaultdict(set)
    keyboard = {"i": "ı", "î": "ı", "û": "ü"}
    table = str.maketrans(PLAIN)
    case_endings = ("yên", "yan", "eke", "ekê", "ekî", "yê", "ên", "ek", "ê", "a", "e")
    for word, (wiki, web, _) in uni.items():
        if wiki < 20 or len(word) < 4 or not HAWAR.fullmatch(word) or word in exact_names:
            continue
        forms = set(changes(word, PLAIN)) | {word.translate(table)}
        forms.update(word.replace(letter, alternative) for letter, alternative in keyboard.items())
        for variant in forms - {word}:
            if (variant not in uni or variant in foreign or variant in protected
                or variant in contextual or protected_name(variant, exact_names)):
                continue
            if web >= 80 or tags.get(word):
                alternatives[variant].add(word)
            if word.endswith("ê") and variant.endswith("e"):
                continue
            if possible_variant(variant, word):
                continue
            if word in foreign and any(letter in variant for letter in "ıü"):
                continue
            # The same case ending on both forms identifies a Kurdish use
            # of a name. Bare names and separately attested spellings stay clean.
            if protected_name(variant, names) and not (
                wiki >= 200 and word.endswith(NAME_ENDINGS) and variant.endswith(NAME_ENDINGS)
            ):
                continue
            other_wiki, other_web, _ = uni[variant]
            listed = variant in tags
            if wiki < (120 if listed else 60) * other_wiki or web < (10 if listed else 5) * other_web:
                continue
            # Short bare forms in -in overlap with independently used
            # possessive, imperative, and verbal forms.
            if len(variant) <= 5 and variant.endswith("in") and other_web >= 40:
                continue
            if word.endswith("în") and variant.endswith("in"):
                copula_wiki, copula_web, _ = pairs.get(variant[:-2] + " in", ZERO)
                if copula_wiki >= 4 and copula_web >= 20:
                    continue
            nominal = False
            for ending in case_endings:
                if not variant.endswith(ending) or not word.endswith(ending):
                    continue
                bare = variant[:-len(ending)]
                head = word[:-len(ending)]
                if bare == head:
                    continue
                # Strong contrast in the inflected form can establish its
                # use even when both bare stems exist independently.
                if ending == "ên" and wiki >= 120 * other_wiki and web >= 10 * other_web:
                    continue
                if wiki >= 200 and wiki >= 240 * other_wiki and web >= 40 * other_web:
                    continue
                if all(
                    any(tag.startswith(("po:noun", "po:adj")) for tag in tags.get(stem, ()))
                    and uni.get(stem, ZERO)[1] >= 100 for stem in (bare, head)
                ):
                    nominal = True
                    break
            if nominal:
                continue
            candidates[variant].add(word)
    result = {}
    for variant, words in candidates.items():
        best = max(words, key=lambda word: (uni[word][0], uni[word][1], word))
        competing = alternatives[variant] | words
        clear = all(uni[best][0] >= 5 * uni[word][0] for word in competing - {best})
        if any(uni[word][0] >= 20 * uni[best][0] for word in alternatives[best]):
            clear = False
        result[variant] = best if clear else ""
    return result


def independent_join_neighbor(right, uni, tags):
    word_tags = tags.get(right, ())
    # Infinitives can be the nominal complement of a circumposition.
    circumflex = tags.get(right[:-2] + "în", ()) if right.endswith("in") else ()
    if any(tag.startswith("is:infinitive") for tag in (*word_tags, *circumflex)):
        return True
    wiki, web, domains = uni.get(right, ZERO)
    noun_forms = {right}
    if right.endswith(("e", "ê")):
        noun_forms.add(right[:-1])
    if right.endswith("in"):
        noun_forms.add(right[:-2] + "în")
    for form in noun_forms:
        _, form_web, form_domains = uni.get(form, ZERO)
        if form_web >= 40 and form_domains >= 10 and any(tag.startswith("po:noun") for tag in tags.get(form, ())):
            return True
    if web >= 100 and domains >= 15 and any(
        tag.startswith(("po:adp", "po:adv", "po:conj", "po:pron", "po:interj", "po:part", "po:num"))
        for tag in word_tags
    ):
        return True
    if len(right) == 2 and web >= 150 and domains >= 60:
        return True
    # Frequent stand-alone inflections and adjectives also allow an
    # independent reading across a phrase boundary.
    return wiki >= 20 and web >= 7000 and domains >= 500


def spacing_rules(uni, pairs, foreign, real, wrong, tags):
    joins = defaultdict(list)
    for phrase, (pw, pb, pd) in pairs.items():
        left, _, right = phrase.partition(" ")
        joined = left + right
        counts = uni.get(joined, ZERO)
        if left in PREPOSITIONS and right in real and len(right) >= 2 and joined not in real:
            jw, jb, jd = counts
            if (
                joined not in foreign and jw + jb >= 3 and pw >= 12 and pb >= 25
                and pw >= 20 * jw and pb >= 12 * jb and pd >= 4 * jd
            ):
                if joined in wrong and wrong[joined] != phrase:
                    wrong[joined] = ""
                else:
                    wrong[joined] = phrase
        if left not in PREFIXES or not HAWAR.fullmatch(right) or joined not in real:
            continue
        jw, jb, jd = counts
        # Require another attested inflection from the same present stem,
        # and a corresponding b- subjunctive for di-/na-.
        if left not in ("di", "na", "bi") or not right.endswith(("im", "in", "î", "e")):
            continue
        ending = next(s for s in ("im", "in", "î", "e") if right.endswith(s))
        stem = right[:-len(ending)]
        other = sum(sum(uni.get(left + stem + s, ZERO)[:2]) >= 8 for s in ("im", "in", "î", "e") if s != ending)
        alternants = {"bi": ("di", "na"), "na": ("b", "bi", "di"), "di": ("b", "bi")}[left]
        minimum_wiki = 5 if ending == "im" and jb >= 400 else 20
        noun_use = sum(sum(pairs.get(f"{prep} {right}", ZERO)[:2]) for prep in PREPOSITIONS if prep != left)
        # Bi can be a preposition followed by a short particle, including
        # a pronoun before the clitic ve in mixed or unaccented text.
        apart = right[:-2] if right.endswith("ve") else right
        bi_particle = left == "bi" and len(apart) <= 2 and sum(
            pairs.get(f"bi {form}", ZERO)[1] for form in {apart, apart[:-1] + "ê"} if form
        ) >= 5
        if (
            other < 2 or not any(sum(uni.get(prefix + right, ZERO)[:2]) >= 15 for prefix in alternants)
            or not stem or jw < minimum_wiki or jb < 40 or jd < 10
            or pb < (3 if ending == "im" else 6) or pd < 3
            or jw < 40 * pw or jb < 30 * pb or jd < 6 * pd
            or left == "bi" and right in real and noun_use >= max(30, 4 * (pw + pb))
            or independent_join_neighbor(right, uni, tags)
            or bi_particle
        ):
            continue
        joins[left].append(right)
    return {word: sorted(neighbors) for word, neighbors in sorted(joins.items())}


def near_rules(uni, pairs, web_total, foreign, real, wrong, reviewed):
    # A strong collocation can still have a valid reading with either
    # spelling. Require contextual review as well as frequency contrast.
    out = defaultdict(set)
    for entry in reviewed:
        where, neighbor, variant, word = entry["rule"]
        if entry["verdict"] != "approve" or entry["samples"] < 3:
            continue
        if where not in ("after", "before") or not all(map(HAWAR.fullmatch, (neighbor, variant, word))):
            continue
        if variant in wrong or word in wrong or variant in foreign and neighbor in foreign:
            continue
        if not all(token in real or common(uni.get(token, ZERO)) for token in (variant, word)):
            continue
        short_form = word[:-1] == variant and word.endswith(("ê", "î"))
        if not short_form and variant not in changes(word, PLAIN):
            continue
        correct = f"{word} {neighbor}" if where == "after" else f"{neighbor} {word}"
        observed = f"{variant} {neighbor}" if where == "after" else f"{neighbor} {variant}"
        pw, pb, pd = pairs.get(correct, ZERO)
        mw, mb, _ = pairs.get(observed, ZERO)
        _, wb, _ = uni.get(word, ZERO)
        _, vb, _ = uni.get(variant, ZERO)
        _, nb, _ = uni.get(neighbor, ZERO)
        if (
            mw + mb < 3 or pd < 7 or pw + pb < max(35, 8 * (mw + mb))
            or pw + 1 < 4 * mw or pb < 5 * mb
            or pb * web_total < 8 * wb * nb or (pb + 0.5) * (vb + 5) < 3 * (mb + 0.5) * (wb + 5)
        ):
            continue
        out[where, neighbor, variant].add(word)
    return [list(key) + [next(iter(fixes))] for key, fixes in sorted(out.items()) if len(fixes) == 1]


def collision_neighbors(pairs, wrong, near, reviewed):
    """Constrain approved homographs to their attested collocations."""
    used = {tuple(rule[:3]) for rule in near}
    grouped = defaultdict(set)
    for where, neighbor, variant, word, fallback_count in reviewed:
        key = where, neighbor, variant
        if key in used or variant in wrong or word in wrong or neighbor in wrong:
            continue
        if where == "before":
            correct, observed = f"{neighbor} {word}", f"{neighbor} {variant}"
        else:
            correct, observed = f"{word} {neighbor}", f"{variant} {neighbor}"
        support = sum(pairs.get(correct, ZERO)[:2])
        errors = max(sum(pairs.get(observed, ZERO)[:2]), fallback_count)
        if support >= 50 and support >= 20 * errors:
            grouped[key].add(word)
    return [list(key) + [next(iter(fixes))] for key, fixes in sorted(grouped.items()) if len(fixes) == 1]


def remove_chains(wrong, near, joins, codes):
    contextual = set()
    for side, neighbor, variant, *_ in near:
        contextual.add((neighbor, variant) if side == "before" else (variant, neighbor))
    contextual.update((prefix, word) for prefix, words in joins.items() for word in words)

    def clean(text):
        words = text.split()
        return (
            all(word not in wrong for word in words)
            and not any(char in codes for char in text)
            and not any(pair in contextual for pair in zip(words, words[1:]))
        )

    def terminal(fix):
        seen = set()
        while fix in wrong and fix not in seen and (following := wrong[fix]):
            if fix.translate(HAWAR_FOLD) != following.replace(" ", "").translate(HAWAR_FOLD):
                break
            seen.add(fix)
            fix = following
        return fix

    return (
        {word: final for word, fix in wrong.items() if clean(final := terminal(fix))},
        [row for row in near if clean(
            f"{row[1]} {row[3]}" if row[0] == "before" else f"{row[3]} {row[1]}"
        )],
        {prefix: kept for prefix, words in joins.items()
         if (kept := [word for word in words if clean(prefix + word)])},
    )


def code_rules(raw, uni, known):
    codes = {}
    for variant, canonical in LOOKALIKES.items():
        examples = [
            (word, row) for word, row in uni.items()
            if variant in word and word.replace(variant, canonical) in known
        ]
        if raw.get(f"U+{ord(variant):04X}", {}).get("counts") and len(examples) >= 3:
            codes[variant] = canonical
    return codes


def make(counts_path, output, foreign_dir, library_path, cache, reviewed_path, dropped_path=None):
    hunspell = load_hunspell(library_path)
    counts = json.loads(counts_path.read_text(encoding="utf-8"))
    uni, pairs = counts["uni"], counts["pairs"]
    foreign = foreign_words(foreign_dir)
    names = dictionary_names()
    decisions = json.loads(reviewed_path.read_text(encoding="utf-8"))
    reviewed = decisions["reviewed_neighbors"]
    sources, proposals = spelling_candidates(uni, foreign)
    check = sources | proposals.keys()
    check.update(word[:-1] for word in proposals if word.endswith("e"))
    check.update(word[:-2] for word in proposals if word.endswith("ye"))
    check.update(word for entry in reviewed for word in entry["rule"][1:])
    for pair in pairs:
        left, _, right = pair.partition(" ")
        if left in SPACING_PARTS and HAWAR.fullmatch(right):
            check.update((left + right, right))
    real = hunspell_batch(check, hunspell, cache)
    known = {word for word in sources if word in real or common(uni[word]) and word not in foreign}
    wrong = spelling_rules(uni, foreign, proposals, known, real, names)
    tags = dictionary_tags()
    joins = spacing_rules(uni, pairs, foreign, real, wrong, tags)
    near = near_rules(uni, pairs, counts["totals"]["web"]["words"], foreign, real, wrong, reviewed)
    codes = code_rules(counts["raw"], uni, known)
    protected = {entry["word"] for entry in decisions["protected_flattenings"] if entry["verdict"] == "protect"}
    western = foreign_words(foreign_dir, ("en", "de", "fr", "sv"))
    flattening = trusted_flattening(
        uni, pairs, western, tags, names, dictionary_names(include_flattened=False), protected,
        {variant for _, _, variant, _ in near},
    )
    for lexicon in ("de_DE_frami", "tr_TR"):
        words = set(wrong) | {word for _, _, word, _ in near}
        if lexicon == "de_DE_frami":
            words.update(flattening)
        accepted = hunspell_batch(
            words, hunspell, cache.with_name(f"{cache.stem}-{lexicon}.json"), foreign_dir / lexicon
        )
        wrong = {word: fix for word, fix in wrong.items() if word not in accepted}
        near = [rule for rule in near if rule[2] not in accepted or rule[1] not in foreign]
        if lexicon == "de_DE_frami":
            flattening = {word: fix for word, fix in flattening.items() if word not in accepted}
    flattening = {
        word: fix for word, fix in flattening.items()
        if word not in wrong and fix not in wrong and fix not in flattening
    }
    for lexicon in ("en_US", "fr_FR", "sv_SE"):
        accepted = hunspell_batch(
            set(flattening), hunspell, cache.with_name(f"{cache.stem}-{lexicon}.json"), foreign_dir / lexicon,
        )
        flattening = {word: fix for word, fix in flattening.items() if word not in accepted}
    print("Added trusted flattenings:", len(flattening))
    wrong.update(flattening)
    # Reconstruct the released inventory before applying the reviewed subtractions.
    wrong.pop("bêhele", None)
    wrong["behele"] = "bêhele"
    released = wrong
    wrong, dropped = subtract_collisions(released, uni, lexical_inventory(), real, decisions)
    for stem, target in decisions["standard_verb_stems"].items():
        for prefix in ("di", "na"):
            for ending in PERSON_ENDINGS:
                wrong[prefix + stem + ending] = prefix + target + ending
    near.extend(collision_neighbors(pairs, wrong, near, decisions["approved_collocations"]))

    names = set(decisions["protected_names"])
    joins = {
        prefix: kept for prefix, words in joins.items()
        if (kept := [word for word in words if not protected_name(word, names)])
    }
    approved = {tuple(row) for row in decisions["retained_neighbors"]}
    lowercase = {tuple(row) for row in decisions.get("lowercase_neighbors", [])}
    near = [
        row + ["lowercase"] if tuple(row) in lowercase else row
        for row in near
        if tuple(row) in lowercase or (tuple(row) in approved and not protected_name(row[2], names))
    ]
    wrong, near, joins = remove_chains(wrong, near, joins, codes)
    for word in released.keys() - wrong.keys() - dropped.keys():
        dropped[word] = "Replacement triggers another rule"
    old_web = sum(uni.get(word, ZERO)[1] for word in released)
    retained_web = sum(uni.get(word, ZERO)[1] for word in wrong)
    print(f"Released rules: {len(released):,}. Retained web uses: {retained_web:,}/{old_web:,}.")
    if dropped_path:
        ranked = sorted(dropped, key=lambda word: (-uni.get(word, ZERO)[1], word))
        with dropped_path.open("w", encoding="utf-8") as stream:
            print("word", "released_fix", "training_web", "reason", sep="\t", file=stream)
            for word in ranked[:200]:
                print(word, released[word], uni.get(word, ZERO)[1], dropped[word], sep="\t", file=stream)
    rules = {
        "codes": codes,
        # Vazirmatn lacks the combining circumflex glyph for dotless ı + U+0302.
        "code_seqs": [],
        "wrong": dict(sorted(wrong.items())),
        "wrong_lowercase": sorted(set(decisions["lowercase_words"]) & wrong.keys()),
        "near": near,
        "join_next": joins,
        "join_prev": {},
    }
    write_json(output, rules)
    print({field: len(value) for field, value in rules.items()})
    print("No unique fix:", sum(not fix for fix in wrong.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--counts", type=Path, default=DATA / "counts-kmr.json")
    parser.add_argument("--output", type=Path, default=ROOT / "rules/kmr.json")
    parser.add_argument("--foreign", type=Path, default=INPUTS)
    parser.add_argument("--hunspell", type=Path, help="path to the Hunspell shared library")
    parser.add_argument("--cache", type=Path, default=DATA / "kmr-hunspell-cache.json")
    parser.add_argument("--reviewed", type=Path, default=REVIEWED)
    parser.add_argument("--dropped", type=Path, help="write the 200 highest-use removals and reasons")
    args = parser.parse_args()
    make(args.counts, args.output, args.foreign, args.hunspell, args.cache, args.reviewed, args.dropped)
