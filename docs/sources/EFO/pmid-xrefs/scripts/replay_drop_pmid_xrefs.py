#!/usr/bin/env python
"""Measure what dropping EFO's publication xrefs (PMID, PMC, PMCID, doi) does to the disease/phenotype cliques.

EFO cites the paper a term was curated from as a class-level ``oboInOwl:hasDbXref``, e.g. EFO 3.95.0
has ``EFO_0007836`` "coenzyme Q10 measurement" ``hasDbXref "PMID:27149984 "``. ``efo.make_concords()``
wrote every hasDbXref target into ``concords/EFO``, and every concord row is fed to ``glom()`` as an
equivalence, so each of those rows asserted that a disease or phenotype *is* a publication.

This replays the production ``compute_cliques_for_impact_report()`` over a completed build's disease
intermediate files twice -- once as built, once with the publication rows removed from
``concords/EFO``, as ``EFO_EXCLUDED_XREF_PREFIXES`` now does -- and reports:

  1. the EFO concord's xref targets by prefix (what else EFO writes that is not an equivalence): rows, distinct
     targets, targets only one row names (which the overuse filter keeps), and targets another concord names;
  2. how many publications one EFO row names, and how many 2+ rows name, which the unscoped
     ``OVERUSE_FILTERED_CONCORDS["EFO"]`` filter already drops; how the rows spread over publications, and each
     publication that ``HEAVILY_CITED`` or more rows name;
  3. how many cliques the publication rows changed, ignoring publication members themselves (which
     ``write_compendium()`` drops, since no disease or phenotype class registers the prefixes). It
     asserts this is zero for the build it was run on;
  4. which publications EFO cites that another disease concord also names -- the rows that *would* merge
     two otherwise-unrelated cliques. Zero when measured, which is why the defect was latent;
  5. the measurement classes that share a clique with a disease, once the publication rows are gone (#1200).

Concords and ids go to glom() in ``config.yaml``'s order, as in a build, since the order decides which merges win.

Usage, against a directory holding a build's ``disease/concords/`` and ``disease/ids/``, whose ``concords/EFO`` must
still have the publication rows (``assemble_current_inputs.py`` makes one for today's code)::

    uv run python docs/sources/EFO/pmid-xrefs/scripts/replay_drop_pmid_xrefs.py <intermediate>
"""

import argparse
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from src.categories import CLINICAL_FINDING, DISEASE
from src.createcompendia.diseasephenotype import (
    DEFAULT_BAD_XREFS,
    PUBLICATION_XREF_PREFIXES,
    compute_cliques_for_impact_report,
)
from src.util import Text, get_config


def read_rows(path):
    with open(path) as inf:
        return [line.rstrip("\r\n").split("\t") for line in inf if line.strip()]


# The production list, so what this script counts as a citation is exactly what the build drops.
PUBLICATION_PREFIXES = set(PUBLICATION_XREF_PREFIXES)

# Section 2 names each publication with at least this many rows. Nine have 100 or more in EFO 3.95.0, and they hold
# four-fifths of the rows; the next has 96, and then the counts fall away.
HEAVILY_CITED = 100


def is_publication(curie):
    return (Text.get_prefix_or_none(curie) or "") in PUBLICATION_PREFIXES


def cliques_without_publications(dicts):
    """Each distinct clique as a frozenset of its non-publication members; publication-only cliques vanish."""
    seen = {id(members): members for members in dicts.values()}
    return {
        frozenset(c for c in members if not is_publication(c))
        for members in seen.values()
        if any(not is_publication(c) for c in members)
    }


def replay(concords_dir, ids_dir, mesh_ownership):
    """The cliques and types the build would make of these files, read in config.yaml's order as the build reads them."""
    config = get_config()
    # MONDO_close is not in disease_concords: the build passes it to glom() separately, and it is found by name here.
    concords = [str(concords_dir / name) for name in [*config["disease_concords"], "MONDO_close"]]
    ids = [str(ids_dir / name) for name in config["disease_ids"]]
    return compute_cliques_for_impact_report(concords, ids, badxrefs=DEFAULT_BAD_XREFS, mesh_ownership=mesh_ownership)


