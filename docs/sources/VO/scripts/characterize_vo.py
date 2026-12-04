"""Characterize the Vaccine Ontology (VO) and measure how much of it joins existing Babel cliques.

This is the measurement behind the decision recorded in docs/sources/VO/README.md not to add VO as
a Babel source. It:

1. loads a VO OWL release into an in-memory pyoxigraph store;
2. tabulates the non-deprecated VO classes by `oboInOwl:inSubset`, and by which external identifier
   each carries (VO stores RxNorm, CVX, OMOP and VIOLIN ids as VO-specific annotation properties,
   and UMLS / MeSH as `oboInOwl:hasDbXref`);
3. normalizes every RxNorm, UMLS and MeSH id against Node Normalization (the last released build),
   to see which VO classes would join an existing clique and which would not;
4. checks whether VO is registered in the Biolink Model at all.

Run from the repo root, giving it a downloaded VO release. The committed TSVs and the README's
counts come from release 2026-11-30, so download that one to reproduce them (the unversioned
http://purl.obolibrary.org/obo/vo.owl is whatever VO released last):

    mkdir -p data/vo-investigation/download
    curl -sL -o data/vo-investigation/download/vo.owl \
        http://purl.obolibrary.org/obo/vo/releases/2026-11-30/vo.owl
    uv run python docs/sources/VO/scripts/characterize_vo.py data/vo-investigation/download/vo.owl

Writes, into docs/sources/VO/:

- vo-classes-summary.json: what the class table (one row per non-deprecated VO class: its subsets
  and which external ids it carries) contains, as counts and fractions: classes per subset and per
  external id, the vaccine subset by best id and by exact id combination, and each analysis group
  from group_of() as a share of all live classes and of the would-be singletons. The table itself
  is not written: it is ~14,000 rows that nobody reads row by row, and match_singletons.py rebuilds
  it from the OWL with class_table().
- vo-xref-normalization.tsv: one row per (VO class, RxNorm/UMLS/MeSH id), with the clique it
  normalizes to (empty if it does not normalize). match_singletons.py reads it.

and prints the summary tables quoted in the README.

NCBIGene annotations (`OGG_0000000006`) are deliberately not normalized: they sit almost entirely on
cancer vaccines and name the vaccine's target gene, not an equivalent concept.
"""

import collections
import csv
import json
import sys
import urllib.request
from pathlib import Path

import pyoxigraph as ox

from src.util import get_biolink_model_toolkit, get_biolink_prefix_map, get_config

OUT_DIR = Path("docs/sources/VO")
NODENORM_URL = "https://nodenormalization-sri.renci.org/get_normalized_nodes"
NODENORM_BATCH = 500

PREFIXES = """
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX oio: <http://www.geneontology.org/formats/oboInOwl#>
PREFIX obo: <http://purl.obolibrary.org/obo/>
"""

# VO-specific annotation properties that carry external identifiers (labels from VO itself).
RXNORM_ID = "obo:VO_0003198"  # "RxNorm ID"
CVX_CODE = "obo:VO_0005438"  # "CVX code"
OMOP_ID = "obo:VO_0010151"  # "OMOP concept ID" (RxNorm or OHDSI RxNorm Extension concepts)
VIOLIN_ID = "obo:VO_0001818"  # "VIOLIN vaccine ID"

# The class table's id columns, in the priority order best_id() uses.
ID_COLUMNS = ["rxnorm", "umls_mesh", "cvx", "omop", "violin"]

# Analysis groups. Every live class falls in exactly one: JOINS if any of its RxNorm / UMLS / MeSH
# ids normalizes, otherwise a would-be-singleton group from group_of().
JOINS = "joins an existing clique"
VACCINE_GROUPS = {
    "rxnorm": "vaccine: RxNorm (not in Babel)",
    "umls_mesh": "vaccine: UMLS/MeSH (not in Babel)",
    "cvx": "vaccine: CVX",
    "omop": "vaccine: OMOP / RxNorm Extension",
    "violin": "vaccine: VIOLIN",
    "none": "vaccine: no id",
}
SUBSET_GROUPS = ["protein", "gene", "vaccine adjuvant", "vaccine component"]

# What each column of the class table means, for vo-classes-summary.json.
CLASS_COLUMNS = {
    "vo": "the VO class's CURIE (live VO_ classes only: deprecated and imported terms are left out)",
    "subsets": "the class's oboInOwl:inSubset values; a class can be in several, or none",
    "rxnorm": "has a VO:0003198 'RxNorm ID' annotation",
    "umls_mesh": "has an oboInOwl:hasDbXref starting 'CUI:', 'UMLS_CUI:' or 'MeSH:'",
    "cvx": "has a VO:0005438 'CVX code' annotation",
    "omop": "has a VO:0010151 'OMOP concept ID' annotation (RxNorm or OHDSI RxNorm Extension)",
    "violin": "has a VO:0001818 'VIOLIN vaccine ID' annotation",
}

LIVE_VO_CLASS = """
?c a owl:Class .
FILTER(STRSTARTS(STR(?c), "http://purl.obolibrary.org/obo/VO_"))
FILTER NOT EXISTS { ?c owl:deprecated true }
"""


