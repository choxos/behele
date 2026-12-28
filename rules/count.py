#!/usr/bin/env -S .venv/bin/python -B
"""Count Unicode words and one-space neighbors in Bêhele's local corpora."""

import argparse
import bz2
import hashlib
import html
import json
import pickle
import random
import re
import unicodedata
from collections import Counter, defaultdict
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from xml.etree import ElementTree

import regex

DATA = Path(__file__).resolve().parents[1] / "data"
SAMPLE_SIZE = 20_000
SEED = 7
PAIR_VOCAB = 12_000
BOILERPLATE_DOCUMENTS = 20
BOILERPLATE_LENGTH = 160
APOSTROPHES = "'’‘ʼ＇"
CKB_MAP = str.maketrans("يىكھ", "ییکه", "\u0640\u0670" + "".join(map(chr, range(0x64B, 0x656))))
KMR_MAP = str.maketrans({**dict.fromkeys(APOSTROPHES[1:], "'"), "İ": "i", "I": "i"})
PRESENTATION = re.compile(r"[\ufb50-\ufeff]")
LETTER = r"[\p{L}--['’‘ʼ＇]]"
BODY = r"[\p{L}\p{M}\u200c\u200d--['’‘ʼ＇]]"
WORD = regex.compile(
    rf"[\u200c\u200d]*{LETTER}{BODY}*(?:['’‘ʼ＇]{LETTER}{BODY}*)*", regex.V1
)
SENTENCE = re.compile(r"(?<=[.!?؟…])\s+|\n+")
URL_BODY = r"(?:https?://|ftp://|//(?=[^\s/]+\.)|www\.)[^\s<>\[\]\"'،؛؟]+"
URL = re.compile(URL_BODY, re.I)
EXTERNAL_LINK = re.compile(r"\[" + URL_BODY + r"(?:\s+([^\]\n]*))?\]", re.I)
WIKI_CURLY = re.compile(r"\{\{\{?|\{\||\}\}|\|\}")
WIKI_CLOSERS = {"{{{": "}}}", "{{": "}}", "{|": "|}"}
WIKI_LINK = re.compile(r"\[\[((?:[^\[\]]++|\[(?!\[)|\](?!\]))*)\]\]")
WIKI_NS = re.compile(r"^\s*:?\s*[^:|\n]+:")
WIKI_BLOCK = re.compile(
    r"<(ref|references|gallery|imagemap|math|score|timeline|syntaxhighlight|source|code|table|style|script)"
    r"\b(?:(?:[^<>]*?/\s*>)|[^<>]*>.*?</\1\s*>)",
    re.I | re.S,
)
WIKI_TAG = re.compile(r"</?[a-zA-Z][\w:-]*(?:\s[^<>]*?)?/?>")
WIKI_BREAK = re.compile(r"</?(?:br|p|div|li|ul|ol|blockquote|poem)\b[^<>]*>", re.I)
WIKI_ENTITY = re.compile(r"&(?:#[xX][0-9a-fA-F]+|#\d+|[a-zA-Z][a-zA-Z0-9]+);")
WIKI_LINE = re.compile(r"^[ \t]*(?:[|!{}].*|__\w+__\s*)$|^\s*=+|=+\s*$", re.M)
WIKI_QUOTES = re.compile(r"'{2,5}")
LINE_SPACE = re.compile(r"\s+")
BADINI = re.compile(r"\b(?:ئەڤ|ئەڤە|ڤێ|ڤان|یێت|یێن|دگەل|هەڤ|دێ|دڤێت|ژێ)\b")
SORANI = re.compile(r"\b(?:لە|بە|لەگەڵ|ئەو|ئەم|ئەوە|کە|دەبێت|کردووە|بووە)\b")
TURKISH = re.compile(r"\b(?:ve|icin|için|bir|olarak|daha|olan|değil|kadar|sonra|önce|ile|tarafından|hakkında|çok|veya|ancak)\b")
KURMANJI = re.compile(r"\b(?:û|ji|bi|ev|ew|jî|ku|yan|wek|xwe|her|nava|dike|dikin|heke|li|hêj)\b")
SCRIPT = {lang: regex.compile(rf"\p{{Script={script}}}+") for lang, script in (("ckb", "Arabic"), ("kmr", "Latin"))}
ANY_LETTER = regex.compile(r"\p{L}+")
RAW_RE = {
    "ckb": re.compile(r"ه\u200c|[يكىةهھە]"),
    "kmr": re.compile(r"[ıİğĞöÖüÜșȘâÂ\u0302\u0327'’‘ʼ＇]"),
}
ALL_APOSTROPHES = re.compile(r"['’‘ʼ＇]")
FINAL_HEH = regex.compile(r"\p{L}\p{M}*([هھ])[\p{M}\u0640]*\Z")
LOOSE = {"ckb": {"دە", "ئە", "نا", "تر", "ترین", "یش"}, "kmr": {"di", "ji", "na"}}


