# بێهەڵە · Bêhele

Bêhele means “without error.” These Kurdish proofreading fonts underline selected spelling and typing errors as you write. Bêhele Sorani is for Sorani in Arabic script. Bêhele Kurmanji is for Kurmanji in the Latin Hawar alphabet. Choose Regular for underlines or Notes for underlines and small green hints where a simple correction is available. The font only draws marks. Copying the text gives you what you typed.

[Try Bêhele on the web](https://choxos.github.io/behele/) · [Download fonts](fonts/) · [Test results](RESULTS.md)

![بێهەلە, a misspelling of بێهەڵە, with a red underline](docs/preview.png)

## سۆرانی

بێهەڵە فۆنتێکە بۆ ڕاستکردنەوەی نووسینی سۆرانی. هێڵی سوور هەڵەی نووسین نیشان دەدات. هێڵی شین نیشان دەدات کە پیتەکە لە ڕووکاردا دروستە، بەڵام کۆدەکەی هەڵەیە. لە جۆری Notes دا پیتی دروست بە سەوزی دەردەکەوێت و کەوانەی سەوز نیشان دەدات کە بۆشاییەکە دەبێت بسڕدرێتەوە. فۆنتەکە دەقەکەت ناگۆڕێت.

| دەینووسیت | نیشانە | ڕاستەکەی |
| --- | --- | --- |
| هەمو | هێڵی سوور لە ژێر وشەکە | هەموو |
| کهس | هێڵی سوور لە ژێر ه | کەس |
| كورد | هێڵی شین لە ژێر ك | کورد |
| ئێمه | هێڵی شین لە ژێر ه | ئێمە |
| ئه‌م | هێڵی شین لە ژێر ه | ئەم |
| دە چم | هێڵی سوور لە ژێر دە | دەچم |
| پێک دیت | هێڵی سوور لە ژێر دیت لە تەنیشت پێک | پێک دێت |

فایلی TTF دابمەزرێنە و لە بەرنامەی نووسینەکەتدا Bêhele Sorani یان Bêhele Sorani Notes هەڵبژێرە. وشەی بێ هێڵیش دەکرێت هەڵە بێت.

## Kurmancî

Bêhele Kurmanji ji bo nivîsa Kurmancî bi alfabeya Hawar e. Xeta sor şaşiyekê nîşan dide. Xeta şîn tîpeke ku rast xuya dike lê koda wê şaş e nîşan dide. Di Notes de tîpa rast bi kesk xuya dike. Kevana kesk dibêje ku valahî bê rakirin. Font nivîsa te naguherîne.

| Tu dinivîsî | Nîşan | Rast |
| --- | --- | --- |
| cawa | Xeta sor di bin peyvê de | çawa |
| baș | Xeta şîn di bin ș de | baş |
| na xwaze | Xeta sor di bin na de | naxwaze |
| bi kurdi | Xeta sor di bin kurdi de, li kêleka bi | bi kurdî |

Pelê TTF saz bike û di bernameya xwe ya nivîsandinê de Bêhele Kurmanji an Bêhele Kurmanji Notes hilbijêre. Peyveke bê xet jî dikare şaş be.

## Numbers

| Measure | Sorani | Kurmanji |
| --- | ---: | ---: |
| Wikipedia words counted for rule development | 10,038,006 | 5,942,152 |
| FineWeb-2 words counted for rule development | 164,033,477 | 155,880,180 |
| Whole-word rules | 50,000 | 44,289 |
| Neighbor rules | 20 | 229 |
| Regular WOFF2, bytes | 911,840 | 347,652 |
| Notes WOFF2, bytes | 1,101,472 | 443,300 |

Corpus counts are from the [corpus measurements](RESULTS.md#corpus-and-holdout). Rule counts are the lengths of `wrong` and `near` in [rules/](rules/). Font sizes are byte counts of the files in [fonts/](fonts/).

## Use it

**On your computer.** Install the [Sorani Regular](fonts/BeheleSorani-Regular.ttf), [Sorani Notes](fonts/BeheleSoraniNotes-Regular.ttf), [Kurmanji Regular](fonts/BeheleKurmanji-Regular.ttf), or [Kurmanji Notes](fonts/BeheleKurmanjiNotes-Regular.ttf) TTF and select it in your editor. Marks require support for OpenType contextual substitutions and color fonts. Give Notes extra line spacing if hints crowd the next line.

**On a web page.** Put the WOFF2 beside your stylesheet. For Sorani, give the text element `lang="ckb" dir="rtl"`. For Kurmanji, use `lang="kmr"` and the Kurmanji font file.

```css
@font-face {
  font-family: "Bêhele Sorani";
  src: url("BeheleSorani-Regular.woff2") format("woff2");
}

.proofreading[lang="ckb"] {
  font-family: "Bêhele Sorani", sans-serif;
  font-feature-settings: "calt" 1;
}
```

**In a typing box.** Give the textarea `class="proofreading"` and `lang="ckb" dir="rtl"`. If Chromium keeps an old underline after an edit, alternate between these equivalent font settings to request a redraw.

```js
const box = document.querySelector("textarea.proofreading");
let flip = false;
box.addEventListener("input", () => {
  flip = !flip;
  box.style.fontFeatureSettings = flip ? '"calt" 1' : '"calt" 1, "kern" 1';
});
```

**To fix the text itself.** [examples/fix.js](examples/fix.js) applies the matching rules and writes corrected text to standard output. Read the result before using it.

```sh
node examples/fix.js ckb 'من دە چم.'
node examples/fix.js kmr 'Ez bi kurdi diaxivim.'
```

## Limits

Bêhele misses many errors and sometimes marks valid words, names, and passages in other languages. A word can lose its mark when a line break separates it from the neighbor that decides the rule. Badini in Arabic script is outside the coverage. DirectWrite, Microsoft Word, and Windows were not tested. See [RESULTS.md](RESULTS.md) for recall and known differences between the font and fixer.

## How it works

The rule scripts use Wikipedia and FineWeb-2 word and neighbor counts, with dictionaries to check candidate words. The builder compiles the rules into OpenType `calt` substitutions. Color glyphs add lines and hints without advancing the text. The Sorani rules use letter context and exceptions to distinguish `ه` used for `ە` from genuine `ه`. The Kurmanji rules check selected Hawar spelling and spacing slips. The fixer reads the same rule files.

## Build and test

From the repository root, with Python and Node.js installed:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B build_font.py ckb
.venv/bin/python -B build_font.py ckb --notes
.venv/bin/python -B build_font.py kmr
.venv/bin/python -B build_font.py kmr --notes
.venv/bin/python -B docs/build.py
.venv/bin/python -B test/test_rules.py ckb --fonts fonts
.venv/bin/python -B test/test_rules.py kmr --fonts fonts
.venv/bin/python -B test/test_notes.py ckb --fonts fonts
.venv/bin/python -B test/test_notes.py kmr --fonts fonts
node test/fix_cases.js
```

The font build uses the supplied rule files. The demo files are in [docs/](docs/).

### Regenerate the rules

Install the Hunspell shared library using Homebrew on macOS or your Linux package manager. On Debian and Ubuntu, the runtime package is `libhunspell-1.7-0` where available. For byte-for-byte reproduction, use Hunspell **1.7.2**. Package versions vary. If your package manager supplies a different version, build the [Hunspell 1.7.2 release](https://github.com/hunspell/hunspell/releases/tag/v1.7.2) outside this repository and pass its shared library to both scripts with `--hunspell PATH`.

On macOS with the command line developer tools, this builds the 1.7.2 shared library used for the byte comparison.

```sh
hunspell_build=$(mktemp -d /tmp/behele-hunspell.XXXXXXXX)
HUNSPELL_LIBRARY="$hunspell_build/libhunspell-1.7.dylib"
curl --disable -fL https://codeload.github.com/hunspell/hunspell/tar.gz/refs/tags/v1.7.2 \
  -o "$hunspell_build/source.tar.gz" &&
  printf '%s  %s\n' 69fa312d3586c988789266eaf7ffc9861d9f6396c31fc930a014d551b59bbd6e \
    "$hunspell_build/source.tar.gz" | shasum -a 256 -c - &&
  tar -xf "$hunspell_build/source.tar.gz" -C "$hunspell_build" &&
  c++ -O2 -std=c++17 -dynamiclib -o "$HUNSPELL_LIBRARY" \
    "$hunspell_build"/hunspell-1.7.2/src/hunspell/*.cxx
```

From the repository root, check the counter and fetch the pinned inputs. Fetching requires curl and unzip and uses about 1.5 GB for the corpora.

```sh
.venv/bin/python -m pip install pyarrow
.venv/bin/python -B rules/count.py --check
rules/fetch.sh
```

To create `data/counts-ckb.json` and `data/counts-kmr.json`, run `rules/count.py` with `ckb` and then `kmr` as the language argument, using `.venv/bin/python -B` as above. Counting can take much longer than the self-check. It also writes separate holdout files. If both counts already exist, fetch only the lexical inputs with `rules/fetch.sh --dictionaries-only`.

```sh
.venv/bin/python -B rules/make_ckb.py --hunspell "$HUNSPELL_LIBRARY"
.venv/bin/python -B rules/make_kmr.py --hunspell "$HUNSPELL_LIBRARY"
```

Set `HUNSPELL_LIBRARY` to the path of the 1.7.2 shared library, or omit the flag and its argument to use the library installed on the system. These commands replace `rules/ckb.json` and `rules/kmr.json`. Use `--output PATH` on either command to compare a fresh build before replacing a rule file. Corpora, counts, lexical inputs, and caches stay under the ignored `data/` directory. Kurmanji review decisions are in `rules/reviewed_kmr.json`. Source revisions and snapshot dates are listed in [THIRD_PARTY.md](THIRD_PARTY.md).

## Credits and license

The letter shapes come from Vazirmatn by Saber Rastikerdar and contributors. The design and parts of the code come from Ghalatyab by Mehdi Allahyari. Geist Proof by Sam Schooler supplied the original idea. See [THIRD_PARTY.md](THIRD_PARTY.md).

The fonts are under the [SIL Open Font License](OFL.txt). The code is under the [MIT License](LICENSE).
