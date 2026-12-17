"""How much of a CURIE blocklist the synonym filter accounts for.

Name Resolver has been kept clean by deleting a list of CURIEs from each index after it is loaded.
Most of those CURIEs were listed to hide one outdated name, which `SynonymFilter` can now remove on
its own (#738). This module measures a blocklist against a build: for each entry, expanded to its
subclasses in the ontologies as they are today, which CURIEs the build has at all, which clique each
is in, and what the filter does to that clique (`src/synonyms/report.py`). An entry whose cliques
all come out ``names_removed``, ``renamed`` or ``hidden`` no longer needs blocking; one that comes
out ``untouched`` was blocked for what the concept is, and needs another answer.

The blocklist is a file the caller names. Nothing here reads one from a fixed place, and a
blocklist is not something to commit to this repository.

Expanding from the current ontologies matters: a list expanded once goes stale as terms are added
below an entry, and nothing reports the ones it misses.
"""

import pathlib
from collections import Counter, defaultdict
from dataclasses import dataclass

import yaml

from src.synonyms.report import FilterReport, parquet_directory
from src.util import Text, sql_str

# The prefixes an entry can be expanded for: the ontologies UberGraph.get_subclasses_of() declares.
# An entry with any other prefix (a UMLS CUI, say) stands for itself alone.
EXPANDABLE_PREFIXES = frozenset({"UBERON", "CL", "EMAPA", "GO", "CHEBI", "MONDO", "HP", "MP", "NCIT", "PR", "EFO"})

# What becomes of a blocked CURIE, besides the three outcomes of report.clique_outcome():
ABSENT = "absent"  # the build has no clique containing it
UNTOUCHED = "untouched"  # the filter removes nothing from its clique


@dataclass(frozen=True)
class BlocklistEntry:
    curie: str
    label: str
    include_subclasses: bool


@dataclass(frozen=True)
class CurieCoverage:
    """One blocked CURIE: the entry it came from, where the build has it, and its clique's outcome."""

    entry: str
    curie: str
    compendium: str
    clique_leader: str
    outcome: str


def read_blocklist(path) -> list[BlocklistEntry]:
    """Read a blocklist: a YAML file with a `block:` mapping, or a text file of CURIEs.

    The YAML form is `block: {<CURIE>: {label: ..., include_subclasses: true|false, ...}}`, with
    `include_subclasses` defaulting to true and any other key ignored. Any file not named `.yaml` or
    `.yml` is read as text: one CURIE a line, blank lines and `#` comments skipped. Those entries
    are not expanded, since a flat list has usually been expanded already.
    """
    path = pathlib.Path(path)
    if path.suffix not in (".yaml", ".yml"):
        lines = (line.strip() for line in path.read_text().splitlines())
        return [BlocklistEntry(line, "", False) for line in lines if line and not line.startswith("#")]
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data.get("block"), dict):
        raise ValueError(f"{path} has no `block:` mapping of CURIEs.")
    return [
        BlocklistEntry(curie, str((info or {}).get("label", "")), bool((info or {}).get("include_subclasses", True)))
        for curie, info in data["block"].items()
    ]


def expand_blocklist(entries, descendants_of) -> dict[str, set[str]]:
    """Map each entry's CURIE to itself plus, where it asks for them, its subclasses in its own ontology.

    Only subclasses with the entry's own prefix are kept. UberGraph's inferred hierarchy puts terms of
    other ontologies below a term too (mouse phenotypes from MP below an HP term), and an entry that
    names an HP or MONDO term means that ontology's branch: the lists this replaces were expanded
    from one OWL file per ontology.

    :param descendants_of: Maps a CURIE to its subclasses' CURIEs, e.g. via
        UberGraph.get_subclasses_of(). Called only for an entry with include_subclasses and a
        prefix in EXPANDABLE_PREFIXES.
    """
    expansion = {}
    for entry in entries:
        curies = {entry.curie}
        prefix = Text.get_prefix(entry.curie)
        if entry.include_subclasses and prefix in EXPANDABLE_PREFIXES:
            curies.update(curie for curie in descendants_of(entry.curie) if Text.get_prefix(curie) == prefix)
        expansion[entry.curie] = curies
    return expansion


def blocklist_coverage(build_dir, expansion, report: FilterReport, db) -> list[CurieCoverage]:
    """Return what becomes of every CURIE of an expanded blocklist, in the blocklist's order.

    A CURIE in more than one clique (the build's duplicates) gets a row for each. A clique in a
    compendium the report skipped is ``untouched``: no filter entry applies to it.
    """
    edges = parquet_directory(build_dir) / "filename=*" / "Edge.parquet"
    curies = sorted(set().union(*expansion.values())) if expansion else []
    found = defaultdict(list)  # curie -> [(compendium, clique leader)], for the CURIEs the build has
    for curie, compendium, leader in db.execute(
        f"SELECT curie, filename, clique_leader FROM read_parquet({sql_str(edges)}, hive_partitioning=true) "
        f"WHERE curie IN (SELECT unnest($1::VARCHAR[])) ORDER BY curie, filename, clique_leader",
        [curies],
    ).fetchall():
        found[curie].append((compendium, leader))
    outcomes = {(clique.compendium, clique.clique_leader): clique.outcome for clique in report.cliques}

    coverage = []
    for entry, entry_curies in expansion.items():
        # The entry's own CURIE first, then its subclasses in CURIE order.
        for curie in sorted(entry_curies, key=lambda c: (c != entry, c)):
            if curie not in found:
                coverage.append(CurieCoverage(entry, curie, "", "", ABSENT))
                continue
            for compendium, leader in found[curie]:
                outcome = outcomes.get((compendium, leader), UNTOUCHED)
                coverage.append(CurieCoverage(entry, curie, compendium, leader, outcome))
    return coverage


def coverage_summary(entries, coverage) -> list[dict]:
    """Return one row per blocklist entry: its CURIEs, how many the build has, and their cliques by outcome.

    `not_leader` counts CURIEs that are in a clique led by another identifier: deleting that CURIE
    from an index keyed by clique leader removes nothing. The outcome columns count distinct cliques.
    """
    by_entry = defaultdict(list)
    for row in coverage:
        by_entry[row.entry].append(row)
    summary = []
    for entry in entries:
        rows = by_entry[entry.curie]
        present = [row for row in rows if row.outcome != ABSENT]
        cliques = {(row.compendium, row.clique_leader): row.outcome for row in present}
        outcomes = Counter(cliques.values())
        summary.append(
            {
                "entry": entry.curie,
                "label": entry.label,
                "include_subclasses": entry.include_subclasses,
                "curies": len({row.curie for row in rows}),
                "in_build": len({row.curie for row in present}),
                "not_leader": len({row.curie for row in present if row.curie != row.clique_leader}),
                "cliques": len(cliques),
                "untouched": outcomes[UNTOUCHED],
                "names_removed": outcomes["names_removed"],
                "renamed": outcomes["renamed"],
                "hidden": outcomes["hidden"],
            }
        )
    return summary