def canon(text, lang):
    """Canonicalize spelling while preserving prose and foreign letters."""
    if lang == "ckb":
        if PRESENTATION.search(text):
            text = PRESENTATION.sub(lambda m: unicodedata.normalize("NFKC", m[0]), text)
        # Bare final heh is ambiguous. Only the explicit heh-ZWNJ sequence is folded.
        return text.translate(CKB_MAP).replace("ه\u200c", "ە")
    if lang == "kmr":
        text = unicodedata.normalize("NFC", text).translate(KMR_MAP).lower()
        return unicodedata.normalize("NFC", text.replace("i\u0307", "i"))
    raise ValueError(f"Unknown language {lang!r}")


@lru_cache(maxsize=65_536)
def word_forms(word, lang):
    normalized = canon(word, lang)
    return tuple(WORD.findall(normalized)) if " " in normalized else ((normalized,) if normalized else ())


def tokenize(text, lang):
    for word in WORD.findall(text):
        yield from word_forms(word, lang)


def is_heldout(key):
    return int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest(), "big") % 10 < 2


def strip_wiki_curly(text):
    """Remove balanced templates, template parameters, and tables in one scan."""
    pieces, closers = [], []
    cursor = kept = 0
    while match := WIKI_CURLY.search(text, cursor):
        cursor = match.end()
        if closer := WIKI_CLOSERS.get(match[0]):
            if not closers:
                pieces.extend((text[kept:match.start()], "\n"))
            closers.append(closer)
        elif closers and text.startswith(closers[-1], match.start()):
            cursor = match.start() + len(closers.pop())
            if not closers:
                kept = cursor
        elif closers:
            cursor = match.start() + 1
    if not closers:
        pieces.append(text[kept:])
    return "".join(pieces)


def wiki_text(text):
    text = html.unescape(text)
    text = re.sub(r"<!--.*?(?:-->|\Z)", "\n", text, flags=re.S)
    text = WIKI_BLOCK.sub("\n", text)
    text = strip_wiki_curly(text)
    text = EXTERNAL_LINK.sub(lambda m: m[1] or "\n", text)
    while "[[" in text:
        # Resolve innermost links first. File, category and other namespace links carry metadata.
        cleaned = WIKI_LINK.sub(
            lambda m: "\n" if WIKI_NS.match(m[1]) else (m[1].rsplit("|", 1)[-1] or m[1].split("|", 1)[0]),
            text,
        )
        if cleaned == text:
            break
        text = cleaned
    text = URL.sub("\n", text)
    text = WIKI_BREAK.sub("\n", text)
    text = WIKI_TAG.sub("", text)
    text = WIKI_ENTITY.sub("", text)
    text = WIKI_LINE.sub("\n", text)
    return WIKI_QUOTES.sub("", text)


def wiki_pages(path, totals):
    with bz2.open(path) as stream:
        events = ElementTree.iterparse(stream, events=("start", "end"))
        _, root = next(events)
        prefix = root.tag.removesuffix("mediawiki")
        page = prefix + "page"
        for event, elem in events:
            if event != "end" or elem.tag != page:
                continue
            totals["documents_seen"] += 1
            if elem.findtext(prefix + "ns") != "0":
                totals["non_articles"] += 1
            elif elem.find(prefix + "redirect") is not None:
                totals["redirects"] += 1
            else:
                doc_id = elem.findtext(prefix + "id")
                if not doc_id:
                    raise ValueError("Wiki article is missing a page ID")
                revisions = elem.findall(prefix + "revision")
                revision = revisions[-1] if revisions else None
                body = revision.findtext(prefix + "text") if revision is not None else None
                yield doc_id, body or ""
            root.clear()


def language_filter(text, lang):
    sample = text[:4096]
    letters = sum(map(len, ANY_LETTER.findall(sample)))
    if letters >= 40 and sum(map(len, SCRIPT[lang].findall(sample))) * 5 < letters:
        return "other_script"
    if lang == "ckb":
        hits = BADINI.findall(sample)
        if len(hits) >= 5 and len(set(hits)) >= 3 and len(hits) > 3 * len(SORANI.findall(sample)):
            return "badini_markers"
    else:
        sample = canon(sample, lang)
        hits = TURKISH.findall(sample)
        if len(hits) >= 8 and len(set(hits)) >= 4 and len(hits) > 3 * len(KURMANJI.findall(sample)):
            return "turkish_markers"
    return None


