"""List the identifiers in a finished build whose only cross-references are to chemical roles.

Chemical role owns its ChEBI, MeSH and UMLS ids outright, so every other pipeline skips a concord pair naming one. An
identifier that is in no ids file, and in no pair but those, then stops normalizing unless chemical role keeps the pair
(chemical_role.build_chebi_relationships()) or has the identifier in its ids files. The completeness reports can't show it, since
they start from the ids files.

Reads a build's duckdb/Concord.parquet and duckdb/Identifier.parquet, and chemical role's ids files, from this checkout
or a build. A pair that chemical role's own concords have counts as kept, so for a build with a ChemicalRole compendium
an empty list is the good answer, and anything listed needs a decision. A few seconds:

    uv run python docs/sources/CHEBI/scripts/find_ids_linked_only_to_roles.py \
        --duckdb-dir babel_outputs/duckdb --role-ids-dir babel_outputs/intermediate/chemical_role/ids

Over 2026jul22, which has no ChemicalRole compendium, with the role ids of ChEBI on 2026-12-21, MeSH 2026 and UMLS
2026AA: ten KEGG.COMPOUND ids on eight roles, MESH:D000078622 "Nutrients" and MESH:D019587 "Dietary Supplements".
"""

import argparse
from pathlib import Path

import duckdb

# Each step is a table, so that the two full scans of Concord.parquet filter on a small one: as a single query over
# every pair in both directions, this took over 100 seconds on 2026jul22 rather than a few.
STEPS = (
    """CREATE TEMP TABLE roles AS SELECT DISTINCT curie
       FROM read_csv($role_ids, delim='\t', header=false, columns={'curie': 'VARCHAR', 'biolink_type': 'VARCHAR'})""",
    # Pairs of a role and an identifier that isn't one.
    """CREATE TEMP TABLE role_pairs AS
       SELECT filename, if(subj_is_role, obj, subj) AS curie, if(subj_is_role, subj, obj) AS partner
       FROM (SELECT filename, subj, obj, subj IN (FROM roles) AS subj_is_role, obj IN (FROM roles) AS obj_is_role
             FROM read_parquet($concord) WHERE subj IN (FROM roles) OR obj IN (FROM roles))
       WHERE subj_is_role <> obj_is_role""",
    "CREATE TEMP TABLE candidates AS SELECT DISTINCT curie FROM role_pairs",
    # Kept: a pair that names no role has it, or an ids file does, or chemical role's own concords do.
    """CREATE TEMP TABLE kept AS
       SELECT subj AS curie FROM read_parquet($concord)
       WHERE subj IN (FROM candidates) AND obj NOT IN (FROM roles)
       UNION SELECT obj FROM read_parquet($concord) WHERE obj IN (FROM candidates) AND subj NOT IN (FROM roles)
       UNION SELECT curie FROM read_parquet($identifier) WHERE curie IN (FROM candidates)
       UNION SELECT curie FROM role_pairs WHERE filename LIKE '%/chemical_role/concords/%'""",
)
RESULT = """
SELECT curie, string_agg(DISTINCT partner, ' ' ORDER BY partner), string_agg(DISTINCT filename, ' ' ORDER BY filename)
FROM role_pairs WHERE curie NOT IN (FROM kept) GROUP BY curie ORDER BY curie
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--duckdb-dir", type=Path, required=True, help="a build's duckdb/ directory")
    parser.add_argument("--role-ids-dir", type=Path, required=True, help="intermediate/chemical_role/ids")
    args = parser.parse_args()

    params = {
        "role_ids": [str(args.role_ids_dir / prefix) for prefix in ("CHEBI", "MESH", "UMLS")],
        "concord": str(args.duckdb_dir / "Concord.parquet"),
        "identifier": str(args.duckdb_dir / "Identifier.parquet"),
    }
    con = duckdb.connect()
    for step in STEPS:
        # DuckDB refuses a parameter that the statement doesn't use.
        con.execute(step, {name: value for name, value in params.items() if f"${name}" in step})
    rows = con.execute(RESULT).fetchall()
    print("curie\troles\tconcords")
    for row in rows:
        print("\t".join(row))
    print(f"{len(rows)} identifiers are linked only to chemical roles and kept by no pipeline")


if __name__ == "__main__":
    main()
