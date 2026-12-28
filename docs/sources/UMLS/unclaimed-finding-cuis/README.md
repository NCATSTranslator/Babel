# Unclaimed Finding CUIs and their HP terms

Since [#818](https://github.com/NCATSTranslator/Babel/pull/818), the disease pipeline doesn't claim
UMLS CUIs whose semantic type is `T033` "Finding" or `T034` "Laboratory or Test Result", so the
UMLS concord (`umls.build_sets()`) writes none of their MRCONSO pairs. Until HP's 2026-09-01
release, HP's own `UMLS:` xrefs still put many of those CUIs in their HP term's clique. That release
dropped them ([#1203](https://github.com/NCATSTranslator/Babel/issues/1203)), so nothing in the
UMLS or HP concords joins such a CUI to its HP term any more: `UMLS:C0085639` "Falls", for example,
holds `HP:0002527` "Falls"'s preferred-term atom. The disease pipeline's `UMLS_followers` concord
now puts each such CUI in its HP term's clique instead
([#1493](https://github.com/NCATSTranslator/Babel/issues/1493)); without it, the CUI would go to
leftover UMLS, with any MedDRA code on it.

`scripts/count_hp_atoms.py` counts these CUIs. It reports the ones holding an HP term's preferred
term (`PT`) atom separately, because those are the links the UMLS concord would make once
[#1446](https://github.com/NCATSTranslator/Babel/pull/1446) restricts HPO atoms to `PT`. Run it
with the disease pipeline's ids files from the build being asked about:

```bash
mkdir -p data/unclaimed-finding-cuis
for c in HP UMLS; do
  curl -o "data/unclaimed-finding-cuis/$c-2025dec11" \
    "https://stars.renci.org/var/babel/2025dec11/intermediate/disease/concords/$c"
done
uv run python docs/sources/UMLS/unclaimed-finding-cuis/scripts/count_hp_atoms.py \
    babel_downloads/UMLS/MRCONSO.RRF babel_downloads/UMLS/MRSTY.RRF \
    babel_outputs/intermediate/disease/ids/UMLS babel_outputs/intermediate/disease/ids/HP \
    --hp-concord data/unclaimed-finding-cuis/HP-2025dec11 \
    --umls-concord data/unclaimed-finding-cuis/UMLS-2025dec11
```

`--hp-concord` and `--umls-concord` take an earlier build's `intermediate/disease/concords/HP` and
`UMLS`, and count how many of these links each had. 2025dec11 is the newest published build, and
predates both [#818] and HP's change. [#1609](https://github.com/NCATSTranslator/Babel/issues/1609)
tracks updating this once a newer one is published.

## Results

With UMLS 2026AA, disease ids files built from `main` on 2026-12-02, and 2025dec11's concords:

| | count |
|---|---|
| `T033`/`T034` CUIs the disease pipeline doesn't claim | 350,568 |
| ...holding an HPO atom | 9,654 (1,644 MedDRA codes) |
| ...holding an HP term's `PT` atom | 8,658 (1,445 MedDRA codes) |
| HP terms whose `PT` atom is on one of those CUIs | 8,660 (8,219 in the disease pipeline's `ids/HP`) |
| ...of those HP term → CUI links, ones 2025dec11's UMLS concord had | 8,521 |
| ...ones 2025dec11's HP concord had | 4,060 (all also in its UMLS concord) |

So until [#818], the UMLS concord linked almost every one of these HP terms to the CUI that stands
for it. 2026jul22, the first build after [#818], kept 4,056 of the links through HP's own xrefs
(read from that build's concords, which aren't published). HP's 2026-09-01 release removed those
xrefs, so these links now come from the disease pipeline's `UMLS_followers` concord instead, which
puts each such CUI in its HP term's clique
([#1493](https://github.com/NCATSTranslator/Babel/issues/1493);
[`meddra-follows-cui/`](../meddra-follows-cui/README.md#replaying-the-disease-cliques) replays it).

[#818]: https://github.com/NCATSTranslator/Babel/pull/818