def query(store, sparql):
    """Run a SELECT and return rows of plain strings (None for unbound)."""
    return [[None if v is None else v.value for v in row] for row in store.query(PREFIXES + sparql)]


def curie(iri):
    return iri.rsplit("/", 1)[1].replace("_", ":", 1)


def load_store(owl_path):
    """Load a VO OWL (RDF/XML) release into an in-memory pyoxigraph store."""
    store = ox.Store()
    store.bulk_load(path=owl_path, format=ox.RdfFormat.RDF_XML)
    return store


def class_table(store):
    """One dict per live VO class, sorted by CURIE.

    Keys: `vo` (CURIE), `subsets` (list of `oboInOwl:inSubset` names), and a bool per ID_COLUMNS
    entry saying whether the class carries that kind of external id.
    """
    rows = query(
        store,
        f"""
        SELECT ?c (GROUP_CONCAT(DISTINCT REPLACE(STR(?ss), "^.*[#/]", ""); separator="|") AS ?subsets)
          (EXISTS {{ ?c {RXNORM_ID} ?a }} AS ?rxnorm)
          (EXISTS {{ ?c oio:hasDbXref ?x FILTER(REGEX(STR(?x), "^(CUI|UMLS_CUI|MeSH):")) }} AS ?umls_mesh)
          (EXISTS {{ ?c {CVX_CODE} ?b }} AS ?cvx)
          (EXISTS {{ ?c {OMOP_ID} ?o }} AS ?omop)
          (EXISTS {{ ?c {VIOLIN_ID} ?v }} AS ?violin)
        WHERE {{ {LIVE_VO_CLASS} OPTIONAL {{ ?c oio:inSubset ?ss }} }}
        GROUP BY ?c
        """,
    )
    table = [
        {
            "vo": curie(r[0]),
            "subsets": r[1].split("|") if r[1] else [],
            **{column: value == "true" for column, value in zip(ID_COLUMNS, r[2:])},
        }
        for r in rows
    ]
    return sorted(table, key=lambda row: row["vo"])


def best_id(row):
    """The first kind of external id in ID_COLUMNS that a class-table row carries, or "none"."""
    return next((column for column in ID_COLUMNS if row[column]), "none")


def group_of(row, joining):
    """The analysis group of a class-table row, given the set of VO CURIEs that join a clique."""
    if row["vo"] in joining:
        return JOINS
    subsets = set(row["subsets"])
    if "cancer vaccine" in subsets:
        return "cancer vaccine"
    if "vaccine" in subsets:
        return VACCINE_GROUPS[best_id(row)]
    return next((s for s in SUBSET_GROUPS if s in subsets), "other")


def xref_table(store):
    """(VO class, label, CURIE) for every RxNorm, UMLS and MeSH id VO asserts.

    VO writes some xrefs with a space after the colon ("MeSH: D022541"), so local ids are stripped.

    The label is optional and aggregated, so a class with no rdfs:label still gets its rows (label
    "") and one with several gets one row per id, not one per label. match_singletons.py treats a
    class missing from this table as unresolved, so dropping an unlabelled class here would count a
    joinable class as a would-be singleton. MIN() rather than SAMPLE() keeps the choice stable.
    """
    rows = query(
        store,
        f"""
        SELECT ?c (MIN(STR(?l)) AS ?label) ?id WHERE {{
          {LIVE_VO_CLASS}
          OPTIONAL {{ ?c rdfs:label ?l }}
          {{ ?c {RXNORM_ID} ?r BIND(CONCAT("RXCUI:", STR(?r)) AS ?id) }} UNION
          {{ ?c oio:hasDbXref ?x FILTER(REGEX(STR(?x), "^(CUI|UMLS_CUI):"))
             BIND(CONCAT("UMLS:", REPLACE(STRAFTER(STR(?x), ":"), " ", "")) AS ?id) }} UNION
          {{ ?c oio:hasDbXref ?x FILTER(STRSTARTS(STR(?x), "MeSH:"))
             BIND(CONCAT("MESH:", REPLACE(STRAFTER(STR(?x), ":"), " ", "")) AS ?id) }}
        }}
        GROUP BY ?c ?id
        """,
    )
    return sorted((curie(c), label or "", xid) for c, label, xid in rows)


def fetch_normalized(curies):
    """Normalize CURIEs against Node Normalization, without conflation. Returns {curie: result or None}."""
    results = {}
    for i in range(0, len(curies), NODENORM_BATCH):
        body = json.dumps(
            {"curies": curies[i : i + NODENORM_BATCH], "conflate": False, "drug_chemical_conflate": False}
        ).encode()
        request = urllib.request.Request(NODENORM_URL, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=300) as response:
            results.update(json.load(response))
    return results


