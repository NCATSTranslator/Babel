"""Pipeline tests for the taxon concords, run against a real build.

Skipped by default unless pytest is run with --pipeline.  Run with:
    uv run pytest tests/pipeline/test_taxon.py --pipeline --no-cov -v

See docs/sources/NCBITaxon/README.md for why these hold.
"""

import os
from collections import Counter, defaultdict

import pytest

from src.prefixes import NCBITAXON
from tests.pipeline.conftest import _intermediate_concord_path, _intermediate_id_path

TAXON_CONCORDS_WITH_NCBITAXON = ["NCBI_MESH", "UMLS"]


def _built(path, rule):
    if not os.path.exists(path):
        pytest.skip(f"{path} not built; run `uv run snakemake -c all {rule}` first")
    return path


def _ncbitaxon_curies(concord_path):
    with open(concord_path) as inf:
        return [
            curie for line in inf for curie in line.rstrip("\n").split("\t")[0::2] if curie.startswith(f"{NCBITAXON}:")
        ]


@pytest.mark.pipeline
def test_umls_taxon_concord_maps_to_ncbitaxon():
    """The UMLS taxon concord should link UMLS CUIs to NCBITaxon, not just to MeSH.

    UMLS calls NCBI Taxonomy "NCBI" in MRCONSO; looking it up as "NCBITaxon" silently produced no rows at
    all, which left ~700,000 UMLS taxa as single-identifier cliques.
    """
    concord = _built(_intermediate_concord_path("taxon", "UMLS"), "taxon_update_obsolete_ncbitaxon_ids")
    count = len(_ncbitaxon_curies(concord))
    assert count > 500_000, f"only {count:,} UMLS -> NCBITaxon rows in {concord}"


@pytest.mark.pipeline
@pytest.mark.parametrize("concord_name", TAXON_CONCORDS_WITH_NCBITAXON)
def test_taxon_concords_only_use_current_ncbitaxon_ids(concord_name):
    """Every NCBITaxon CURIE in a taxon concord should be a current NCBI Taxonomy ID.

    MeSH and UMLS both cite IDs NCBI has since merged or deleted; update_obsolete_ncbitaxon_ids() replaces
    or drops them. One that slipped through would become an unlabeled NCBITaxon identifier competing with
    the current ID for the same MeSH or UMLS identifier.
    """
    concord = _built(_intermediate_concord_path("taxon", concord_name), "taxon_update_obsolete_ncbitaxon_ids")
    ids_file = _built(_intermediate_id_path("taxon", NCBITAXON), "taxon_ncbi_ids")
    with open(ids_file) as inf:
        current = {line.split("\t")[0] for line in inf}

    stale = sorted(set(_ncbitaxon_curies(concord)) - current)
    assert not stale, f"{len(stale):,} non-current NCBITaxon IDs in {concord}, e.g. {stale[:10]}"


@pytest.mark.pipeline
@pytest.mark.parametrize("concord_name", TAXON_CONCORDS_WITH_NCBITAXON)
def test_taxon_concords_do_not_follow_merges_into_broader_taxa(concord_name):
    """MeSH and UMLS "Crustacea" should not be linked to NCBITaxon:197562 "Pancrustacea".

    Both cite NCBITaxon:6657, which NCBI merged into Pancrustacea (which also contains the insects) while
    listing "Crustacea" as a name it "includes". update_obsolete_ncbitaxon_ids() should drop that merge
    rather than follow it; see docs/sources/NCBITaxon/README.md.
    """
    concord = _built(_intermediate_concord_path("taxon", concord_name), "taxon_update_obsolete_ncbitaxon_ids")
    crustacea = {"MESH:D003445", "UMLS:C0010395"}
    with open(concord) as inf:
        rows = [set(line.rstrip("\n").split("\t")) for line in inf]
    bad = [row for row in rows if f"{NCBITAXON}:197562" in row and crustacea & row]
    assert not bad, f"Crustacea linked to Pancrustacea in {concord}: {bad}"


@pytest.mark.pipeline
def test_taxon_concords_link_each_record_and_taxon_once():
    """No record should link directly to two NCBITaxon IDs, nor any NCBITaxon ID to two records of one prefix.

    NCBITaxon, MESH and UMLS are unique prefixes, so either would leave glom() to pick one link by concord
    row order. update_obsolete_ncbitaxon_ids() keeps only the link named after the other side, or none.
    test_taxon_concords_leave_glom_no_choice() checks the same across partner rows.
    """
    links = set()
    for concord_name in TAXON_CONCORDS_WITH_NCBITAXON:
        concord = _built(_intermediate_concord_path("taxon", concord_name), "taxon_update_obsolete_ncbitaxon_ids")
        with open(concord) as inf:
            for line in inf:
                subject, _, obj = line.rstrip("\n").split("\t")
                if obj.startswith(f"{NCBITAXON}:") != subject.startswith(f"{NCBITAXON}:"):
                    links.add((obj, subject) if obj.startswith(f"{NCBITAXON}:") else (subject, obj))
    taxa_per_record = Counter(record for _, record in links)
    records_per_taxon = Counter((record.split(":")[0], taxon) for taxon, record in links)
    several_taxa = sorted(record for record, n in taxa_per_record.items() if n > 1)
    several_records = sorted(key for key, n in records_per_taxon.items() if n > 1)
    assert not several_taxa, f"{len(several_taxa):,} records link to several taxa, e.g. {several_taxa[:10]}"
    assert not several_records, f"{len(several_records):,} taxa link to several records, e.g. {several_records[:10]}"


@pytest.mark.pipeline
def test_taxon_concords_leave_glom_no_choice():
    """Following every row of the taxon concords, as glom() does, should never join two CURIEs of one prefix.

    taxon_unique_prefixes makes glom() refuse such a merge, so the clique it builds would depend on concord
    row order. This is the end-to-end form of test_taxon_concords_link_each_record_and_taxon_once(): it also
    catches a record that reaches one taxon directly and another through its partner (UMLS "Daboia" and its
    MeSH heading), and two records competing for a taxon that one reaches only through a partner.
    """
    parent = {}

    def find(curie):
        parent.setdefault(curie, curie)
        while parent[curie] != curie:
            parent[curie] = parent[parent[curie]]
            curie = parent[curie]
        return curie

    for concord_name in TAXON_CONCORDS_WITH_NCBITAXON:
        concord = _built(_intermediate_concord_path("taxon", concord_name), "taxon_update_obsolete_ncbitaxon_ids")
        with open(concord) as inf:
            for line in inf:
                subject, _, obj = line.rstrip("\n").split("\t")
                parent[find(subject)] = find(obj)
    per_prefix = Counter((find(curie), curie.split(":")[0]) for curie in list(parent))
    clashes = sorted({root for (root, _), n in per_prefix.items() if n > 1})
    components = defaultdict(list)
    for curie in parent:
        if find(curie) in clashes[:10]:
            components[find(curie)].append(curie)
    examples = [sorted(members) for members in components.values()]
    assert not clashes, f"{len(clashes):,} concord components hold two CURIEs of one prefix, e.g. {examples}"