def hostname(url):
    if not url:
        return ""
    try:
        return (urlsplit(url).hostname or "").rstrip(".").removeprefix("www.")
    except ValueError:
        return ""


def line_keys(text):
    for line in text.splitlines():
        stripped = line.strip()
        if 0 < len(stripped) <= BOILERPLATE_LENGTH:
            plain = LINE_SPACE.sub(" ", stripped).casefold()
            if any(ch.isalpha() for ch in plain):
                yield line, hashlib.blake2b(plain.encode("utf-8"), digest_size=8).digest()
                continue
        yield line, None


class Reservoir:
    def __init__(self, lang):
        self.lang = lang
        self.rng = random.Random(SEED)
        self.seen = 0
        self.sentences = []

    def add(self, text):
        for part in SENTENCE.split(text):
            sentence = part.strip()
            if not 5 <= len(sentence.split()) <= 40:
                continue
            if not 5 <= sum(1 for _ in tokenize(sentence, self.lang)) <= 40:
                continue
            self.seen += 1
            if len(self.sentences) < SAMPLE_SIZE:
                self.sentences.append(sentence)
            elif (index := self.rng.randrange(self.seen)) < SAMPLE_SIZE:
                self.sentences[index] = sentence


def read_pickle(stream):
    while True:
        try:
            yield pickle.load(stream)
        except EOFError:
            return


def prepare_wiki(work, lang, totals, sample):
    path = DATA / f"{lang}-wiki.xml.bz2"
    with work.open("wb") as spool:
        for key, body in wiki_pages(path, totals):
            text = wiki_text(body)
            if is_heldout(key):
                totals["heldout_documents"] += 1
                sample.add(text)
            else:
                totals["training_documents"] += 1
                pickle.dump(text, spool, protocol=5)


def prepare_web(work, lang, totals, sample):
    from pyarrow.parquet import ParquetFile

    path = DATA / f"{lang}-web.parquet"
    repeats = Counter()
    with ExitStack() as files, ParquetFile(path) as parquet:
        print(lang, "Parquet columns", ", ".join(parquet.schema_arrow.names), flush=True)
        columns = ["id", "url", "text"]
        buckets = [files.enter_context((work / f"web-{i:02x}").open("wb")) for i in range(64)]
        for batch in parquet.iter_batches(batch_size=512, columns=columns, use_threads=False):
            rows = batch.to_pydict()
            for key, url, text in zip(*(rows[col] for col in columns)):
                totals["documents_seen"] += 1
                if not (key or url) or not text:
                    totals["missing_key_or_text"] += 1
                    continue
                held = is_heldout(key or url)
                if held:
                    totals["heldout_documents"] += 1
                if reason := language_filter(text, lang):
                    totals[f"{reason}_{'heldout' if held else 'training'}"] += 1
                    continue
                text = URL.sub("\n", text)
                if held:
                    sample.add(text)
                    continue
                totals["training_documents"] += 1
                domain = hostname(url)
                totals["training_documents_without_domain"] += not domain
                repeats.update({key for _, key in line_keys(text) if key is not None})
                bucket = hashlib.blake2b(domain.encode("utf-8"), digest_size=1).digest()[0] % len(buckets)
                pickle.dump((domain, text), buckets[bucket], protocol=5)
    return {key for key, n in repeats.items() if n >= BOILERPLATE_DOCUMENTS}


def web_documents(work, boilerplate, totals=None):
    domain_id = 0
    for shard in sorted(work.glob("web-*")):
        with shard.open("rb") as stream:
            # Sort offsets, so a large host does not keep its document bodies in RAM.
            hosts = defaultdict(list)
            while True:
                offset = stream.tell()
                try:
                    domain, _ = pickle.load(stream)
                except EOFError:
                    break
                hosts[domain].append(offset)
            for domain, offsets in hosts.items():
                domain_id += 1
                for offset in offsets:
                    stream.seek(offset)
                    _, text = pickle.load(stream)
                    lines = []
                    dropped = 0
                    for line, key in line_keys(text):
                        if key in boilerplate:
                            dropped += 1
                            if totals is not None:
                                totals["boilerplate_lines_dropped"] += 1
                                totals["boilerplate_words_dropped"] += len(WORD.findall(line))
                        else:
                            lines.append(line)
                    if totals is not None and dropped:
                        totals["training_documents_with_boilerplate"] += 1
                        if not any(line.strip() for line in lines):
                            totals["training_documents_emptied"] += 1
                    yield "\n".join(lines), domain_id if domain else 0


