# How a UMLS CUI gets its label

A CUI has many names, called atoms, one or more from each source vocabulary that covers it.
`umls.pull_umls()` labels the CUI with the atom NLM ranks highest, out of its English atoms that are
neither obsolete nor suppressed by an editor. NLM ranks atoms by source, term type and
suppressibility, and ships the ranking with every release as `MRRANK.RRF`. `rule download_umls`
copies it beside `MRCONSO.RRF`, and `umls.read_umls_priority()` reads it. Two atoms of equal rank
are settled alphabetically.

`pull_umls()` raises on an atom type `MRRANK.RRF` doesn't rank. UMLS 2026AA and 2026AB have none, so
one would mean that the two files are from different releases.

## Why the ranking comes from the release

A saved copy of NLM's ranking goes stale without anything failing. Babel used one from 2021 until
UMLS 2026AB. A pair it lacked was ranked last, equal with every other such pair, so a CUI with no
ranked atom was labelled with whichever of its strings sorted first, often a synonym.

`scripts/compare_precedence.py` compares the labels the two rankings choose. Its docstring says how
to run it.

| | [2026AA](2026AA.md) | [2026AB](2026AB.md) |
|---|---:|---:|
| `MRRANK.RRF` ranks the 2021 file lacks | 153 | 164 |
| CUIs whose every atom the 2021 file left unranked | 14,005 | 25,431 |
| ... whose label changes | 629 | 1,694 |
| CUIs whose label changes | 8,947 | 11,586 |
| ... out of all CUIs with a label | 3,341,337 | 3,354,834 |

2026AB adds Mondo, which is the only source of current names for 11,104 CUIs. With the 2021 file,
[`UMLS:C4274786`](https://uts.nlm.nih.gov/uts/umls/concept/C4274786) was "Heide syndrome", a Mondo
synonym. NLM's ranking gives Mondo's preferred term, "osteoporosis-macrocephaly-blindness-joint
hyperlaxity syndrome". Orphanet was unranked in the same way before 2026AB.

Most of the other changes are between two names from one source: LOINC's display name (`LPDN`)
replaces its `LPN` name for 4,335 CUIs in 2026AB, and RxNorm's `SBDFP`, `SCDGP` and `SCDFP` names
replace its tall-man-lettering synonyms (`TMSY`) for 2,968. Mondo's preferred term also replaces
NCIt's for 983 CUIs, because NLM ranks Mondo above NCIt.