def publication_members(dicts):
    return sum(1 for curie in dicts if is_publication(curie))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="A build's intermediate/ directory (needs disease/).")
    args = parser.parse_args(argv)
    concords_dir = args.intermediate / "disease" / "concords"
    ids_dir = args.intermediate / "disease" / "ids"
    # The build skips concord pairs naming a CUI another pipeline owns; older builds have no ownership file.
    ownership_file = args.intermediate / "umls" / "mesh_ownership.tsv"
    mesh_ownership = str(ownership_file) if ownership_file.exists() else None

    efo_rows = read_rows(concords_dir / "EFO")
    other_concords = [
        p for p in concords_dir.iterdir() if p.is_file() and p.name != "EFO" and not p.name.startswith("metadata")
    ]
    named_elsewhere = {curie for p in other_concords for row in read_rows(p) for curie in (row[0], row[-1])}
    print("# 1. EFO concord targets by prefix")
    print("predicate\tprefix\trows\ttargets\tnamed by one row\tnamed by another concord")
    by_prefix = defaultdict(Counter)
    for _subj, pred, obj in efo_rows:
        by_prefix[pred, obj.split(":", 1)[0]][obj] += 1
    for (pred, prefix), targets in sorted(by_prefix.items(), key=lambda kv: (-kv[1].total(), kv[0])):
        single = sum(1 for n in targets.values() if n == 1)
        shared = len(targets.keys() & named_elsewhere)
        print(f"{pred}\t{prefix}\t{targets.total()}\t{len(targets)}\t{single}\t{shared}")

    cites = Counter(obj for _subj, _pred, obj in efo_rows if is_publication(obj))
    print("\n# 2. EFO publication xrefs (PMID, PMC, PMCID, doi)")
    print(f"rows\t{sum(cites.values())}")
    print(f"distinct publications\t{len(cites)}")
    single = sum(1 for n in cites.values() if n == 1)
    print(f"publications named by one EFO row (survive the overuse filter)\t{single}")
    print(
        f"publications named by 2+ EFO rows (dropped by the overuse filter, which counts rows)\t{len(cites) - single}"
    )
    print("\nrows naming it\tpublications\trows")
    for low, high in ((1, 1), (2, 9), (10, HEAVILY_CITED - 1), (HEAVILY_CITED, None)):
        counts = [n for n in cites.values() if n >= low and (high is None or n <= high)]
        print(f"{low}{'+' if high is None else '' if low == high else f'-{high}'}\t{len(counts)}\t{sum(counts)}")
    print("\npublication\trows\tfirst EFO class")
    for publication, n in sorted(cites.items(), key=lambda kv: (-kv[1], kv[0])):
        if n >= HEAVILY_CITED:
            print(f"{publication}\t{n}\t{min(subj for subj, _pred, obj in efo_rows if obj == publication)}")

    print("\n# 4. EFO publications that another disease concord also names")
    shared = Counter()
    for other in sorted(other_concords):
        for row in read_rows(other):
            for curie in (row[0], row[-1]):
                if is_publication(curie) and curie in cites:
                    shared[(other.name, curie)] += 1
    print(f"shared\t{len(shared)}")
    for (name, curie), n in sorted(shared.items()):
        print(f"{name}\t{curie}\t{n}")

    print("\n# 3. Cliques changed by dropping EFO's publication rows (publication members ignored)")
    dicts, _types = replay(concords_dir, ids_dir, mesh_ownership)
    before, publications_before = cliques_without_publications(dicts), publication_members(dicts)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_concords = Path(tmp) / "concords"
        shutil.copytree(concords_dir, tmp_concords)
        with open(tmp_concords / "EFO", "w") as outf:
            for row in efo_rows:
                if not is_publication(row[-1]):
                    outf.write("\t".join(row) + "\n")
        dicts, types = replay(tmp_concords, ids_dir, mesh_ownership)
    after, publications_after = cliques_without_publications(dicts), publication_members(dicts)
    only_before, only_after = before - after, after - before
    # Shows the replay is sensitive: the publications really did reach glom() as clique members.
    print(f"publication members of cliques before\t{publications_before}")
    print(f"publication members of cliques after\t{publications_after}")
    print(f"cliques before\t{len(before)}")
    print(f"cliques after\t{len(after)}")
    print(f"only before\t{len(only_before)}")
    print(f"only after\t{len(only_after)}")
    for members in sorted(sorted(c) for c in only_before)[:20]:
        print("before:\t" + " ".join(members))
    for members in sorted(sorted(c) for c in only_after)[:20]:
        print("after:\t" + " ".join(members))

    print("\n# 5. Measurement classes in a clique with a disease identifier")
    for curie in sorted(c for c, biolink_type in types.items() if biolink_type == CLINICAL_FINDING):
        diseases = sorted(c for c in dicts.get(curie, ()) if types.get(c) == DISEASE)
        if diseases:
            print("\t".join([curie, *diseases]))
    if only_before or only_after:
        raise SystemExit("Dropping EFO's publication xrefs changed cliques; see the rows above.")


if __name__ == "__main__":
    main()