class Tally(dict):
    """Wiki, web and unique host counts. Web documents arrive grouped by host."""

    def add(self, counts, source, domain):
        for word, n in counts.items():
            row = self.get(word)
            if row is None:
                self[word] = [n, 0, 0, 0] if source == 0 else [0, n, int(bool(domain)), domain]
                continue
            row[source] += n
            if domain and row[3] != domain:
                row[2] += 1
                row[3] = domain


def codepoint(char):
    return f"U+{ord(char):04X}"


@lru_cache(maxsize=65_536)
def raw_tags(word, lang):
    tags = []
    for match in RAW_RE[lang].findall(word):
        tags.append("U+0647 U+200C" if len(match) == 2 else codepoint(match))
        if len(match) == 2:
            tags.append("U+0647")
    if lang == "ckb":
        if word.endswith(("ه", "ھ")) or unicodedata.category(word[-1]).startswith("M") or word.endswith("ـ"):
            if final := FINAL_HEH.search(word):
                tags.append(f"final {codepoint(final[1])}")
        if word.startswith(("ر", "ڕ")):
            tags.append(f"initial {codepoint(word[0])}")
    return tags


def count_words(documents, lang, source, totals, uni, raw, spellings):
    for text, domain in documents:
        surfaces = Counter(WORD.findall(text))
        words = Counter()
        tags = Counter()
        tagged_words = {}
        for word, n in surfaces.items():
            for form in word_forms(word, lang):
                words[form] += n
            if features := raw_tags(word, lang):
                tagged_words[word] = n
                for feature in features:
                    tags[feature] += n
        if lang == "kmr":
            tags.update("all " + codepoint(char) for char in ALL_APOSTROPHES.findall(text))
        uni.add(words, source, domain)
        raw.add(tags, source, domain)
        spellings.add(tagged_words, source, domain)
        totals["words"] += words.total()
        totals["documents_with_words"] += bool(words)


def count_pairs(documents, lang, source, totals, pairs, vocab, loose_neighbors):
    loose = LOOSE[lang]
    for text, domain in documents:
        counts = Counter()
        prev, end = "", -2
        for match in WORD.finditer(text):
            forms = word_forms(match[0], lang)
            if not forms:
                prev, end = "", match.end()
                continue
            first = forms[0]
            if match.start() == end + 1 and text[end] == " ":
                totals["one_space_pairs"] += 1
                if (
                    prev in vocab and first in vocab
                    or prev in loose and first in loose_neighbors
                    or first in loose and prev in loose_neighbors
                ):
                    counts[prev, first] += 1
            prev, end = forms[-1], match.end()
        pairs.add(counts, source, domain)


def raw_report(raw, spellings, lang):
    results = {tag: {"counts": row[:3], "examples": {}} for tag, row in raw.items()}
    for word in sorted(spellings, key=lambda w: -sum(spellings[w][:2])):
        for tag in set(raw_tags(word, lang)):
            examples = results[tag]["examples"]
            if len(examples) < 10:
                examples[word] = spellings[word][:3]
            all_row = results.get(f"all {tag}")
            if all_row is not None and len(all_row["examples"]) < 10:
                all_row["examples"][word] = spellings[word][:3]
    return results


def stage_json(path, value):
    with path.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, separators=(",", ":"))
        stream.write("\n")


