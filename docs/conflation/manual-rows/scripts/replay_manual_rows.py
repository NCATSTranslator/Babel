"""Show what each row of input_data/manual_concords/drugchemical.tsv does, by replaying the production
drugchemical.build_conflation() over the part of a finished build that the rows touch. See ../README.md.

For every row it reports whether the row is applied or skipped (and why), which clique leads the group it
ends up in, and whether that leader is a stereo-unspecified record standing in front of a specified form of
the same InChIKey skeleton.

It first replays the rows as they were when the build was made (`--build-ref`) and compares each group's
leader with the build's own conflation, so a wrong input shows up as a mismatch and not as a finding.

Inputs, none of which is downloaded for you:
- `--duckdb-dir`: the build's `duckdb/` directory, a path or a URL. It needs `Concord.parquet` and, under
  `parquet/filename=<Type>/`, the `Edge.parquet` and `Clique.parquet` of each chemical type and of Protein,
  and `parquet/filename=DrugChemical/Conflation.parquet`.
- `--icrdf`: an `icRDF.tsv` (`uv run snakemake -c 1 babel_downloads/icRDF.tsv`). Leaders are ordered by
  information content, so use the build's own copy if there is one.

Example, about a minute with the Parquet files on disk:

    uv run python docs/conflation/manual-rows/scripts/replay_manual_rows.py \\
        --duckdb-dir data/2026jul22/duckdb --icrdf babel_downloads/icRDF.tsv --build-ref 2026jul22 \\
        --output docs/conflation/manual-rows/2026jul22.md
"""

import argparse
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from urllib.parse import quote

import duckdb

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
sys.path.insert(0, REPO_ROOT)

from src.createcompendia.drugchemical import build_conflation  # noqa: E402
from src.util import get_config  # noqa: E402

MANUAL_TSV = "input_data/manual_concords/drugchemical.tsv"

# An InChIKey's second block when the structure gives no stereochemistry or isotopes.
NO_STEREO_BLOCK = "UHFFFAOYSA"


def parse_rows(text):
    """The (subject, object) pairs of a drugchemical.tsv, read as build_conflation() reads it."""
    reader = csv.DictReader(io.StringIO(text, newline=""), dialect=csv.excel_tab)
    return [(row["subject"].strip(), row["object"].strip()) for row in reader]


def skeletons(curies, specified):
    """First InChIKey blocks among `curies`, of the keys that do (or don't) specify stereochemistry."""
    keys = [c.removeprefix("INCHIKEY:").split("-") for c in curies if c.startswith("INCHIKEY:")]
    return {k[0] for k in keys if len(k) == 3 and (k[1] != NO_STEREO_BLOCK) == specified}


def outranked_specified_forms(group, members):
    """The cliques of `group` (leader first) that specify the stereochemistry its leader leaves out.

    `members` maps a clique leader to its CURIEs. Empty when the leader specifies it, or has no InChIKey."""
    leader = members[group[0]]
    if skeletons(leader, specified=True):
        return []
    unspecified = skeletons(leader, specified=False)
    return [clique for clique in group[1:] if unspecified & skeletons(members[clique], specified=True)]