def write_summary(path, version, classes, joining):
    """Write vo-classes-summary.json: counts and fractions describing the class table.

    Dicts are ordered (largest first, then by name) rather than key-sorted, and fractions are
    rounded to four places, so a rerun on the same release diffs cleanly. The groups depend on
    which ids normalized, so they move with the NodeNorm release even when VO does not.
    """
    total = len(classes)

    def share(n, of=total):
        return {"classes": n, "fraction": round(n / of, 4)}

    def ordered(counter, of=total):
        return {k: share(n, of) for k, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))}

    vaccines = [c for c in classes if "vaccine" in c["subsets"]]
    groups = collections.Counter(group_of(c, joining) for c in classes)
    singletons = total - groups[JOINS]
    summary = {
        "description": (
            "Summary of the VO class table: one row per live VO class, with its subsets and which "
            "external ids it carries. docs/sources/VO/scripts/characterize_vo.py writes this, and "
            "class_table() in that script rebuilds the full table from the OWL. 'fraction' is of all "
            "live classes unless the key says otherwise."
        ),
        "vo_release": version,
        "columns": CLASS_COLUMNS,
        "live_classes": total,
        "classes_with_id": {column: share(sum(c[column] for c in classes)) for column in ID_COLUMNS},
        "subsets": ordered(collections.Counter(s for c in classes for s in c["subsets"])),
        "vaccine_subset": {
            "classes": len(vaccines),
            "by_best_id_note": (
                f"each class counted once, under the first id it has in the order {', '.join(ID_COLUMNS)}"
            ),
            "by_best_id": ordered(collections.Counter(best_id(c) for c in vaccines), len(vaccines)),
            "by_id_combination": ordered(
                collections.Counter("+".join(col for col in ID_COLUMNS if c[col]) or "none" for c in vaccines),
                len(vaccines),
            ),
        },
        "groups_note": (
            f"group_of() puts every live class in exactly one group: '{JOINS}' if any of its RxNorm, "
            "UMLS or MeSH ids normalizes in NodeNorm, otherwise a would-be-singleton group"
        ),
        "would_be_singletons": share(singletons),
        "groups": {
            group: {
                "classes": n,
                "fraction_of_live_classes": round(n / total, 4),
                **({} if group == JOINS else {"fraction_of_would_be_singletons": round(n / singletons, 4)}),
            }
            for group, n in sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))
        },
    }
    with open(path, "w") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")


def print_counts(title, counter):
    print(f"\n== {title}")
    for key, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"{n:7d}  {key}")


def main(owl_path):
    store = load_store(owl_path)
    (version,) = query(store, "SELECT ?v WHERE { ?o a owl:Ontology ; owl:versionIRI ?v }")[0]
    print(f"VO release: {version}")

    classes = class_table(store)
    print(f"\n{len(classes)} live VO classes")
    print_counts("classes per subset", collections.Counter(s for c in classes for s in c["subsets"]))

    vaccines = [c for c in classes if "vaccine" in c["subsets"]]
    print_counts("'vaccine' subset by best external id", collections.Counter(best_id(c) for c in vaccines))

    xrefs = xref_table(store)
    normalized = fetch_normalized(sorted({x for _, _, x in xrefs}))
    with open(OUT_DIR / "vo-xref-normalization.tsv", "w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["vo", "vo_label", "xref", "clique_leader", "clique_label", "clique_type", "clique_size"])
        for vo, label, xid in xrefs:
            r = normalized.get(xid)
            if r:
                w.writerow(
                    [
                        vo,
                        label,
                        xid,
                        r["id"]["identifier"],
                        r["id"].get("label", ""),
                        r["type"][0],
                        len(r["equivalent_identifiers"]),
                    ]
                )
            else:
                w.writerow([vo, label, xid, "", "", "", 0])

    print_counts(
        "xrefs by prefix and NodeNorm type",
        collections.Counter(
            f"{x.split(':')[0]:6s} {normalized[x]['type'][0] if normalized.get(x) else 'UNRESOLVED'}"
            for _, _, x in xrefs
        ),
    )
    rx_per_vo = collections.Counter(vo for vo, _, x in xrefs if x.startswith("RXCUI:"))
    vo_per_rx = collections.Counter(x for _, _, x in xrefs if x.startswith("RXCUI:"))
    print(
        f"\nRxNorm ids per VO class: {sorted(set(rx_per_vo.values()))}; "
        f"VO classes per RxNorm id: {sorted(set(vo_per_rx.values()))}"
    )

    leaders = collections.defaultdict(set)
    for vo, _, x in xrefs:
        if normalized.get(x):
            leaders[vo].add(normalized[x]["id"]["identifier"])
    print(
        f"VO classes joining an existing clique: {len(leaders)}; "
        f"spanning more than one clique: {sum(len(v) > 1 for v in leaders.values())}"
    )
    write_summary(OUT_DIR / "vo-classes-summary.json", version, classes, set(leaders))

    biolink_version = get_config()["biolink_version"]
    toolkit = get_biolink_model_toolkit(biolink_version)
    registering = [
        n
        for n in toolkit.get_all_classes()
        if (e := toolkit.get_element(n)) is not None and e.id_prefixes and "VO" in e.id_prefixes
    ]
    print(
        f"\nBiolink {biolink_version}: VO expands to {get_biolink_prefix_map().expand('VO:0000001')}; "
        f"classes listing VO in id_prefixes: {registering}"
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