def count(lang):
    inputs = [DATA / f"{lang}-{name}" for name in ("wiki.xml.bz2", "web.parquet")]
    before = [(p.stat().st_size, p.stat().st_mtime_ns) for p in inputs]
    totals = {source: Counter() for source in ("wiki", "web")}
    heldout = {}
    work_root = DATA / "tmp"
    work_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=f"behele-{lang}-", dir=work_root) as tmp:
        work = Path(tmp)
        wiki = work / "wiki"
        wiki_sample, web_sample = Reservoir(lang), Reservoir(lang)
        prepare_wiki(wiki, lang, totals["wiki"], wiki_sample)
        print(lang, "wiki prepared", dict(totals["wiki"]), flush=True)
        boilerplate = prepare_web(work, lang, totals["web"], web_sample)
        totals["web"]["boilerplate_signatures"] = len(boilerplate)
        print(lang, "web prepared", dict(totals["web"]), flush=True)
        for source, sample in (("wiki", wiki_sample), ("web", web_sample)):
            heldout[source] = sample.sentences
            totals[source]["eligible_heldout_sentences"] = sample.seen
            totals[source]["sampled_heldout_sentences"] = len(sample.sentences)
            if len(sample.sentences) < SAMPLE_SIZE:
                raise ValueError(f"{lang} {source}: only {sample.seen} eligible held-out sentences")

        uni, raw, spellings = Tally(), Tally(), Tally()
        with wiki.open("rb") as stream:
            count_words(((text, 0) for text in read_pickle(stream)), lang, 0, totals["wiki"], uni, raw, spellings)
        count_words(web_documents(work, boilerplate, totals["web"]), lang, 1, totals["web"], uni, raw, spellings)
        print(lang, "unigrams counted", len(uni), flush=True)
        raw = raw_report(raw, spellings, lang)
        del spellings
        vocab = set(sorted(uni, key=lambda w: (-sum(uni[w][:2]), w))[:PAIR_VOCAB])
        loose_neighbors = {word for word, row in uni.items() if row[0] + row[1] >= 5}
        pairs = Tally()
        with wiki.open("rb") as stream:
            count_pairs(((text, 0) for text in read_pickle(stream)), lang, 0, totals["wiki"], pairs, vocab, loose_neighbors)
        count_pairs(web_documents(work, boilerplate), lang, 1, totals["web"], pairs, vocab, loose_neighbors)
        print(lang, "pairs counted", len(pairs), flush=True)
        if before != [(p.stat().st_size, p.stat().st_mtime_ns) for p in inputs]:
            raise RuntimeError("Corpus inputs changed during counting")

        result = {
            "uni": {word: row[:3] for word, row in uni.items() if row[0] + row[1] > 1},
            "raw": raw,
            "pairs": {" ".join(words): row[:3] for words, row in pairs.items() if row[0] + row[1] >= 3},
            "totals": totals,
            "method": {
                "heldout": "SHA-256 of page ID or FineWeb ID (URL fallback), modulo 10 below 2",
                "seed": SEED,
                "domains": "distinct URL hosts, lowercased and without www. or a trailing dot",
                "pairs": f"both words in top {PAIR_VOCAB} combined, or a tracked loose word beside a word seen at least five times",
                "loose_words": sorted(LOOSE[lang]),
                "boilerplate": f"casefolded whitespace-normalized lines of at most {BOILERPLATE_LENGTH} characters in at least {BOILERPLATE_DOCUMENTS} distinct training rows",
                "inputs": {p.name: {"bytes": size, "mtime_ns": stamp} for p, (size, stamp) in zip(inputs, before)},
            },
        }
        print(lang, "retained", len(result["uni"]), "unigrams and", len(result["pairs"]), "pairs", flush=True)
        print(lang, "totals", json.dumps(totals, ensure_ascii=False), flush=True)
        stage_json(work / "counts.json", result)
        stage_json(work / "heldout.json", heldout)
        (work / "counts.json").replace(DATA / f"counts-{lang}.json")
        (work / "heldout.json").replace(DATA / f"heldout-{lang}.json")


def check():
    assert canon("ﻛِـتاب ي ى ھ ه\u200c شەه", "ckb") == "کتاب ی ی ه ە شەه"
    assert canon("I İ I\u0307 S\u0327 e\u0302 ı Ğ Ö Ü d’AV", "kmr") == "i i i ş ê ı ğ ö ü d'av"
    assert list(tokenize("زمان ه\u200cورامان العربية فارسی Türkçe abcە d’AV", "ckb")) == [
        "زمان", "ەورامان", "العربیة", "فارسی", "Türkçe", "abcە", "d’AV"
    ]
    text = wiki_text("{{Infobox|raw={{inner|}}|arg={{{name}}}}} [[Target|label]] [[Category:Hidden]] "
                     "[[Wêne:Example.svg|thumb|[https://example.org hidden] [other]]] "
                     "{| class=\"wikitable\"\n| hidden || more hidden\n|} <ref>cite web</ref> "
                     "[https://example.org caption] https://example.org/x")
    assert list(tokenize(text, "kmr")) == ["label", "caption"], text
    pairs = Tally()
    count_pairs([("di kim, di  kim\ndi\tkim di\u00a0kim", 0)], "kmr", 0, Counter(), pairs, {"di", "kim"}, set())
    assert pairs["di", "kim"] == [1, 0, 0, 0]
    print("canon, tokenizer, wiki text and one-space pair checks passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lang", nargs="?", choices=("ckb", "kmr"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        check()
    elif args.lang:
        count(args.lang)
    else:
        parser.error("choose ckb, kmr, or --check")
