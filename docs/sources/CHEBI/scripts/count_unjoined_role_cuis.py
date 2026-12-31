"""Count the UMLS CUIs that name a chemical role but stay in a clique apart from it.

Two groups:

- Entry-term CUIs: chemical role's CUIs whose MeSH atoms are all entry terms. Babel concords a CUI to a descriptor only
  through its main heading (umls.MESH_CONCORD_TTYS), so each of these is a clique of its own.
- MED-RT synonyms: CUIs that MED-RT (in MRREL.RRF) calls a synonym of a chemical role CUI. Babel reads no MED-RT.

chemical_role_unique_prefixes in config.yaml allows one UMLS CUI per role clique, so joining either group means changing
that as well as adding a concord.

Inputs are a UMLS download (MRCONSO.RRF and MRREL.RRF) and the intermediate/ directory of a build that has chemical
role's ids/UMLS and the other pipelines' (rule chemical_role_umls_ids and the other *_umls_ids rules). Under a minute:

    uv run python docs/sources/CHEBI/scripts/count_unjoined_role_cuis.py \
        --umls-dir babel_downloads/UMLS --intermediate-dir babel_outputs/intermediate --output-dir data/unjoined-role-cuis

--output-dir gets entry_term_cuis.tsv and medrt_synonyms.tsv, which list every CUI counted.
"""

import argparse
from pathlib import Path

import duckdb

from src.datahandlers.umls import MESH_CONCORD_TTYS
from src.util import ensure_parent_dir

ROLE_PIPELINE = "chemical_role"


def rrf(path, columns):
    """SQL reading an RRF file's columns by position ({name: 1-based index}).

    Each line is read whole and split here, because RRF has no quoting and DuckDB would otherwise look for some.
    """
    fields = ", ".join(f"split_part(line, '|', {index}) AS {name}" for name, index in columns.items())
    return (
        f"(SELECT {fields} FROM read_csv('{path}', columns={{'line': 'VARCHAR'}}, delim='\x01', quote='', escape='', "
        "header=false, auto_detect=false, max_line_size=10000000))"
    )


def write_tsv(path, header, rows):
    ensure_parent_dir(path)
    with open(path, "w") as outf:
        for row in [header, *rows]:
            outf.write("\t".join(row) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--umls-dir", type=Path, required=True)
    parser.add_argument("--intermediate-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    con.execute(
        """CREATE TEMP TABLE ids AS
           SELECT split_part(curie, ':', 2) AS cui, split_part(filename, '/', -3) AS pipeline
           FROM read_csv($paths, delim='\t', header=false, filename=true,
                         columns={'curie': 'VARCHAR', 'biolink_type': 'VARCHAR'})""",
        {"paths": [str(path) for path in args.intermediate_dir.glob("*/ids/UMLS")]},
    )
    con.execute(f"CREATE TEMP TABLE roles AS SELECT DISTINCT cui FROM ids WHERE pipeline = '{ROLE_PIPELINE}'")
    con.execute(
        "CREATE TEMP TABLE synonyms AS SELECT DISTINCT cui1 AS role, cui2 AS cui FROM "
        + rrf(args.umls_dir / "MRREL.RRF", {"cui1": 1, "rel": 4, "cui2": 5, "sab": 11})
        + " WHERE sab = 'MED-RT' AND rel = 'SY' AND cui1 IN (FROM roles) AND cui2 NOT IN (FROM roles)"
    )
    con.execute(
        "CREATE TEMP TABLE atoms AS SELECT * FROM "
        + rrf(args.umls_dir / "MRCONSO.RRF", {"cui": 1, "lat": 2, "ts": 3, "sab": 12, "tty": 13, "code": 14, "str": 15})
        + " WHERE cui IN (FROM roles) OR cui IN (SELECT cui FROM synonyms)"
    )
    # A CUI's name: the first of its preferred English strings.
    con.execute(
        "CREATE TEMP TABLE names AS SELECT cui, min(str) AS name FROM atoms WHERE lat = 'ENG' AND ts = 'P' GROUP BY cui"
    )

    entry_terms = con.execute(
        """SELECT cui, any_value(name), string_agg(DISTINCT 'MESH:' || code, ' ' ORDER BY 'MESH:' || code)
           FROM atoms JOIN names USING (cui)
           WHERE sab = 'MSH' AND cui IN (FROM roles)
           GROUP BY cui HAVING NOT bool_or(list_contains($ttys, tty)) ORDER BY cui""",
        {"ttys": sorted(MESH_CONCORD_TTYS)},
    ).fetchall()
    synonyms = con.execute(
        """SELECT s.role, r.name, s.cui, n.name,
                  coalesce((SELECT string_agg(DISTINCT pipeline, ' ') FROM ids WHERE ids.cui = s.cui), '')
           FROM synonyms s JOIN names r ON r.cui = s.role JOIN names n ON n.cui = s.cui ORDER BY s.role, s.cui"""
    ).fetchall()

    write_tsv(args.output_dir / "entry_term_cuis.tsv", ("cui", "name", "mesh_descriptors"), entry_terms)
    write_tsv(args.output_dir / "medrt_synonyms.tsv", ("role", "role_name", "cui", "name", "pipelines"), synonyms)
    partners = [row[0] for row in synonyms]
    print(f"Chemical role CUIs: {con.execute('SELECT count(*) FROM roles').fetchone()[0]}")
    print(f"  linked to their descriptor only by an entry term: {len(entry_terms)}")
    print(f"MED-RT synonyms of a role that aren't roles themselves: {len({row[2] for row in synonyms})}")
    print(f"  in no pipeline's ids/UMLS: {len({row[2] for row in synonyms if not row[4]})}")
    print(f"  roles with more than one: {len({role for role in partners if partners.count(role) > 1})}")


if __name__ == "__main__":
    main()
