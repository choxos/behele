# Third-party sources

## Fonts, code, and design

| Source | Use in Bêhele | License |
| --- | --- | --- |
| [Vazirmatn](https://github.com/rastikerdar/vazirmatn/tree/v33.003) by Saber Rastikerdar and contributors | Base letter shapes and layout tables from `sources/Vazirmatn-Regular.ttf`. | [SIL Open Font License 1.1](https://github.com/rastikerdar/vazirmatn/blob/v33.003/OFL.txt), copied in [OFL.txt](OFL.txt). |
| [Ghalatyab](https://github.com/mallahyari/ghalatyab) by Mehdi Allahyari | Design and parts of the code for contextual marks, the font builder, and the web editor. | [MIT for the code](https://raw.githubusercontent.com/mallahyari/ghalatyab/main/LICENSE). The original MIT notice is in [licenses/ghalatyab-MIT.txt](licenses/ghalatyab-MIT.txt). |
| [Geist Proof](https://github.com/samschooler/geist-proof) by Sam Schooler | Original idea of proofreading in an OpenType font. Used as inspiration only. | The [Geist Proof font is under the SIL OFL](https://github.com/samschooler/geist-proof/blob/main/proof/OFL.txt). The repository does not state a separate code license. |

## Corpora and test sets

| Source | Use in Bêhele | License |
| --- | --- | --- |
| Wikimedia pages-articles dumps dated December 1, 2026 for [Sorani Wikipedia](https://dumps.wikimedia.org/ckbwiki/20261201/) and [Kurmanji Wikipedia](https://dumps.wikimedia.org/kuwiki/20261201/) | Saved as `data/ckb-wiki.xml.bz2` and `data/kmr-wiki.xml.bz2` for word and neighbor counts and held-out evaluation. Files named `latest` change as Wikimedia publishes new dumps. | [CC BY-SA 4.0 under Wikimedia's terms](https://foundation.wikimedia.org/wiki/Policy:Terms_of_Use). Some text is also available under GFDL. |
| [Hugging Face FineWeb-2 revision `af9c13333eb981300149d5ca60a8e9d659b276b9`](https://huggingface.co/datasets/HuggingFaceFW/fineweb-2/tree/af9c13333eb981300149d5ca60a8e9d659b276b9/data) | `train/000_00000.parquet` from `ckb_Arab` and `kmr_Latn`, saved as `data/ckb-web.parquet` and `data/kmr-web.parquet` for word, neighbor, and host counts and held-out evaluation. | [Open Data Commons Attribution License 1.0](https://opendatacommons.org/licenses/by/1-0/) for the database. The [dataset card](https://huggingface.co/datasets/HuggingFaceFW/fineweb-2#licensing-information) also refers to the Common Crawl terms. |
| [AsoSoft Central Kurdish spelling test sets](https://github.com/AsoSoft/Central-Kurdish-Spelling-dataset), Amani and NeteweNet | Measuring Sorani error detection and correction only. The CSVs are not included and the rule generators do not read them. | The upstream spelling dataset repository gives no explicit license for these CSVs. |

## Dictionaries and word lists

[rules/fetch.sh](rules/fetch.sh) records the download URLs and SHA-256 checksums for the corpora above and the lexical inputs below. It saves dictionaries and word lists to `data/inputs/`. The rule scripts use dictionary membership and annotations to check candidate words and protect valid forms, names, and words in other languages. The corpora, dictionaries, and word lists are not distributed.

| Source | Use in Bêhele | License |
| --- | --- | --- |
| [KurdishHunspell revision `88131d6878ef7fa3ee114aa554adc385ff85b44c`](https://github.com/sinaahmadi/KurdishHunspell/tree/88131d6878ef7fa3ee114aa554adc385ff85b44c) by Sina Ahmadi | `ckb-Arab.aff`, `ckb-Arab.dic`, `kmr-Latn.aff`, and `kmr-Latn.dic` supply Kurdish word, affix, and lexical tag checks. | [CC BY-SA 4.0](https://github.com/sinaahmadi/KurdishHunspell/blob/88131d6878ef7fa3ee114aa554adc385ff85b44c/LICENSE). |
| [Hazm](https://github.com/roshan-research/hazm), via [Ghalatyab revision `20f0d1b21e13550c4fcc50421e57e7f2d44af1f1`](https://github.com/mallahyari/ghalatyab/blob/20f0d1b21e13550c4fcc50421e57e7f2d44af1f1/sources/hazm-words.dat) | `hazm-words.dat` protects Persian words from Sorani marks. | [MIT](https://raw.githubusercontent.com/mallahyari/ghalatyab/20f0d1b21e13550c4fcc50421e57e7f2d44af1f1/licenses/hazm-MIT.txt). |
| [AyaSpell Arabic dictionary](https://github.com/LibreOffice/dictionaries/tree/951bb429a4d846699b02e7adb4fc6fca128c6bae/ar), `ar.dic` | Arabic word list used to avoid Sorani marks on Arabic words. | [GPL 2.0 or later, LGPL 2.1 or later, or MPL 1.1 or later](https://raw.githubusercontent.com/LibreOffice/dictionaries/951bb429a4d846699b02e7adb4fc6fca128c6bae/ar/COPYING.txt). |
| [FrequencyWords](https://github.com/hermitdave/FrequencyWords/tree/525f9b560de45753a5ea01069454e72e9aa541c6/content/2018) by Hermit Dave, OpenSubtitles 2018 lists | `en_50k.txt`, `tr_50k.txt`, `de_50k.txt`, `fr_50k.txt`, and `sv_50k.txt` screen Kurmanji candidates against common words in other languages. | CC BY-SA 4.0 for the lists. |
| [LibreOffice German Frami dictionary](https://github.com/LibreOffice/dictionaries/tree/31bc2a1104a1cd175f900902f994c76dea35c763/de), `de_DE_frami` | German word and inflection checks for Kurmanji candidates. | [GPL 2.0 or GPL 3.0](https://github.com/LibreOffice/dictionaries/blob/31bc2a1104a1cd175f900902f994c76dea35c763/de/README_de_DE_frami.txt). |
| [wooorm Turkish dictionary](https://github.com/wooorm/dictionaries/tree/0151f09eae7582117f64c4ccfd32d84d6387a3c0/dictionaries/tr), `tr_TR` | Turkish word and inflection checks for Kurmanji candidates. | [MIT](https://raw.githubusercontent.com/wooorm/dictionaries/0151f09eae7582117f64c4ccfd32d84d6387a3c0/dictionaries/tr/package.json). |
| [wooorm French dictionary](https://github.com/wooorm/dictionaries/tree/0151f09eae7582117f64c4ccfd32d84d6387a3c0/dictionaries/fr), `fr_FR` | French word and inflection checks for Kurmanji forms that could be missing diacritics. | [MPL 2.0](https://raw.githubusercontent.com/wooorm/dictionaries/0151f09eae7582117f64c4ccfd32d84d6387a3c0/dictionaries/fr/package.json). |
| SCOWL English dictionary from the [Spylls 0.1.7 wheel](https://pypi.org/project/spylls/0.1.7/#files) | `en_US.aff` and `en_US.dic` check English words and inflections for Kurmanji forms that could be missing diacritics. | The [dictionary notice](https://github.com/zverok/spylls/blob/master/spylls/hunspell/data/en/README_en_US.txt) gives SCOWL's permissive terms and the component notices, including BSD and Ispell. The affix file contains an LGPL 2.1 notice for part of its rules. |
| Swedish dictionary from the [Spylls 0.1.7 wheel](https://pypi.org/project/spylls/0.1.7/#files) | `sv_SE.aff` and `sv_SE.dic` check Swedish words and inflections for Kurmanji forms that could be missing diacritics. The word list matches the [LibreOffice copy](https://github.com/LibreOffice/dictionaries/tree/92e62f751b0eda0ba54bfa8c265ca40a077bc0ec/sv_SE). The affix file differs only in trailing spaces on comments. | [LGPL 3.0](https://github.com/LibreOffice/dictionaries/blob/92e62f751b0eda0ba54bfa8c265ca40a077bc0ec/sv_SE/LICENSE_en_US.txt). |

The Sorani generator also uses key positions from the [Microsoft Central Kurdish keyboard layout](https://kbdlayout.info/KBDKURD/) as a reference for adjacent-key typos. No Windows keyboard software is distributed.

## Build and evaluation tools

[Hunspell 1.7.2](https://github.com/hunspell/hunspell/tree/v1.7.2) was used to generate the supplied rules. The generators load Hunspell as a shared library under its GPL, LGPL, or MPL terms. The font build uses [FontTools](https://github.com/fonttools/fonttools/blob/main/LICENSE), MIT, and [Brotli](https://github.com/google/brotli/blob/master/LICENSE), MIT. Rule matching also uses [regex](https://github.com/mrabarnett/mrab-regex/blob/hg/LICENSE.txt), Apache 2.0 and CNRI Python terms. Shaping checks use [uharfbuzz](https://github.com/harfbuzz/uharfbuzz/blob/main/LICENSE), Apache 2.0. Corpus counting reads Parquet through [PyArrow](https://github.com/apache/arrow/blob/main/LICENSE.txt), Apache 2.0. These tools are installed separately.
