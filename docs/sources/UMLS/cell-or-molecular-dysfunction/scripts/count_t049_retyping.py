"""Count what typing UMLS "Cell or Molecular Dysfunction" (T049) as PhenotypicFeature changes (#1328).

Two measurements, neither of which needs a rebuild:

1. **CUIs.** Runs the disease/phenotype pipeline's UMLS map through ``umls.write_umls_ids()`` twice
   over one ``MRSTY.RRF``: once as it is now (T049 -> PhenotypicFeature) and once with T049 put back
   to Disease. A CUI takes the type of the *first* mapped semantic type in MRSTY, so only CUIs whose
   first mapped type is T049 change.
2. **Cliques.** Replays ``classify_disease_clique()`` over a finished build's Disease and
   PhenotypicFeature compendia, typing each member from that build's disease ``ids/`` files, with the
   UMLS types swapped for each of the two maps. A clique holding a MONDO or HP term keeps that term's
   type, so only cliques without one can change.
3. **Preferred identifiers.** Rebuilds each retyped clique's node with ``NodeFactory.create_node()``
   under its old and its new type, with the extra prefixes ``write_compendium()`` passes for each.
   The leader is the first member in the type's Biolink ``id_prefixes`` order, and Disease ranks
   UMLS above NCIT where PhenotypicFeature ranks NCIT above UMLS, so a retyped clique holding an
   NCIt term changes leader. The old-type rebuild is checked against the build's own leader, and any
   member the new type's prefixes would drop is counted.

Both maps' CUIs are filtered by ``--umls-labels``, as the pipeline's are: a CUI with no usable English
atom gets no row in ids/UMLS (umls.drop_cuis_without_label()). A build from before that filter has such
CUIs as unnamed cliques of their own, which the replay can give no type; ``summary.json`` counts them
as ``cliques_with_no_typed_member``, so they are not mistaken for disagreements with the build.

Not modelled: ``umls_mesh_ownership`` (it moves a few CUIs between pipelines; see
docs/sources/UMLS/CuiFollowsMesh.md), and CUIs new in this MRSTY that the build never saw, which are
counted but not placed in a clique.

The retyped cliques number in the thousands, so ``--out`` gets a summary rather than one row for
each (docs/sources/AGENTS.md, "Commit a ranked sample, not a huge derived table"):
``summary.json`` counts them by kind, and ``retyped_cliques_sample.tsv`` lists every clique whose
preferred identifier changes plus up to ``EXAMPLES_PER_KIND`` examples of each kind. A kind is a
combination of whether the name looks like a variant, the clique's size (1, 2 or 3+) and the prefix
of its new leader. ``--full-tsv`` writes every retyped clique, in the same columns, to a path of your
choosing; keep it out of ``docs/``.

    uv run python docs/sources/UMLS/cell-or-molecular-dysfunction/scripts/count_t049_retyping.py \\
        --mrsty babel_downloads/UMLS/MRSTY.RRF --badumls input_data/badumls \\
        --umls-labels babel_downloads/UMLS/labels \\
        --ids-dir <build>/intermediate/disease/ids \\
        --compendium <build>/compendia/Disease.txt --compendium <build>/compendia/PhenotypicFeature.txt \\
        --out docs/sources/UMLS/cell-or-molecular-dysfunction/output \\
        [--full-tsv data/t049/retyped_cliques.tsv]
"""

import argparse
import json
import os
import re
import tempfile
from collections import Counter
from unittest import mock

from src.categories import DISEASE
from src.createcompendia import diseasephenotype
from src.datahandlers import umls
from src.node import NodeFactory
from src.util import Text, ensure_parent_dir, get_config

T049_TREE = "B2.2.1.2.2"

# How many cliques of each kind retyped_cliques_sample.tsv lists. Five shows a kind's shape; the
# largest kind holds about 3,800 cliques that differ only in their variant names.
EXAMPLES_PER_KIND = 5

TSV_COLUMNS = [
    "clique_leader",
    "preferred_name",
    "old_type",
    "new_type",
    "size",
    "variant_like_name",
    "new_clique_leader",
    "members_dropped",
]

