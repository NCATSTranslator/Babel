#!/usr/bin/env python
"""Measure what the HP_SNOMEDCT concord does to the disease cliques.

HP 2026-09-01 removed its SNOMED CT xrefs, and HP_SNOMEDCT puts them back from two pinned files
(diseasephenotype.build_hp_snomedct_concord(), #1203). This writes HP_SNOMEDCT into an assembled disease
intermediate directory, replays the production ``compute_cliques_for_impact_report()`` without it and with it, and
reports:

  1. the concord's rows, by source;
  2. what happens to each of its SNOMED CT codes: attached to its HP term's clique, already there through another
     concord, left in the clique another concord put it in, or dropped by HP's bad xrefs or overuse filter. A
     SNOMED code is in a disease clique only if a concord puts it there, since this pipeline has no SNOMED ids file;
  3. a check that no clique was joined to another or split, which attaching (diseasephenotype.attach_hp_snomedct())
     should guarantee;
  4. whether the issue's examples come back;
  5. a sample of the codes left in another concord's clique.

All of those codes are written to ``left_elsewhere.csv`` in ``--csv-dir``, with the labels of everything but the
SNOMED CT codes: whether Babel may publish SNOMED CT names is #1353's question, so this report doesn't. Each row
also says where its mappings are asserted: ``hp_sources`` gives, for each HP term, which pinned file maps it to the
code, and ``placed_by`` lists every row of another concord that names the code (concord_rows_naming()). With
``--compare-build``, an earlier build's ``duckdb/`` directory, each says whether that build had the code in its HP
term's clique: one made before HP 2026-09-01 had HP's xrefs, so those are the links attaching gives up.

``--glom`` instead gloms the concord as HP's own xrefs were glommed until HP 2026-09-01: right after concords/HP,
through HP's bad xrefs and overuse filter. Section 3 then counts the cliques it joins whole and those it splits
(glom() skips a row that would put two HP terms in one clique, so the code an early row gives one HP term can turn
away members a later concord would have given another), and with
``--compare-build`` how many of each the earlier build already had. That is the measurement behind attaching.

Usage: first assemble the inputs today's code would build from an earlier build's intermediate files (see the
README beside this script), then::

    uv run python docs/sources/HP/lost-xrefs/scripts/replay_hp_snomedct.py data/hp-snomedct/intermediate \\
        <babel_downloads> data/hp-snomedct --anatomy-concords <anatomy build>/intermediate/anatomy/concords \\
        --mrconso <babel_downloads>/UMLS/MRCONSO.RRF \\
        --compare-build <2026jul22>/duckdb --csv-dir docs/sources/HP/lost-xrefs \\
        > docs/sources/HP/lost-xrefs/replay_hp_snomedct.txt

``--mrconso`` rebuilds the UMLS concord with today's code first, since how UMLS links SNOMED CT codes to CUIs
changed in #1447; it only needs passing once per assembled directory. The pinned files are downloaded into the
third argument; ``<babel_downloads>`` is only read, for labels. ``--anatomy-concords`` is required because the rule
that builds HP_SNOMEDCT reads them too, so leaving them out would count codes that stay in anatomy.
"""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

import duckdb
import yaml

from src.babel_utils import read_badxrefs, remove_overused_xrefs
from src.createcompendia import diseasephenotype
from src.datahandlers import hp
from src.model.intermediates import read_concords
from src.prefixes import DOID, EFO, HP, MESH, MONDO, NCIT, ORPHANET, SNOMEDCT, UMLS
from src.util import get_config
from src.utils.http_download import download_pinned_url

CONCORD = diseasephenotype.HP_SNOMEDCT_BASENAME
# The name the concord is glommed under with --glom. It must not be HP_SNOMEDCT, which is attached by name, and its
# parts must include SNOMEDCT, so that the before-run, which excludes that source, leaves it out.
GLOMMED = "HP_SNOMEDCT_glommed"

# The member a clique is named by in this report, in order: the identifier a reader would recognise it by.
REPRESENTATIVE_PREFIXES = [MONDO, HP, DOID, ORPHANET, EFO, MESH, NCIT, UMLS, SNOMEDCT]

# The examples #1203 gives of links the next build would lose.
ISSUE_EXAMPLES = [("HP:0008780", "SNOMEDCT:10155006"), ("HP:0000016", "SNOMEDCT:267064002")]

SAMPLE = 10


def prefix(curie):
    return curie.partition(":")[0]


def representative(members):
    def key(curie):
        p = prefix(curie)
        rank = REPRESENTATIVE_PREFIXES.index(p) if p in REPRESENTATIVE_PREFIXES else len(REPRESENTATIVE_PREFIXES)
        return (rank, curie)

    return min(members, key=key)