class Build:
    """The cliques of a finished build that a set of CURIEs reaches: their own cliques, and every clique
    the build conflated with those. That is all a manual row can affect, since a row only joins groups."""

    def __init__(self, duckdb_dir, curies):
        self.dir = duckdb_dir.rstrip("/")
        self.types = [output.removesuffix(".txt") for output in get_config()["chemical_outputs"]]
        self.db = duckdb.connect()
        if "://" in self.dir:
            self.db.execute("INSTALL httpfs; LOAD httpfs")
        self.db.execute("CREATE TABLE edges (type VARCHAR, leader VARCHAR, curie VARCHAR)")

        self._load(curies, by="curie")
        conflation = self._table("DrugChemical", "Conflation")
        self.built_leader = dict(
            self.db.execute(
                f"""SELECT curie, conflation_leader FROM '{conflation}' WHERE conflation_leader IN (
                    SELECT conflation_leader FROM '{conflation}' WHERE curie IN (SELECT leader FROM edges))"""
            ).fetchall()
        )
        loaded = {leader for (leader,) in self.db.execute("SELECT DISTINCT leader FROM edges").fetchall()}
        self._load(set(self.built_leader) - loaded, by="clique_leader")

        self.members, self.leader_of = {}, {}
        for leader, curie in self.db.execute("SELECT leader, curie FROM edges").fetchall():
            self.members.setdefault(leader, set()).add(curie)
            self.leader_of[curie] = leader
        in_protein = f"SELECT DISTINCT curie FROM '{self._table('Protein', 'Edge')}' WHERE list_contains(?, curie)"
        self.in_protein = {curie for (curie,) in self.db.execute(in_protein, [sorted(curies)]).fetchall()}
        self.names = {}
        for type_ in self.types:
            names = f"""SELECT clique_leader, preferred_name FROM '{self._table(type_, "Clique")}'
                WHERE clique_leader IN (SELECT leader FROM edges)"""
            self.names.update(self.db.execute(names).fetchall())

    def _table(self, filename, table):
        partition = f"filename={filename}"
        if "://" in self.dir:
            partition = quote(partition)
        return f"{self.dir}/parquet/{partition}/{table}.parquet"

    def _load(self, curies, by):
        for type_ in self.types:
            path = self._table(type_, "Edge")
            self.db.execute(
                f"""INSERT INTO edges SELECT DISTINCT ?, clique_leader, curie FROM '{path}' WHERE clique_leader IN (
                    SELECT clique_leader FROM '{path}' WHERE list_contains(?, {by}))""",
                [type_, sorted(curies)],
            )

    def write_inputs(self, workdir):
        """Write these cliques, and the DrugChemical concord rows between their members, as build_conflation() reads them."""
        for type_ in self.types:
            cliques = {}
            for leader, curie in self.db.execute(
                "SELECT leader, curie FROM edges WHERE type = ? ORDER BY leader, curie", [type_]
            ).fetchall():
                cliques.setdefault(leader, [leader]).extend([curie] if curie != leader else [])
            with open(os.path.join(workdir, f"{type_}.txt"), "w") as out:
                for curies in cliques.values():
                    clique = {"type": f"biolink:{type_}", "identifiers": [{"i": curie} for curie in curies]}
                    out.write(json.dumps(clique) + "\n")
        # glom() keeps the first INCHIKEY leader it meets, so these rows must reach build_conflation() in the
        # build's order. Concord.parquet has no row number to sort on; a scan with a plain filter keeps its order
        # (DuckDB's preserve_insertion_order), where `IN (SELECT ...)` would make it a hash join, which needn't.
        curies = [curie for (curie,) in self.db.execute("SELECT DISTINCT curie FROM edges").fetchall()]
        for concord in ("RXNORM", "UMLS", "PUBCHEM_RXNORM"):
            rows = self.db.execute(
                f"""SELECT subj, pred, obj FROM '{self.dir}/Concord.parquet'
                    WHERE filename LIKE '%/drugchemical/concords/{concord}'
                    AND list_contains(?, subj) AND list_contains(?, obj)""",
                [curies, curies],
            ).fetchall()
            with open(os.path.join(workdir, concord), "w") as out:
                out.writelines("\t".join(row) + "\n" for row in rows)

    def replay(self, workdir, manual_tsv, icrdf):
        """Run build_conflation() with `manual_tsv` (its text). Returns {clique leader: its group, leader first}."""
        paths = {name: os.path.join(workdir, name) for name in ("manual.tsv", "conflation.txt", "metadata.yaml")}
        with open(paths["manual.tsv"], "w", newline="") as out:
            out.write(manual_tsv)
        build_conflation(
            paths["manual.tsv"],
            *(os.path.join(workdir, concord) for concord in ("RXNORM", "UMLS", "PUBCHEM_RXNORM")),
            os.path.join(workdir, "Drug.txt"),
            [os.path.join(workdir, f"{type_}.txt") for type_ in self.types],
            icrdf,
            paths["conflation.txt"],
            input_metadata_yamls=[],
            output_metadata_yaml=paths["metadata.yaml"],
        )
        with open(paths["conflation.txt"]) as inf:
            return {clique: group for group in map(json.loads, inf) for clique in group}

    def skip_reason(self, subject, object_):
        """Why build_conflation() skips this row, or None if it applies it."""
        missing = [curie for curie in (subject, object_) if curie not in self.leader_of]
        if missing:
            return "; ".join(
                f"`{curie}` is {'only in Protein' if curie in self.in_protein else 'in no chemical compendium'}"
                for curie in missing
            )
        if self.leader_of[subject] == self.leader_of[object_]:
            return "both are already in one clique"
        return None


