"""Unit tests for the pair counts in docs/conflation/geneprotein-sapbert-pairs/scripts/analyze_cross_pairs.py.

The counts in grp come from set arithmetic over a group's names rather than from listing its pairs, which
is easy to get subtly wrong (an earlier version missed a name the gene shares with one protein paired with
a name only a sibling protein has). These tests build small random Parquet exports and compare grp with a
brute-force enumeration of every pair. They sit beside the script rather than in the top-level tests/
(docs/sources/AGENTS.md, "Tests for these scripts are optional, and live beside them").
"""

import importlib.util
import itertools
import os
import random
import re
import sys

import duckdb
import pytest

from src.util import get_repo_root

_SCRIPT = get_repo_root() / "docs" / "conflation" / "geneprotein-sapbert-pairs" / "scripts" / "analyze_cross_pairs.py"

# Names to draw from: gene-style names, entry labels of both kinds, a generic name, and one that the
# exporter's cleaning changes (case, a space and a trailing pipe), so normalization is exercised too.
_NAME_POOL = [
    "INS",
    "insulin",
    "c-peptide",
    "p01308_human insulin (sprot)",
    "a0a0a1_human insulin (trembl)",
    "a0a0a2_human proinsulin (trembl)",
    "uncharacterized protein",
    "x1",
    "x2",
    " Pad|",
]


@pytest.fixture(scope="module")
def acp():
    """Import the script by path: `docs/` is deliberately not a package under `src/`."""
    spec = importlib.util.spec_from_file_location("analyze_cross_pairs", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _write_build(acp, build_dir, rng):
    """Write random Conflation, Gene/Protein Synonyms and Gene Edge exports; return the expected counts.

    The expected counts per conflation leader are (new pairs, gene-protein pairs, pairs with an entry label
    among the names the gene lacks), by listing every pair of the group's cleaned names and keeping those
    that neither the gene nor any one protein has both names of.
    """

    def clean(name):
        return name.lower().strip(" |")

    tables = {"GeneProtein/Conflation": [], "Gene/Synonyms": [], "Protein/Synonyms": [], "Gene/Edge": []}
    expected = {}
    for gene_number in range(20):
        leader = f"NCBIGene:{gene_number}"
        gene_names = rng.sample(_NAME_POOL, rng.randint(1, 4))
        proteins = {
            f"UniProtKB:P{gene_number}_{p}": rng.sample(_NAME_POOL, rng.randint(1, 4)) for p in range(rng.randint(1, 4))
        }
        tables["GeneProtein/Conflation"].append((leader, leader, "NCBIGene"))
        tables["Gene/Edge"].append((leader, "HGNC" if gene_number % 3 == 0 else "NCBIGene"))
        tables["Gene/Synonyms"].extend((leader, name.lower(), "preferred") for name in gene_names)
        for protein, names in proteins.items():
            tables["GeneProtein/Conflation"].append((leader, protein, "UniProtKB"))
            tables["Protein/Synonyms"].extend((protein, name.lower()) for name in names)

        gene_set = {clean(name) for name in gene_names}
        protein_sets = [{clean(name) for name in names} for names in proteins.values()]
        new_pairs = [
            set(pair)
            for pair in itertools.combinations(sorted(gene_set.union(*protein_sets)), 2)
            if not set(pair) <= gene_set and not any(set(pair) <= names for names in protein_sets)
        ]
        expected[leader] = (
            len(new_pairs),
            sum(len(pair & gene_set) == 1 for pair in new_pairs),
            sum(any(re.match(acp.ENTRY_LABEL_PATTERN, name) for name in pair - gene_set) for pair in new_pairs),
        )

    columns = {
        "GeneProtein/Conflation": ["conflation_leader", "curie", "curie_prefix"],
        "Gene/Synonyms": ["clique_leader", "label_lc", "preferred_name"],
        "Protein/Synonyms": ["clique_leader", "label_lc"],
        "Gene/Edge": ["clique_leader", "curie_prefix"],
    }
    db = duckdb.connect()
    for name, rows in tables.items():
        type_name, table = name.split("/")
        path = acp.parquet_path(build_dir, type_name, table)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        db.execute(f"CREATE OR REPLACE TABLE t ({', '.join(f'{c} VARCHAR' for c in columns[name])})")
        db.executemany(f"INSERT INTO t VALUES ({', '.join('?' for _ in columns[name])})", rows)
        db.execute(f"COPY t TO {acp.sql_string(path)} (FORMAT parquet)")
    return expected


# PAIR COUNTS


@pytest.mark.unit
@pytest.mark.parametrize("seed", range(10))
def test_pair_counts_match_brute_force(acp, tmp_path, seed):
    """grp's new-pair, gene-protein and entry-label counts should equal a brute-force listing of the pairs,
    for random groups whose genes and proteins share names. The build directory's name contains a single
    quote, so the paths in the script's SQL must be escaped for it to run at all."""
    build_dir = str(tmp_path / "it's a build")
    expected = _write_build(acp, build_dir, random.Random(seed))

    db = duckdb.connect()
    acp.build_name_tables(db, build_dir)
    rows = db.execute(
        """SELECT leader,
            gene_trembl_pairs + gene_sprot_pairs + gene_real_pairs
                + sibling_two_label_pairs + sibling_label_real_pairs + sibling_two_real_pairs,
            gene_trembl_pairs + gene_sprot_pairs + gene_real_pairs,
            gene_trembl_pairs + gene_sprot_pairs + sibling_two_label_pairs + sibling_label_real_pairs
        FROM grp"""
    ).fetchall()

    assert {row[0]: tuple(row[1:]) for row in rows} == expected
