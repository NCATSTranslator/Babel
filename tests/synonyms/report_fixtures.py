"""A four-clique build's DuckDB Parquet exports, for the synonym-filter report tests.

The cliques, labels and names are from the 2026jul22 build (names are a subset of each clique's):

- MONDO:0007479: every label and name is a "dwarfism" one, so the filter hides the clique.
- MONDO:0008098: MONDO's label, the preferred name, is a "dwarfism" one; MeSH's and UMLS's aren't.
- MONDO:0008608: no label is filtered, two synonyms are.
- MONDO:0005148: nothing is filtered.

`Gene` has a synonym export and nothing else, as a compendium no filter entry applies to may.
"""

import duckdb

DISEASE = "biolink:Disease"
DISEASE_ANCESTORS = [DISEASE, "biolink:DiseaseOrPhenotypicFeature", "biolink:NamedThing"]
DWARF = r"\bdwarf(?:s|isms?)?\b"
MONGOL = r"\bmongol(?:oid(?:ism)?|ism)?\b"

FILTER_YAML = f"""
obsolete_synonyms:
  - pattern: '{DWARF}'
    reason: outdated term for short stature
    only_for_types: [biolink:Disease]
  - pattern: '{MONGOL}'
    reason: obsolete term for Down syndrome
    only_for_types: [biolink:Disease]
"""

# clique leader -> (preferred name, {curie: label}, names)
CLIQUES = {
    "MONDO:0007479": (
        "dwarfism, Levi type",
        {
            "MONDO:0007479": "dwarfism, Levi type",
            "MESH:C565081": "Dwarfism, Levi Type",
            "UMLS:C1851994": "Dwarfism, Levi Type",
            "OMIM:127100": "",
        },
        ["dwarfism, Levi type", "Dwarfism, Levi Type", "DWARFISM, LEVI TYPE", "SNUB-NOSED TYPE OF DWARFISM"],
    ),
    "MONDO:0008098": (
        "mesomelic dwarfism, Nievergelt type",
        {
            "MONDO:0008098": "mesomelic dwarfism, Nievergelt type",
            "MESH:C536120": "Nievergelt syndrome",
            "UMLS:C0432231": "Nievergelt syndrome",
        },
        ["mesomelic dwarfism, Nievergelt type", "Nievergelt syndrome"],
    ),
    "MONDO:0008608": (
        "Down syndrome",
        {"MONDO:0008608": "Down syndrome", "DOID:14250": "Down syndrome", "MESH:D004314": "Down Syndrome"},
        ["Down syndrome", "Trisomy 21", "MONGOLOIDISM", "mongoloidism"],
    ),
    "MONDO:0005148": (
        "type 2 diabetes mellitus",
        {"MONDO:0005148": "type 2 diabetes mellitus"},
        ["type 2 diabetes mellitus", "NIDDM"],
    ),
}


def ancestors_of(biolink_type):
    return DISEASE_ANCESTORS if biolink_type == DISEASE else [biolink_type, "biolink:NamedThing"]


def write_build(build_dir, *, without=(), no_synonym_document=()):
    """Write the exports under build_dir/duckdb/parquet/, leaving out any Disease file named in `without`, and
    the synonym rows of any clique leader in `no_synonym_document`."""
    db = duckdb.connect()
    db.execute("CREATE TABLE syn(clique_leader VARCHAR, preferred_name VARCHAR, biolink_type VARCHAR, label VARCHAR)")
    db.execute("CREATE TABLE node(curie VARCHAR, label VARCHAR)")
    db.execute("CREATE TABLE edge(clique_leader VARCHAR, curie VARCHAR, biolink_type VARCHAR)")
    for leader, (preferred_name, labels, names) in CLIQUES.items():
        if leader not in no_synonym_document:
            db.executemany("INSERT INTO syn VALUES (?, ?, ?, ?)", [(leader, preferred_name, DISEASE, n) for n in names])
        db.executemany("INSERT INTO node VALUES (?, ?)", list(labels.items()))
        db.executemany("INSERT INTO edge VALUES (?, ?, ?)", [(leader, curie, DISEASE) for curie in labels])
    disease = build_dir / "duckdb" / "parquet" / "filename=Disease"
    disease.mkdir(parents=True)
    for table, filename in [("syn", "Synonyms"), ("node", "Node"), ("edge", "Edge")]:
        if filename not in without:
            db.execute(f"COPY {table} TO '{disease / filename}.parquet' (FORMAT PARQUET)")
    gene = build_dir / "duckdb" / "parquet" / "filename=Gene"
    gene.mkdir(parents=True)
    # NCBIGene:1, A1BG.
    db.execute(
        "COPY (SELECT 'NCBIGene:1' AS clique_leader, 'A1BG' AS preferred_name, 'biolink:Gene' AS biolink_type, "
        f"'A1BG' AS label) TO '{gene / 'Synonyms.parquet'}' (FORMAT PARQUET)"
    )
    db.close()
    return build_dir