def read_labels(downloads, curies):
    """Labels of the given CURIEs, from each prefix's babel_downloads labels file."""
    wanted = defaultdict(set)
    for curie in curies:
        wanted[prefix(curie)].add(curie)
    labels = {}
    for p, these in wanted.items():
        path = downloads / p / "labels"
        if not path.exists():
            continue
        with open(path) as inf:
            for line in inf:
                curie, _, label = line.rstrip("\n").partition("\t")
                if curie in these:
                    labels[curie] = label
    return labels


# What each HP_SNOMEDCT predicate says about where the mapping is asserted (build_hp_snomedct_concord()).
HP_SOURCE_OF_PREDICATE = {"skos:exactMatch": "curated exactMatch", "oboInOwl:hasDbXref": "HP 2026-06-23 xref"}


def concord_rows_naming(concords_dir, concord_names, codes):
    """Every row of the named concords that names one of ``codes``, in either column, as ``{code: ["<concord>:
    <other CURIE>", ...]}``.

    These are the rows as the concord files assert them, before bad xrefs, MeSH ownership and the overuse filter
    are applied, so they say which sources put a code near the clique it is in, not which row glom() used.
    """
    named = defaultdict(list)
    for name in concord_names:
        for subject, _predicate, obj in read_concords(str(concords_dir / name)):
            if obj in codes:
                named[obj].append(f"{name}: {subject}")
            if subject in codes:
                named[subject].append(f"{name}: {obj}")
    return named


def read_build_leaders(duckdb_dir, curies):
    """Each CURIE's clique leader in an earlier build's Disease and PhenotypicFeature compendia."""
    edges = [str(duckdb_dir / "parquet" / f"filename={n}" / "Edge.parquet") for n in ("Disease", "PhenotypicFeature")]
    db = duckdb.connect()
    db.execute("CREATE TABLE wanted (curie VARCHAR)")
    db.executemany("INSERT INTO wanted VALUES (?)", [(c,) for c in sorted(curies)])
    query = "SELECT e.curie, e.clique_leader FROM read_parquet(?) e JOIN wanted USING (curie)"
    return dict(db.execute(query, [edges]).fetchall())


def cliques(intermediate, concord_names, excluded=()):
    """Run the build's clique computation over the assembled files; return {CURIE: clique id}, {clique id: members}."""
    concords_dir = intermediate / "disease" / "concords"
    concords = [str(concords_dir / name) for name in [*concord_names, "MONDO_close"]]
    ids = [str(intermediate / "disease" / "ids" / name) for name in get_config()["disease_ids"]]
    ownership = intermediate / "umls" / "mesh_ownership.tsv"
    dicts, _types = diseasephenotype.compute_cliques_for_impact_report(
        concords,
        ids,
        excluded_sources=excluded,
        mesh_ownership=str(ownership) if ownership.exists() else None,
    )
    members = {id(m): frozenset(m) for m in dicts.values()}
    return {curie: id(m) for curie, m in dicts.items()}, members


