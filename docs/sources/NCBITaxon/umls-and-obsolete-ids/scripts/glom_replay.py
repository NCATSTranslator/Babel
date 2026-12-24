"""Replay glom() over two versions of the final taxon concords and compare the NCBITaxon each record joins.

Measuring a change to update_obsolete_ncbitaxon_ids() this way takes minutes, where rebuilding the taxon
compendium on both sides takes a full set of upstream ids files. It shows only how the concords join
MeSH, UMLS and NCBITaxon, not the ids files' singletons, labels or types (see docs/sources/AGENTS.md,
"Replaying a pipeline function beats rebuilding to measure a change").

Three subcommands, run from the repository root:

    # Resolve the raw concords with the update_obsolete_ncbitaxon_ids() on PYTHONPATH. For the "before"
    # side, check the base commit out in a git worktree and put that worktree first on PYTHONPATH.
    PYTHONPATH=. uv run python docs/sources/NCBITaxon/umls-and-obsolete-ids/scripts/glom_replay.py resolve \\
        INTERMEDIATE/taxon/raw_concords babel_downloads OUT_DIR

    # Compare two resolved sides; writes glom-replay.md and glom-replay.csv to OUTDIR.
    PYTHONPATH=. uv run python docs/sources/NCBITaxon/umls-and-obsolete-ids/scripts/glom_replay.py compare \\
        BEFORE_DIR AFTER_DIR babel_downloads "description of the two sides" OUTDIR

    # Print the NCBITaxon each CURIE joins on one resolved side, with both labels; for example, the
    # 18 CURIEs listed in #1143.
    PYTHONPATH=. uv run python docs/sources/NCBITaxon/umls-and-obsolete-ids/scripts/glom_replay.py taxa \\
        OUT_DIR babel_downloads CURIE [CURIE ...]

`compare` also counts, for each side, the concord components that hold two CURIEs of one prefix: following
every row would put them in one clique, so glom() refuses a merge and concord row order decides the result.
"""

import csv
import sys
import textwrap
from collections import Counter, defaultdict
from pathlib import Path

from src.babel_utils import glom
from src.createcompendia.taxon import update_obsolete_ncbitaxon_ids
from src.model.intermediates import read_concord_pairs
from src.util import get_config

CONCORDS = ["UMLS", "NCBI_MESH"]
SAMPLE_SIZE = 10


def resolve(raw_dir, downloads_dir, out_dir):
    downloads_dir = Path(downloads_dir)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    update_obsolete_ncbitaxon_ids(
        {name: (str(Path(raw_dir) / name), str(Path(out_dir) / name)) for name in CONCORDS},
        str(downloads_dir / "NCBITaxon" / "taxdump.tar"),
        [str(downloads_dir / "MESH" / "labels"), str(downloads_dir / "UMLS" / "labels")],
        [str(downloads_dir / "UMLS" / "synonyms")],
    )


def glommed_taxon(concords_dir):
    """Map each MeSH/UMLS CURIE to the NCBITaxon glom() puts in its clique (or None), as rule taxon_compendia
    would from these concords alone: in config.yaml's taxon_concords order, with its taxon_unique_prefixes."""
    config = get_config()
    dicts = {}
    for name in config["taxon_concords"]:
        glom(dicts, read_concord_pairs(Path(concords_dir) / name), unique_prefixes=config["taxon_unique_prefixes"])
    result = {}
    for members in {frozenset(clique) for clique in dicts.values()}:
        taxa = [m for m in members if m.startswith("NCBITaxon:")]
        for member in members:
            if not member.startswith("NCBITaxon:"):
                result[member] = taxa[0] if taxa else None
    return result


def clashing_components(concords_dir):
    """Count the components, following every row, that hold two CURIEs of one prefix."""
    parent = {}

    def find(curie):
        parent.setdefault(curie, curie)
        while parent[curie] != curie:
            parent[curie] = parent[parent[curie]]
            curie = parent[curie]
        return curie

    for name in CONCORDS:
        for subject, obj in read_concord_pairs(Path(concords_dir) / name):
            parent[find(subject)] = find(obj)
    per_prefix = Counter((find(curie), curie.split(":")[0]) for curie in list(parent))
    return Counter(prefix for (_, prefix), n in per_prefix.items() if n > 1)