def bullet(text):
    """A Markdown list item, wrapped at the 100 columns rumdl checks."""
    return textwrap.fill(f"- {text}", width=100, subsequent_indent="  ", break_long_words=False, break_on_hyphens=False)


def report(build, build_ref, rows, build_rows, groups, build_groups):
    """The Markdown report: the check against the build, the rows that need a look, then every row."""
    mismatches = sorted(c for c, group in build_groups.items() if build.built_leader.get(c) != group[0])
    missing = sorted(set(build.built_leader) - set(build_groups))
    lines, flagged, skipped = [], [], []
    for subject, object_ in rows:
        new = "" if (subject, object_) in build_rows else "yes"
        reason = build.skip_reason(subject, object_)
        if reason:
            skipped.append(bullet(f"`{subject}` to `{object_}`: {reason}."))
            lines.append(f"| `{subject}` | `{object_}` | {new} | skipped | |")
            continue
        ends = [groups.get(build.leader_of[c], [build.leader_of[c]]) for c in (subject, object_)]
        group = ends[0]
        if ends[0] != ends[1]:
            flagged.append(bullet(f"`{subject}` to `{object_}`: applied, but its two sides are in different groups."))
        for clique in outranked_specified_forms(group, build.members):
            flagged.append(
                bullet(
                    f'`{subject}` to `{object_}`: led by `{group[0]}` "{build.names.get(group[0])}", which leaves out '
                    f'the stereochemistry that `{clique}` "{build.names.get(clique)}" specifies.'
                )
            )
        lines.append(
            f'| `{subject}` | `{object_}` | {new} | `{group[0]}` "{build.names.get(group[0])}" | {len(group)} |'
        )
    return "\n".join(
        [
            f"# What each manual DrugChemical row does, replayed on {build_ref}",
            "",
            "Generated by `scripts/replay_manual_rows.py`; [`README.md`](README.md) says how to read it.",
            "",
            "## Does the replay match the build?",
            "",
            f"With the rows the build was made with (`{build_ref}`), the replay gives {len(build_groups):,} conflated",
            f"cliques. {len(mismatches)} have a different leader from the build's, and {len(missing)} that the build",
            "conflated are missing.",
            *[f"- `{c}`" for c in mismatches + missing],
            "",
            "## Rows to look at",
            "",
            *(sorted(set(flagged)) or ["None."]),
            "",
            f"## Skipped rows ({len(skipped)} of {len(rows)})",
            "",
            *(skipped or ["None."]),
            "",
            f"## Every row ({len(rows)})",
            "",
            f"*New* marks a row that {build_ref} was not built with. *Cliques* is the size of the conflated group.",
            "",
            "| Subject | Object | New | Leader of the group | Cliques |",
            "|---|---|---|---|---:|",
            *lines,
            "",
        ]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--duckdb-dir", required=True, help="The build's duckdb/ directory, a path or a URL")
    parser.add_argument("--icrdf", required=True, help="Path to icRDF.tsv")
    parser.add_argument("--build-ref", required=True, help="Git ref the build was made from, e.g. 2026jul22")
    parser.add_argument("--manual", default=os.path.join(REPO_ROOT, MANUAL_TSV), help="The rows to replay")
    parser.add_argument("--output", required=True, help="Markdown report to write")
    args = parser.parse_args()

    with open(args.manual, newline="") as inf:
        manual = inf.read()
    at_build = subprocess.run(
        ["git", "show", f"{args.build_ref}:{MANUAL_TSV}"], cwd=REPO_ROOT, check=True, capture_output=True
    ).stdout.decode()
    rows, build_rows = parse_rows(manual), parse_rows(at_build)

    build = Build(args.duckdb_dir, {curie for row in rows + build_rows for curie in row})
    with tempfile.TemporaryDirectory() as workdir:
        build.write_inputs(workdir)
        build_groups = build.replay(workdir, at_build, args.icrdf)
        groups = build.replay(workdir, manual, args.icrdf)
    with open(args.output, "w") as out:
        out.write(report(build, args.build_ref, rows, set(build_rows), groups, build_groups))


if __name__ == "__main__":
    main()