# A rough test of whether a preferred name describes a sequence variant or genetic alteration
# (HGVS notation, karyotype notation, or words such as "mutation" or "fusion"), to size how much of
# T049 is that kind of concept rather than a cellular phenotype. A heuristic, not a classification:
# it reads names only.
VARIANT_LIKE = re.compile(
    r"N[MPCG]_[0-9]|:c\.|:p\.|\bt\([0-9xy]+;|\binv\(|\bdel\(|trisomy|monosomy"
    r"|(?<![a-z])(mutation|variant|rearrangement|fusion|amplification|deletion|duplication|translocation"
    r"|insertion|methylation|loss of heterozygosity|overexpression|positive|negative)(?![a-z])",
    re.IGNORECASE,
)


def capture_disease_umlsmap(mrsty, badumls, umls_labels):
    """The category map diseasephenotype.write_umls_ids() passes to umls.write_umls_ids()."""
    captured = {}

    def capture(_mrsty, umlsmap, _outfile, **_kwargs):
        captured.update(umlsmap)

    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(umls, "write_umls_ids", side_effect=capture):
        diseasephenotype.write_umls_ids(mrsty, os.path.join(tmp, "UMLS"), badumls, umls_labels=umls_labels)
    return captured


def umls_types(mrsty, umlsmap, badumls, umls_labels):
    """{CURIE: Biolink type} as umls.write_umls_ids() would write them with this map."""
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "UMLS")
        umls.write_umls_ids(
            mrsty, umlsmap, out, blocklist_umls_ids=umls.read_cui_blocklist(badumls), umls_labels=umls_labels
        )
        with open(out) as f:
            return dict(line.rstrip("\n").split("\t") for line in f)


def read_ids_types(ids_dir):
    """{CURIE: Biolink type} from every ids file except UMLS's, which the two maps supply."""
    types = {}
    for name in sorted(os.listdir(ids_dir)):
        if name == "UMLS":
            continue
        with open(os.path.join(ids_dir, name)) as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) >= 2:
                    types[parts[0]] = parts[1]
    return types


class NodeRebuilder:
    """Orders a clique's members as write_compendium() would for a given Biolink type.

    Calls the production ``NodeFactory.create_node()`` with labels switched off, since labels decide
    nothing about order and loading them needs every label file of a build.
    """

    def __init__(self):
        config = get_config()
        self.factory = NodeFactory(None, config["biolink_version"])
        self.extra_prefixes = config["disease_extra_prefixes_by_biolink_class"]

    def members(self, ids, biolink_type):
        """The CURIEs create_node() keeps for this type, preferred identifier first."""
        with mock.patch.object(self.factory, "apply_labels", lambda identifiers, labels, node_types=None: identifiers):
            node = self.factory.create_node(ids, biolink_type, extra_prefixes=self.extra_prefixes.get(biolink_type, []))
        return [m["identifier"] for m in node["identifiers"]] if node else []


def size_bucket(size):
    """The clique-size part of a kind: 1, 2 or 3+."""
    return str(size) if size < 3 else "3+"


def kind_of(row):
    """(variant_like_name, size bucket, new leader's prefix) for a row of changed_rows."""
    return (row[5], size_bucket(row[4]), Text.get_prefix(row[6]) if row[6] else "(no member kept)")


