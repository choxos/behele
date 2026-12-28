# How Bêhele was tested

## Corpus and holdout

The corpus scripts counted words, adjacent word pairs, and distinct web hosts in Sorani and Kurmanji Wikipedia and FineWeb-2. They stripped wiki markup, filtered web pages by script and language clues, and removed repeated short web lines. A hash of the document ID assigned documents to training or holdout before counting. The holdout samples contain up to 20,000 spans per language and source, drawn from sentences, headlines, and other fragments. Duplicate material can cross the split under different document IDs. Pages in other languages can pass the filters.

The training counts in the [README](README.md#numbers) come from the corpus count totals. The spelling evaluations used candidate slip occurrences and samples of marks in held-out text. A language model made the judgments about whether sampled marks were right, false, or unclear. Native speakers did not make those judgments. The table gives estimates from sampled marks. The target was at most one false mark per 1,000 words.

| Rules evaluated | Wikipedia false marks per 1,000 words | FineWeb-2 false marks per 1,000 words |
| --- | ---: | ---: |
| Sorani, after the middle-`ه` work | 0.35 | 1.15 |
| Kurmanji, after the spacing and first neighbor changes | 0.280 | 0.157 |
| Kurmanji, after adding more whole-word rules | 0.258 | 0.071 |

Counting every unclear judgment as false brings the Wikipedia estimates to 0.61 for Sorani and 0.924 for the later Kurmanji whole-word evaluation. Sorani missed the target on FineWeb-2 even before counting unclear marks as false. The subsequent Kurmanji neighbor update produced 29 new marks in the held-out samples. The judgments were 28 right, one unclear, and none clearly false.

## How many errors were found

| Held-out benchmark | Earlier rules | Revised rules |
| --- | ---: | ---: |
| Sorani eligible slips in web text | 14.4% (258/1,788) | 87.4% (1,563/1,788) |
| Kurmanji regular slip candidates in web text | 71.1% (330/464) | 72.8% (338/464) |
| Kurmanji regular slip candidates in Wikipedia | 67.1% (288/429) | 72.0% (309/429) |

The Sorani benchmark uses slips eligible under the training counts and dictionary checks. The Kurmanji benchmark uses regular slip candidates generated from training vocabulary. Both measure coverage of those candidate groups. They do not estimate recall on arbitrary spelling mistakes.

The [AsoSoft Amani and NeteweNet sets](https://github.com/AsoSoft/Central-Kurdish-Spelling-dataset) were measured after the Sorani rules were frozen. Amani was partly inspected during development and is not a blind test. NeteweNet stayed unseen during rule development. An exact fix matches the dataset's supplied correction.

| AsoSoft set | Errors marked | Exact fixes among errors | Correct words marked |
| --- | ---: | ---: | ---: |
| Amani | 99/360 (27.5%) | 86/360 | 0/1 |
| NeteweNet | 33/546 (6.0%) | 25/546 | 5/848 |

Both sets show low recall, especially NeteweNet. The single correct Amani item gives little evidence about false marks. NeteweNet includes many words typed together, which the rules often miss.

## Font, fixer, and web checks

| Check | Result |
| --- | --- |
| Shared spelling fixtures against Regular TTF in HarfBuzz | Sorani 202/202, Kurmanji 180/180 |
| Same fixtures in the JavaScript fixer | Sorani 202/202, Kurmanji 180/180 |
| HarfBuzz comparison of Regular and Notes against Vazirmatn | Exact shaping after removing proofing glyphs on 51,041 Sorani and 133,558 Kurmanji rule texts |
| Fresh font and demo build | All eight font files, the demo font copies, and the generated rule bundles matched the checkout byte for byte |
| OpenType Sanitizer on an earlier build | All eight font files passed |
| HarfBuzz and CoreText on frozen rule and fixture snapshots | Agreed on 480 production layouts and 214 focused layouts |
| HarfBuzz and browser fixer on the web comparison snapshot | Agreed on all 184,839 rule probes |
| Held-out spans on that web comparison snapshot | Agreed on 3,997/4,000 Sorani and 4,000/4,000 Kurmanji spans. All three Sorani disagreements involved legacy Arabic Presentation Forms. |
| Current font and fixer using the sample drawn by `test/agree.py` | No disagreements on 51,050 Sorani and 133,558 Kurmanji rule probes, or on 4,000 held-out spans per language. |

The shaping tests check mark color and compare glyphs, positions, and advances with Vazirmatn. The Notes tests also check green letters and bows on targeted examples. Font and fixer agreement measures whether both respond to the same text. It does not judge the spelling.

The web review used Chromium screenshots at 360 and 1,440 pixels in light and dark themes. The reviewed HTML and fixer JavaScript were 44,495 bytes combined. A later local measurement of [docs/index.html](docs/index.html) and [docs/fix.js](docs/fix.js) totaled 46,997 bytes before compression, with fonts and rules downloaded separately. The local demo loaded its fonts, fixed text, and undid the fix in both languages at both widths in light and dark themes. The README's stylesheet and redraw handler were also checked locally in Chromium by editing marked `کهس` to `کەس` and back. The red line disappeared and returned.

## Known limits

- A mark is lost where a line break separates a word from the neighbor that decides the rule. In Chromium plain text, `te` was underlined beside `bikaranîn` on a single line and lost its underline when the words wrapped at a width of 110 pixels.
- HarfBuzz and CoreText differed on the doubled diacritic in `ş̦`. Notes hints can crowd the next line when line spacing is tight.
- DirectWrite, Microsoft Word, and Windows were not tested.
- Badini in Arabic script is outside the coverage. Names, foreign words, and text mixing languages can still be marked incorrectly.