def write_glommed_copy(concords_dir):
    """Write HP_SNOMEDCT as GLOMMED, through HP's bad xrefs and overuse filter, as concords/HP's rows are."""
    bad = read_badxrefs(diseasephenotype.DEFAULT_BAD_XREFS[HP])
    pairs = [(s, o) for s, _p, o in read_concords(str(concords_dir / CONCORD)) if (s, o) not in bad]
    with open(concords_dir / GLOMMED, "w") as outf:
        for s, o in remove_overused_xrefs(pairs):
            outf.write(f"{s}\txref\t{o}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="An assembled intermediate/; HP_SNOMEDCT is written into it.")
    parser.add_argument("downloads", type=Path, help="The babel_downloads/ directory, read for labels.")
    parser.add_argument("pinned", type=Path, help="Where to download the two pinned files (kept if already there).")
    parser.add_argument(
        "--anatomy-concords",
        type=Path,
        required=True,
        help="An anatomy build's intermediate/anatomy/concords/: HP_SNOMEDCT leaves out every SNOMED CT code they name.",
    )
    parser.add_argument("--mrconso", type=Path, help="Rebuild concords/UMLS from this MRCONSO.RRF first.")
    parser.add_argument("--compare-build", type=Path, help="An earlier build's duckdb/ directory to compare with.")
    parser.add_argument("--csv-dir", type=Path, help="Where to write left_elsewhere.csv (default: not written).")
    parser.add_argument("--glom", action="store_true", help="Glom the concord, as HP's xrefs were, and count changes.")
    args = parser.parse_args(argv)
    config = get_config()["disease_hp_snomedct"]
    concords_dir = args.intermediate / "disease" / "concords"
    ids_dir = args.intermediate / "disease" / "ids"

    curated, legacy = args.pinned / "hpo-snomed.sssom.tsv", args.pinned / "hp-legacy.obo"
    download_pinned_url(config["curated"]["url"], str(curated), config["curated"]["sha256"])
    download_pinned_url(config["legacy_hp"]["url"], str(legacy), config["legacy_hp"]["sha256"])
    diseasephenotype.build_hp_snomedct_concord(
        str(curated),
        str(legacy),
        str(ids_dir / HP),
        str(concords_dir / CONCORD),
        str(concords_dir / f"metadata-{CONCORD}.yaml"),
        anatomy_concords=[str(args.anatomy_concords / name) for name in get_config()["anatomy_concords"]],
        curated_url=config["curated"]["url"],
        legacy_url=config["legacy_hp"]["url"],
    )
    if args.mrconso:
        diseasephenotype.build_disease_umls_relationships(
            str(args.mrconso),
            str(ids_dir / UMLS),
            str(concords_dir / UMLS),
            str(ids_dir / "OMIM"),
            str(ids_dir / NCIT),
            str(concords_dir / f"metadata-{UMLS}.yaml"),
        )

    rows = list(read_concords(str(concords_dir / CONCORD)))
    predicate_of = {(term, code): predicate for term, predicate, code in rows}
    hp_terms_of = defaultdict(set)
    for term, _predicate, code in rows:
        hp_terms_of[code].add(term)
    print(f"# 1. {CONCORD} rows")
    print(f"rows\t{len(rows)}")
    for predicate, n in sorted(Counter(row[1] for row in rows).items()):
        print(f"  {predicate}\t{n}")
    print(f"HP terms\t{len({row[0] for row in rows})}")
    print(f"SNOMED CT codes\t{len(hp_terms_of)}")
    print(f"codes two or more HP terms are mapped to\t{sum(len(t) > 1 for t in hp_terms_of.values())}")
    counts = yaml.safe_load((concords_dir / f"metadata-{CONCORD}.yaml").read_text())["counts"]
    print(f"rows left out for naming a code an anatomy concord names\t{counts['rows_naming_an_anatomy_code']}")
    exact, covered = hp.read_curated_snomed(str(curated))
    legacy_on_covered = [
        (t, c) for t, codes in hp.read_legacy_snomed(str(legacy)).items() if t in covered for c in codes
    ]
    agreeing = sum(c in exact.get(t, ()) for t, c in legacy_on_covered)
    print(f"HP terms the curated set covers\t{len(covered)}, {len(exact)} of them with an exactMatch")
    print(
        f"HP 2026-06-23 xrefs on those terms\t{len(legacy_on_covered)}, of which an exactMatch agrees with {agreeing}"
    )

    concord_names = list(get_config()["disease_concords"])
    if args.glom:
        write_glommed_copy(concords_dir)
        concord_names.insert(concord_names.index(HP) + 1, GLOMMED)
    else:
        concord_names.append(CONCORD)
    # Every way the concord is passed in has SNOMEDCT among the `_`-separated parts of its name, and no other concord
    # or ids file does, so excluding that source leaves out exactly this concord.
    before_of, before = cliques(args.intermediate, concord_names, excluded={SNOMEDCT})
    after_of, after = cliques(args.intermediate, concord_names)

    print(f"\n# 2. What happens to {CONCORD}'s SNOMED CT codes{' (glommed)' if args.glom else ''}")
    outcomes = Counter()
    left_elsewhere = []
    for code, terms in sorted(hp_terms_of.items()):
        with_hp = code in after_of and any(after_of.get(term) == after_of[code] for term in terms)
        was_with_hp = code in before_of and any(before_of.get(term) == before_of[code] for term in terms)
        if with_hp and was_with_hp:
            outcomes["already in its HP term's clique through another concord"] += 1
        elif with_hp and code in before_of:
            outcomes["moved from another concord's clique to its HP term's"] += 1
        elif with_hp:
            outcomes["added to its HP term's clique, and in no clique without the concord"] += 1
        elif code in after_of:
            outcomes["left in the clique another concord put it in"] += 1
            left_elsewhere.append((code, sorted(terms)))
        else:
            outcomes["in no clique: dropped by HP's bad xrefs or overuse filter"] += 1
    for outcome, n in sorted(outcomes.items(), key=lambda item: -item[1]):
        print(f"{n}\t{outcome}")

    split, joined = [], []
    for members in before.values():
        if len({after_of[curie] for curie in members}) > 1:
            split.append(members)
    split_ids = {id(m) for m in split}
    for members in after.values():
        parts = {before_of[curie] for curie in members if curie in before_of}
        if len(parts) > 1 and not any(id(before[p]) in split_ids for p in parts):
            joined.append([before[p] for p in parts])

    # SNOMED CT codes are looked up in the earlier build, but never labelled (#1353); every other member is.
    involved = set(hp_terms_of) | {t for _c, ts in left_elsewhere for t in ts}
    involved |= {representative(after[after_of[code]]) for code, _ts in left_elsewhere}
    involved |= {c for merge in joined for m in merge for c in m} | {c for m in split for c in m}
    involved |= {c for m in split for a in {after_of[x] for x in m} for c in after[a] if prefix(c) == HP}
    earlier = read_build_leaders(args.compare_build, involved) if args.compare_build else None
    labels = read_labels(args.downloads, {c for c in involved if prefix(c) != SNOMEDCT})

    def together_earlier(groups):
        """Whether the earlier build had each group in one clique, apart from the other groups."""
        leaders = [{earlier.get(c) for c in group if c in earlier} for group in groups]
        return all(len(ls) == 1 for ls in leaders) and len(set().union(*leaders)) == len(groups)

    def joined_groups(merge):
        # The joined cliques' members other than SNOMED CT codes, which the earlier build may not have had at all.
        return [{c for m in merge for c in m if prefix(c) != SNOMEDCT}]

    def split_groups(members):
        # Each part of the split clique with the HP terms of the clique it went to, but not the SNOMED CT codes.
        return [
            {c for c in after[a] if prefix(c) == HP}
            | {c for c in members if after_of[c] == a and prefix(c) != SNOMEDCT}
            for a in {after_of[c] for c in members}
        ]

    print("\n# 3. Cliques joined whole to another, or split")
    print(f"cliques without the concord\t{len(before)}")
    print(f"cliques with it\t{len(after)}")
    for name, changes, groups_of in [("joined", joined, joined_groups), ("split", split, split_groups)]:
        print(f"{name}\t{len(changes)}")
        if earlier is not None and changes:
            print(f"  of which the earlier build had\t{sum(together_earlier(groups_of(c)) for c in changes)}")
    if not args.glom and (joined or split):
        raise SystemExit("Attaching HP_SNOMEDCT joined or split a clique, which attach_followers() should never do.")

    print("\n# 4. The issue's examples")
    for term, code in ISSUE_EXAMPLES:
        together = code in after_of and after_of.get(term) == after_of[code]
        print(f"{term} {code}\t{'same clique' if together else 'not in the same clique'}")

    if args.glom:
        return
    step = max(1, len(left_elsewhere) // SAMPLE)
    print(f"\n# 5. Codes left in another concord's clique: {len(left_elsewhere)}")
    if earlier is not None:
        had = [c for c, ts in left_elsewhere if c in earlier and any(earlier.get(t) == earlier[c] for t in ts)]
        print(f"of which the earlier build had in their HP term's clique\t{len(had)}")
    print(f"Every {step}th; left_elsewhere.csv has them all:")
    for code, terms in left_elsewhere[::step][:SAMPLE]:
        rep = representative(after[after_of[code]])
        hp_names = ", ".join(f'{t} "{labels.get(t, "")}"' for t in terms)
        print(f'{code}\tmapped to {hp_names}\tis with {rep} "{labels.get(rep, "")}"')
    if args.csv_dir:
        with open(args.csv_dir / "left_elsewhere.csv", "w", newline="") as outf:
            writer = csv.writer(outf, lineterminator="\n")
            columns = ["snomedct", "hp_terms", "hp_labels", "hp_sources"]
            columns += ["clique_representative", "clique_label", "placed_by"]
            # Every concord the replay reads, except this one.
            placing = [n for n in concord_names if n not in (CONCORD, GLOMMED)] + ["MONDO_close"]
            placed_by = concord_rows_naming(concords_dir, placing, {code for code, _ts in left_elsewhere})
            writer.writerow(columns + (["earlier_build_had_it_with_hp_term"] if earlier is not None else []))
            for code, terms in left_elsewhere:
                rep = representative(after[after_of[code]])
                row = [code, " ".join(terms), " | ".join(labels.get(t, "") for t in terms)]
                row.append(" | ".join(HP_SOURCE_OF_PREDICATE[predicate_of[(t, code)]] for t in terms))
                row += [rep, labels.get(rep, ""), " | ".join(placed_by[code])]
                if earlier is not None:
                    row.append(code in earlier and any(earlier.get(t) == earlier[code] for t in terms))
                writer.writerow(row)


if __name__ == "__main__":
    main()
