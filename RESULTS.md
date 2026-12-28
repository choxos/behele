# How Bêhele was tested

## Corpus and holdout

Training counts came from Sorani and Kurmanji Wikipedia and FineWeb-2. The counter stripped wiki markup, filtered web pages by script and language clues, and removed repeated short web lines. A hash of the document ID assigned documents to training or holdout. Some duplicate text can cross that split under different IDs. Foreign text can pass the filters. The corpus totals in the [README](README.md#numbers) count training words by language and source.

A language model judged the spelling samples. Native speakers did not validate those judgments. The rounds used different samples, rule snapshots, and measures. Do not compare or add results across rounds. Comparisons within a round used the same sample.

## Kurmanji

### Rules with ambiguous readings removed

The held out test used training derived slip candidates. Some candidates had more than one valid reading. The model judged 200 marks per source in context.

| Source | Held out words | Candidates marked | Right / false / unclear in the sample | Estimated false marks per 1,000 words |
| --- | ---: | ---: | ---: | ---: |
| Wikipedia | 293,901 | 287/427 | 154 / 17 / 29 | 0.176 |
| FineWeb-2 | 336,782 | 324/458 | 165 / 12 / 23 | 0.135 |

### Restored rules and lowercase contexts

On a separate held out sample, the model judged every newly added mark. The slip denominators again came from training derived candidates.

| Source | Held out words | Candidates marked | Right / false / unclear new marks |
| --- | ---: | ---: | ---: |
| Wikipedia | 290,224 | 170/296 | 9 / 0 / 0 |
| FineWeb-2 | 332,982 | 219/342 | 6 / 0 / 1 |

Counting the unclear web mark as false gives 0.003 **new** false marks per 1,000 web words in this round. The sample had few opportunities to exercise the added contexts.

## Sorani

### Initial reh and zero-width non-joiners

This round measured new fixer mark positions against the preceding rule snapshot. The model judged 100 sampled marks per source. Initial reh in Sorani counted as a valid mark under the spelling policy, including in names and loans.

| Source | Held out rows | Words | New mark positions | New marks per 1,000 words | Estimated new false marks per 1,000 words |
| --- | ---: | ---: | ---: | ---: | ---: |
| Wikipedia | 20,900 | 331,692 | 815 | 2.46 | 0 observed in the sample |
| FineWeb-2 | 19,100 | 335,634 | 4,525 | 13.48 | 0.68 |

After tightening the language guard, five sampled false marks remained, all in Badini. A separate check of nine clear Arabic or Persian excerpts found one remaining new mark in a Persian passage.

### Everyday words with missing letter marks

A fresh held out sample contained 200 likely slips and 100 controls. The model judged 145 clear slips, 137 valid readings, and 18 unclear cases. The fixer detected and exactly corrected 87 of the 145 clear slips. This is recall in the selected sample.

A separate check judged 300 of the newly added marks. There were 296 right, three false, and one unclear. Wikipedia contributed 84 sampled marks out of 324 new marks in 300,346 words. None of those 84 were clearly false. FineWeb-2 contributed 216 sampled marks out of 742 new marks in 224,892 words. Three were false, for an estimated 0.046 new false marks per 1,000 web words. All three definite false marks were in Badini.

### Regional spellings and detached syllables

This round used public comments, kept local. The held out set had 3,640 rows and 57,055 word tokens. The model judged 664 contextual candidates and identified 403 clear slips. The fixer corrected 289 of them. A mark elsewhere in the sentence did not count as a correction.

| Class | Clear slips | Exact corrections |
| --- | ---: | ---: |
| Syllable spaces | 56 | 22 |
| Missing letter marks and doubled waw | 104 | 92 |
| Missing ە | 71 | 59 |
| ة | 48 | 12 |
| ؤ, ئ, and Arabic letter codes | 78 | 68 |
| Initial alef | 13 | 5 |
| Words typed together | 33 | 31 |
| Total | 403 | 289 |

Initial alef remains weak at **5 of 13** exact corrections. Five additional initial alef slips received underlines without automatic fixes.

Mixed language text also remains weak. This round estimated **4.85 false marks per 1,000 words** in public comments, kept local. The final fixer emitted 6,808 mark events across the 57,055 word tokens. Of the 200 sampled events, 197 remained under the final rules. The model judged eight of those 197 clearly false.

### Context and remaining gaps

The next round drew 150 candidates from held out FineWeb-2 and 150 from public comments, kept local. The model judged 176 clear slips and the fixer exactly corrected 127. The comparison treated Arabic and Kurdish character code equivalents alike.

| Source and feature | Clear slips | Exact corrections |
| --- | ---: | ---: |
| FineWeb-2, missing letter marks | 47 | 39 |
| Public comments, kept local, missing letter marks | 46 | 36 |
| FineWeb-2, contextual بو | 27 | 14 |
| Public comments, kept local, contextual بو | 24 | 6 |
| FineWeb-2, بون family | 15 | 15 |
| Public comments, kept local, بون family | 15 | 15 |
| Both sources, regional verbs | 2 | 2 |
| Total | 176 | 127 |

Contextual بو remains a gap at **20 of 51** exact corrections in this sample. A separate check of 48 previously judged clear ة slips yielded 34 complete corrections.

The model judged new marks separately. Of 167 sampled FineWeb-2 marks, six were false and five unclear. On 331,119 held out web words this gave an estimated 0.019 new false marks per 1,000 words, or 0.034 counting unclear marks as false. Of 133 sampled marks from public comments, kept local, four were false and three unclear.

The small foreign language panel used public comments, kept local. In 123 Persian words, both engines marked two. In 859 Arabic words, the fixer marked 18 and the font 19. These are counted marks on the panel, with contextual language judgments from the same evaluation. Longer untagged passages and mixed writing still produce errors. Badini in Arabic script is outside coverage. Hewrami has no separate corpus estimate.

## Frozen font and fixer checks

These checks were automated. They measure rendering, matching, or application behavior. They do not establish that a suggested spelling is right.

| Check | Frozen build result |
| --- | --- |
| Regular HarfBuzz shaping on shared fixtures | Sorani 456/456. Kurmanji 311/311. |
| Font and fixer agreement on rule text outside protected spans | Sorani 53,063/53,063. Kurmanji 130,775/130,775. |
| Font and fixer agreement on held out text outside protected spans | Five disagreements in 39,778 Sorani rows. Zero in 39,791 Kurmanji rows. |
| Sorani Regular and Notes shaping parity | 53,045 rule texts matched after proofing glyphs were removed. |
| HarfBuzz and CoreText | Agreed on 480 sampled layout checks. |
| OpenType Sanitizer | All eight TTF and WOFF2 files passed. |

All five Sorani disagreements were font marks without matching fixer marks. Most involved Arabic passages. One involved mixed ta marbuta and Arabic character codes. The same held out sample also contained font marks inside fixer-protected spans in 147 Sorani rows and two Kurmanji rows. A second fixer application changed no text in the agreement check. The chain scan found one inherited inactive rule whose stored correction would need another edit if applied.

A line break can hide a mark that depends on a neighboring word. On Apple systems, the fixer can correct dates such as سالی ٢٠٢٤ even when the font leaves the word unmarked. Notes can crowd the next line when line spacing is tight. Windows, DirectWrite, and Microsoft Word are untested.

## Version 1.100 checks

These automated checks used the integrated generators, fixer, and font binaries. Both generators reproduced the rule files byte for byte.

| Measure | Sorani | Kurmanji |
| --- | ---: | ---: |
| Whole word rules | 49,813 | 43,502 |
| Neighbor rules | 2,406 | 96 |
| Regular WOFF2 bytes | 654,516 | 347,244 |
| Notes WOFF2 bytes | 790,664 | 440,072 |
| Shared fixer cases passed | 520/520 | 326/326 |
| Regular shaping checks passed | 619/619 | 326/326 |

The Sorani whole word comparison counted 28,309 Wikipedia training uses and 1,501,574 web training uses. A separate Wikipedia training scan counted 539 additional occurrences of سالی followed by a number, including parenthesized numbers. The resulting Wikipedia count was 28,848, down 0.38 percent from 28,959. Web whole word coverage alone was down 0.59 percent from 1,510,424.

The fixer passed all 34 second review probes and left every must-stay probe unchanged. After کێ, چی, کوێ, and ئەوە, listed pronouns select بۆ, and punctuation, text ends, and listed clause cues select بوو. With other followers, کێ selects بوو, while چی, کوێ, and ئەوە get an underline without a suggestion. The Sorani fonts and fixer passed all 96 focused checks for these contexts.

Before the latest بو revision, HarfBuzz and the fixer agreed on all 54,408 Sorani and 130,796 Kurmanji rule texts. After excluding reviewed rows, that pass recorded 27 disagreements in 39,569 Sorani rows and zero in 39,586 Kurmanji rows outside protected spans. Separately, 147 Sorani rows and two Kurmanji rows contained font marks inside protected spans. A second fixer application left every result unchanged in that pass.

All four rebuilt Sorani files passed OpenType Sanitizer, and Notes shaping and hint spacing passed on 55,315 Sorani rule texts. The unchanged Kurmanji fonts passed sanitization and 130,796 Notes checks in the preceding pass. HarfBuzz and CoreText agreed on 474 of 480 sampled layouts in that pass. The disagreements involved a mixed emoji and join control fixture and a date with parenthesized digits.
