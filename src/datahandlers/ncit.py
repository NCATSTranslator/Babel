from src.babel_utils import pull_via_urllib
from src.ubergraph import UberGraph
from src.util import get_logger

logger = get_logger(__name__)


def write_ncit_descendant_codes(roots, outfile):
    """Write every NCIt CURIE that is-a descendant of any root in ``roots``, one per line.

    Used to enumerate the NCIt "Food"/"Seed" subtrees (and the never-food subtrees) so the DrugBank
    food-and-extract retype can recognise foods by their UNII's NCIt class (issue #828). Queries
    UberGraph, so the rule that calls it should carry ``retries``.
    """
    ug = UberGraph()
    codes = set()
    for root in roots:
        for row in ug.get_subclasses_of(root):
            codes.add(row["descendent"])
    logger.info(f"Found {len(codes)} NCIt descendants of {roots}")
    with open(outfile, "w") as outf:
        for code in sorted(codes):
            outf.write(f"{code}\n")


def read_ncit_code_set(codes_file):
    """Return the set of NCIt CURIEs in a one-CURIE-per-line file (see write_ncit_descendant_codes)."""
    with open(codes_file) as inf:
        return {line.strip() for line in inf if line.strip()}


def pull_ncit():
    # Currently, just pull a mapping we need.
    pull_via_urllib(
        "https://evs.nci.nih.gov/ftp1/NCI_Thesaurus/Mappings/",
        "NCIt-SwissProt_Mapping.txt",
        subpath="NCIT",
        decompress=False,
    )


# NCIt classes are served by UberGraph under this IRI prefix; get_ncit_curie_from_iri() checks for it.
NCIT_IRI_PREFIX = "http://purl.obolibrary.org/obo/NCIT_"

# The columns fetch_meddra_maps() writes, in order. One row per distinct NCIt `P375 Maps_To` axiom whose target
# terminology is MedDRA.
MEDDRA_MAP_COLUMNS = [
    "ncit",  # NCIT CURIE of the mapped class.
    "ncit_label",  # Its rdfs:label, e.g. "Hypertension, CTCAE".
    "relationship",  # P393 Relationship_to_Target: "Has Synonym", "Narrower Than", "Broader Than", "Related To".
    "meddra_term_type",  # P394 Target_Term_Type: LLT or PT.
    "meddra_code",  # P395 Target_Code, a bare MedDRA code such as 10020772.
    "meddra_name",  # The axiom's annotated target: MedDRA's name for the code.
    "meddra_version",  # P397 Target_Terminology_Version, e.g. 20.1 or 28.0.
]


def get_ncit_curie_from_iri(iri):
    """Return the NCIT CURIE for an UberGraph NCIt class IRI, raising ValueError on anything else."""
    if not iri.startswith(NCIT_IRI_PREFIX):
        raise ValueError(f"Expected an NCIt IRI starting with {NCIT_IRI_PREFIX}, got {iri!r}")
    return f"NCIT:{iri[len(NCIT_IRI_PREFIX) :]}"


def fetch_meddra_maps(outfile):
    """Write every NCIt `P375 Maps_To` axiom that targets MedDRA, as the tab-separated MEDDRA_MAP_COLUMNS.

    NCIt records its MedDRA mappings as annotations on a `P375 Maps_To` axiom: the axiom's target is the MedDRA name,
    and P393-P397 carry the relationship, term type, code and MedDRA version. UberGraph keeps those axioms, so one
    query fetches them all (~5,800 rows). Nothing is filtered here: build_ctcae_meddra_concord() in
    src/createcompendia/diseasephenotype.py decides which rows are equivalences.

    The endpoint types these literals as xsd:string, so the MedDRA test compares STR() rather than a plain literal,
    which would match nothing. Queries UberGraph, so the rule that calls it should carry ``retries``.
    """
    query = """
    prefix owl: <http://www.w3.org/2002/07/owl#>
    prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    prefix NCIT: <http://purl.obolibrary.org/obo/NCIT_>
    select distinct ?ncit ?ncit_label ?relationship ?meddra_term_type ?meddra_code ?meddra_name ?meddra_version
    from <http://reasoner.renci.org/ontology>
    where {
      ?axiom owl:annotatedProperty NCIT:P375 ;
             owl:annotatedSource ?ncit ;
             owl:annotatedTarget ?meddra_name ;
             NCIT:P396 ?terminology ;
             NCIT:P393 ?relationship ;
             NCIT:P395 ?meddra_code .
      FILTER(STR(?terminology) = "MedDRA")
      OPTIONAL { ?axiom NCIT:P394 ?meddra_term_type }
      OPTIONAL { ?axiom NCIT:P397 ?meddra_version }
      ?ncit rdfs:label ?ncit_label .
    }
    """
    rows = UberGraph().triplestore.query_template(template_text=query, outputs=MEDDRA_MAP_COLUMNS)
    if not rows:
        raise RuntimeError("UberGraph returned no NCIt MedDRA maps; the query or the endpoint has changed.")
    records = set()
    for row in rows:
        row["ncit"] = get_ncit_curie_from_iri(row["ncit"])
        values = [(row[column] or "").strip() for column in MEDDRA_MAP_COLUMNS]
        for column, value in zip(MEDDRA_MAP_COLUMNS, values):
            if "\t" in value or "\n" in value:
                raise ValueError(f"NCIt MedDRA map {row['ncit']} has a tab or newline in {column}: {value!r}")
        records.add(tuple(values))
    logger.info("Fetched %d NCIt MedDRA map rows for %d NCIt classes", len(records), len({r[0] for r in records}))
    with open(outfile, "w") as outf:
        outf.write("\t".join(MEDDRA_MAP_COLUMNS) + "\n")
        for record in sorted(records):
            outf.write("\t".join(record) + "\n")


def read_meddra_maps(infile):
    """Read the file fetch_meddra_maps() writes, as one dict per row keyed by MEDDRA_MAP_COLUMNS."""
    with open(infile) as inf:
        header = inf.readline().rstrip("\n").split("\t")
        if header != MEDDRA_MAP_COLUMNS:
            raise ValueError(f"{infile}: expected header {MEDDRA_MAP_COLUMNS}, got {header}")
        rows = []
        for line_number, line in enumerate(inf, start=2):
            values = line.rstrip("\n").split("\t")
            if len(values) != len(MEDDRA_MAP_COLUMNS):
                raise ValueError(f"{infile}:{line_number}: expected {len(MEDDRA_MAP_COLUMNS)} columns: {line!r}")
            rows.append(dict(zip(MEDDRA_MAP_COLUMNS, values)))
    return rows