def compare(before_dir, after_dir, downloads_dir, description, outdir):
    outdir = Path(outdir)
    before, after = glommed_taxon(before_dir), glommed_taxon(after_dir)
    changes = []
    for curie in sorted(set(before) | set(after)):
        old, new = before.get(curie), after.get(curie)
        if old != new:
            kind = "gained" if old is None else "lost" if new is None else "changed"
            changes.append({"curie": curie, "kind": kind, "before": old or "", "after": new or ""})

    labels = {}
    needed = {c for change in changes for c in (change["curie"], change["before"], change["after"])}
    for prefix in ["MESH", "UMLS", "NCBITaxon"]:
        path = Path(downloads_dir) / prefix / "labels"
        if not path.exists():
            continue
        with open(path) as inf:
            for line in inf:
                curie, label = line.rstrip("\n").split("\t")[:2]
                if curie in needed:
                    labels[curie] = label
    for change in changes:
        for key in ["curie", "before", "after"]:
            change[f"{key}_label"] = labels.get(change[key], "")

    with open(outdir / "glom-replay.csv", "w", newline="") as outf:
        writer = csv.DictWriter(outf, fieldnames=list(changes[0].keys()) if changes else ["curie"])
        writer.writeheader()
        writer.writerows(changes)

    counts = Counter((change["curie"].split(":")[0], change["kind"]) for change in changes)
    clashes = {side: clashing_components(d) for side, d in [("before", before_dir), ("after", after_dir)]}
    lines = [
        "# glom() replay of the taxon concords",
        "",
        textwrap.fill(f"{description}.", width=100, break_on_hyphens=False),
        "",
        "Concord components that hold two CURIEs of one prefix, so that glom() decides by row order:",
        "",
        "| prefix | before | after |",
        "|---|---|---|",
    ]
    for prefix in sorted(set(clashes["before"]) | set(clashes["after"]) | {"MESH", "NCBITaxon", "UMLS"}):
        lines.append(f"| {prefix} | {clashes['before'][prefix]:,} | {clashes['after'][prefix]:,} |")
    lines += [
        "",
        "Records whose NCBITaxon changed (all of them are in `glom-replay.csv`):",
        "",
        "| prefix | gained | lost | changed |",
        "|---|---|---|---|",
    ]
    for prefix in sorted({p for p, _ in counts}):
        lines.append(
            f"| {prefix} | " + " | ".join(f"{counts[(prefix, k)]:,}" for k in ["gained", "lost", "changed"]) + " |"
        )
    by_kind = defaultdict(list)
    for change in changes:
        by_kind[(change["curie"].split(":")[0], change["kind"])].append(change)
    for (prefix, kind), selected in sorted(by_kind.items()):
        step = max(1, len(selected) // SAMPLE_SIZE)
        lines += [
            "",
            f"## {prefix} {kind}",
            "",
            f"{min(SAMPLE_SIZE, len(selected))} of {len(selected):,}, spread evenly over them in CURIE order:",
            "",
            "| record | before | after |",
            "|---|---|---|",
        ]
        for c in selected[::step][:SAMPLE_SIZE]:
            lines.append(
                f"| {c['curie']} {c['curie_label']} | {c['before']} {c['before_label']} | {c['after']} {c['after_label']} |"
            )
    (outdir / "glom-replay.md").write_text("\n".join(lines) + "\n")


def print_taxa(concords_dir, downloads_dir, curies):
    """Print each CURIE, its label, the NCBITaxon glom() puts it with (empty if none) and that taxon's label."""
    taxa = glommed_taxon(concords_dir)
    wanted = set(curies) | {taxon for taxon in taxa.values() if taxon}
    labels = {}
    for prefix in ["NCBITaxon", "UMLS", "MESH"]:
        with open(Path(downloads_dir) / prefix / "labels") as inf:
            for line in inf:
                curie, _, label = line.rstrip("\n").partition("\t")
                if curie in wanted:
                    labels.setdefault(curie, label)
    for curie in curies:
        taxon = taxa.get(curie)
        print("\t".join([curie, labels.get(curie, ""), taxon or "", labels.get(taxon, "") if taxon else ""]))


if __name__ == "__main__":
    if sys.argv[1] == "resolve":
        resolve(*sys.argv[2:5])
    elif sys.argv[1] == "compare":
        compare(*sys.argv[2:7])
    elif sys.argv[1] == "taxa":
        print_taxa(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        raise ValueError(f"Unknown subcommand {sys.argv[1]!r}: expected resolve, compare or taxa")
