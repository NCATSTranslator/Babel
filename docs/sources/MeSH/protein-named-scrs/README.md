# MeSH SCRs named as proteins

An `SCR_Chemical` record has no tree number of its own, so Babel routes it by the descriptors it is
mapped to. Protein takes those mapped to one of its six D subtrees, and chemicals takes the rest
(`src/datahandlers/mesh/tree_numbers.py`). That sends some proteins to chemicals: MeSH files many
venom and antigen proteins only under D23 Biological Factors or D20.888 Venoms, for example
`MESH:C550926` "BmKITc protein, Mesobuthus martensii", mapped to D20.888.065.830 and
D23.946.833.065.830.

MeSH names a gene-product SCR "`<gene> protein, <organism>`". So protein's section sets
`named_protein_scrs=True`. Protein then also takes every `SCR_Chemical` whose name contains
"protein, " (`mesh.MESH_PROTEIN_SCR_NAME`), and chemicals leaves them out. Both are derived from the
same declaration, as the tree split is.

## How good a signal the name is

In MeSH 2026, 62,914 `SCR_Chemical` records are named that way. 62,490 of them, over 99%, were
already protein's by tree. The name rule moves the other 424 from chemicals to protein.
[`moved_scrs.tsv`](moved_scrs.tsv) lists them, with their mapped trees:

| Mapped to | Records |
| --- | ---: |
| D23 Biological Factors only | 171 |
| D20 Complex Mixtures (venoms) and D23 | 91 |
| D06 Hormones and D12 | 47 |
| D12 (mostly D12.644 Peptides) | 43 |
| D12, D20 and D23 | 18 |
| other combinations, or nothing | 54 |

In the 2026jul22 build, 399 of them were single-identifier `ChemicalEntity` cliques, 8 shared a
clique with a UMLS or CAS identifier, and 17 are new in MeSH 2026. 418 of the 424 have the UMLS
semantic type T116 "Amino Acid, Peptide, or Protein", and the other six are protein antigens and
hormones (T129, T123, T125). Rebuilding every `ids/MESH` from the 2026 download moves exactly these
424, and changes nothing else.

Samples:

| CURIE | Label | Mapped to |
| --- | --- | --- |
| `MESH:C000593329` | "SPAG7 protein, human" | D23 |
| `MESH:C550926` | "BmKITc protein, Mesobuthus martensii" | D20.888, D23.946 |
| `MESH:C575520` | "rhinocetin protein, Bitis gabonica rhinoceros" | D20.888, D23.946 |
| `MESH:C000730355` | "CD226 protein, human" | D23.050, D23.101 |
| `MESH:C470006` | "suprabasin protein, mouse" | D23.050, D23.101 |
| `MESH:C000731086` | "Dbi protein, mouse" | D12.644 Peptides |
| `MESH:C063676` | "BZLF1 protein, Herpesvirus 4, Human" | (already protein's by tree) |
| `MESH:C069492` | "2-CAP protein, synthetic" | D12.644 Peptides |
| `MESH:C568699` | "NY-ESO-1 protein, human (91-110)" | D12.644, D23.050 |

## What it doesn't catch, and open questions

- **Proteins not named that way stay in chemicals**, such as `MESH:C000592709` "Ts7 toxin, Tityus
  serrulatus", a scorpion peptide toxin mapped to D20/D23. UMLS's T116 would catch more, but it's
  too noisy to route on: "ovatoxin-h" (a polyketide) and "12-epi-lyngbyatoxin A" (an indole
  alkaloid) carry it too.
- **Synthetic peptides and fragments.** 15 of the 424 are designed peptides or peptide fragments
  ("2-CAP protein, synthetic", "NY-ESO-1 protein, human (91-110)"), and MeSH maps most of them to
  D12.644 Peptides. They aren't gene products, so an SME may prefer them in chemicals.
- **Their CUIs move too.** `rule umls_mesh_ownership` gives a CUI to the pipeline whose `ids/MESH`
  lists its MeSH record, so these SCRs' UMLS CUIs move from chemicals to protein with them.

## Regenerating

```bash
uv run python docs/sources/MeSH/protein-named-scrs/scripts/list_moved_scrs.py \
    babel_downloads/MESH/mesh.nt babel_downloads/MESH/registry.tsv babel_downloads/MESH/labels \
    docs/sources/MeSH/protein-named-scrs/moved_scrs.tsv
```