def spread(rows, k):
    """Up to k of rows, spread evenly across them rather than the first k."""
    n = len(rows)
    return [rows[i * n // k] for i in range(k)] if n > k else list(rows)


def write_tsv(path, columns, rows):
    with open(path, "w") as f:
        f.write("\t".join(columns) + "\n")
        for row in rows:
            f.write("\t".join(str(x) for x in row) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--mrsty", required=True)
    parser.add_argument("--badumls", required=True)
    parser.add_argument("--umls-labels", required=True, help="The labels file rule get_umls_labels_and_synonyms writes")
    parser.add_argument("--ids-dir", required=True)
    parser.add_argument("--compendium", action="append", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--full-tsv", help="Also write every retyped clique here (keep it out of docs/).")
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)

    new_map = capture_disease_umlsmap(args.mrsty, args.badumls, args.umls_labels)
    old_map = {**new_map, T049_TREE: DISEASE}
    old_umls = umls_types(args.mrsty, old_map, args.badumls, args.umls_labels)
    new_umls = umls_types(args.mrsty, new_map, args.badumls, args.umls_labels)
    retyped = sorted(c for c in new_umls if old_umls.get(c) != new_umls[c])

    base = read_ids_types(args.ids_dir)
    types_old = {**base, **old_umls}
    types_new = {**base, **new_umls}

    rebuilder = NodeRebuilder()
    retyped_set = set(retyped)
    in_cliques = set()
    transitions = Counter()
    agree = untyped = total = 0
    changed_rows = []
    for path in args.compendium:
        with open(path) as f:
            for line in f:
                clique = json.loads(line)
                ids = [m["i"] for m in clique["identifiers"]]
                total += 1
                old = diseasephenotype.classify_disease_clique(ids, types_old)
                agree += old == clique["type"]
                untyped += old is None
                hits = retyped_set.intersection(ids)
                if not hits:
                    continue
                in_cliques |= hits
                new = diseasephenotype.classify_disease_clique(ids, types_new)
                transitions[(old, new)] += 1
                if old != new:
                    name = clique.get("preferred_name", "")
                    old_members = rebuilder.members(ids, old)
                    new_members = rebuilder.members(ids, new)
                    changed_rows.append(
                        (
                            ids[0],
                            name,
                            old,
                            new,
                            len(ids),
                            bool(VARIANT_LIKE.search(name)),
                            new_members[0] if new_members else "",
                            len(ids) - len(new_members),
                            bool(old_members) and old_members[0] == ids[0],
                        )
                    )

    changed_rows.sort()
    leader_changes = [row for row in changed_rows if row[6] != row[0]]

    by_kind = {}
    for row in changed_rows:
        by_kind.setdefault(kind_of(row), []).append(row)
    listed = {row[0]: "leader change" for row in leader_changes}
    for rows in by_kind.values():
        for row in spread(rows, EXAMPLES_PER_KIND):
            listed.setdefault(row[0], "example of kind")
    write_tsv(
        os.path.join(args.out, "retyped_cliques_sample.tsv"),
        TSV_COLUMNS + ["size_bucket", "listed_because"],
        [row[:8] + (size_bucket(row[4]), listed[row[0]]) for row in changed_rows if row[0] in listed],
    )
    if args.full_tsv:
        ensure_parent_dir(args.full_tsv)
        write_tsv(args.full_tsv, TSV_COLUMNS, [row[:8] for row in changed_rows])

    summary = {
        "mrsty": os.path.basename(args.mrsty),
        "t049_cuis_retyped": len(retyped),
        "retyped_cuis_in_a_clique": len(in_cliques),
        "retyped_cuis_in_no_clique": len(retyped_set - in_cliques),
        "cliques_replayed": total,
        "replay_agrees_with_build": agree,
        "cliques_with_no_typed_member": untyped,
        "cliques_with_a_retyped_cui": sum(transitions.values()),
        "clique_type_transitions": {f"{o} -> {n}": c for (o, n), c in sorted(transitions.items(), key=str)},
        "retyped_cliques_with_a_variant_like_name": sum(row[5] for row in changed_rows),
        "retyped_cliques_whose_old_leader_the_rebuild_reproduces": sum(row[8] for row in changed_rows),
        "retyped_cliques_that_change_leader": len(leader_changes),
        "new_leader_prefixes_of_those": dict(
            sorted(Counter(Text.get_prefix(row[6]) if row[6] else "(no member kept)" for row in leader_changes).items())
        ),
        "retyped_cliques_that_drop_a_member": sum(row[7] > 0 for row in changed_rows),
        "retyped_cliques_by_kind": {
            f"variant_like_name={v}, size={s}, new_leader={p}": len(rows) for (v, s, p), rows in sorted(by_kind.items())
        },
    }
    with open(os.path.join(args.out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
