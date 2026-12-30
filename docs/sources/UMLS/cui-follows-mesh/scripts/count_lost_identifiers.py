"""Count the identifiers of a published build that CUI ownership would leave in no compendium.

"A CUI follows its MeSH descriptor" moves a CUI out of the pipeline that had it by semantic type. Whatever only that CUI
linked there leaves with it: ``protein/concords/UMLS`` no longer names the CUI's MeSH descriptor or DrugBank record, nor
``protein/concords/NCIT_UMLS`` its NCIt concept. Such an identifier is lost unless the CUI's new pipeline also has it and
writes it. ``replay_mesh_ownership.py`` counts CUIs, each of which lands somewhere; this counts what they leave behind.

An identifier is reported if the build's compendia hold it, a concord pair joining it to a CUI another pipeline now owns
was dropped, and nothing keeps it:

- **Kept by a pipeline** if one of its ids files, or a concord pair that isn't dropped, names it. Chemicals' and
  protein's UMLS concords are rebuilt from the ``ids/UMLS`` files this checkout writes, protein's ``NCIT_UMLS`` too.
- **Dropped on output** all the same if it is in chemicals and its clique there is of a class that neither Biolink nor
  ``config.yaml: chemical_extra_prefixes_by_biolink_class`` keeps its prefix for. In practice that is
  ``biolink:Polypeptide`` (#1015, #1292). The cliques are glommed and typed by the pipeline's own functions, over a
  slice of the concords (``../../umls-unii/scripts/replay_neighbourhoods.py``).

Two limits. Other pipelines' output classes are taken to keep what they are given, so an identifier one of them drops
isn't counted. And leftover UMLS isn't modelled, so a MedDRA code that would follow its CUI there is counted as lost.
NCIt's share is #1496's subject; ``list_stranded_ncit.py`` (#1160) lists it.

Inputs are those of ``replay_neighbourhoods.py`` but for the ChEBI SDF. About a minute:

    uv run python docs/sources/UMLS/cui-follows-mesh/scripts/count_lost_identifiers.py \\
        --ids-dir data/duplicate-curies/ids --duckdb-dir data/2026jul22/duckdb \\
        --output docs/sources/UMLS/cui-follows-mesh/2026jul22-lost-identifiers.md --full-tsv data/lost-identifiers.tsv
"""

import argparse
import glob
import os
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "umls-unii", "scripts")))

import replay_mesh_ownership as mesh_replay  # noqa: E402
from replay_neighbourhoods import (  # noqa: E402
    fill,
    md_escape,
    md_table,
    pairs_near,
    read_types,
    replay,
    slice_holding_whole_cliques,
    type_of_each,
    write_fresh_concords,
)
from replay_umls_unii import build_concord  # noqa: E402

from src.createcompendia import chemicals, protein  # noqa: E402
from src.datahandlers import umls  # noqa: E402
from src.util import Text, get_biolink_model_toolkit, get_config  # noqa: E402
from src.utils.extra_prefixes import extra_prefixes_from_config  # noqa: E402

# The concords this script rebuilds, so the build's own copies are ignored.
REBUILT = [("chemicals", "UMLS"), ("chemicals", "UMLS_UNII"), ("protein", "UMLS"), ("protein", "NCIT_UMLS")]
# Compendia whose Edge files repeat other compendia's cliques, or can hold none of these identifiers.
NOT_COMPENDIA = ("DrugChemical", "GeneProtein", "Publication")
EXAMPLES = 12


def load_rows(con, args, tmpdir, chemical_concords, owners):
    """Create ``owner`` (CUI, owning pipeline) and ``pair`` (every concord pair naming a CUI, rebuilt or the build's)."""
    con.execute("CREATE TABLE owner(curie VARCHAR, pipeline VARCHAR)")
    con.execute("INSERT INTO owner SELECT unnest(?), unnest(?)", [list(owners), list(owners.values())])
    con.execute(
        """CREATE TABLE pair AS SELECT regexp_extract(filename, 'intermediate/([^/]+)/concords/', 1) AS pipeline,
            regexp_extract(filename, '[^/]+$') AS name, subj, obj, false AS rebuilt
        FROM read_parquet(?) WHERE filename LIKE '%/concords/%' AND (subj LIKE 'UMLS:%' OR obj LIKE 'UMLS:%')""",
        [os.path.join(args.duckdb_dir, "Concord.parquet")],
    )
    con.execute(
        """INSERT INTO pair SELECT 'chemicals', regexp_extract(filename, '[^/]+$'), subj, obj, true
        FROM read_parquet(?)""",
        [chemical_concords],
    )
    protein_ids = mesh_replay.run_writer("protein", args.umls_dir, tmpdir, os.path.join(tmpdir, "ownership.tsv"))
    mrconso = os.path.join(args.umls_dir, "MRCONSO.RRF")
    writers = {"UMLS": protein.build_umls_relationships, "NCIT_UMLS": protein.build_umls_ncit_relationships}
    paths = {name: os.path.join(tmpdir, f"protein-{name}") for name in writers}
    with ProcessPoolExecutor(max_workers=2) as pool:  # Each is a pass over MRCONSO.
        for job in [pool.submit(writers[n], mrconso, protein_ids, paths[n], paths[n] + ".yaml") for n in writers]:
            job.result()
    for name, path in paths.items():
        con.execute(
            f"""INSERT INTO pair SELECT 'protein', '{name}', subj, obj, true FROM read_csv(?,
            columns = {{'subj': 'VARCHAR', 'pred': 'VARCHAR', 'obj': 'VARCHAR'}}, delim = '\t', header = false)""",
            [path],
        )


def main():
    cfg = get_config()
    downloads = cfg["download_directory"]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--umls-dir", default=os.path.join(downloads, "UMLS"))
    parser.add_argument("--unii-records", default=os.path.join(downloads, "UNII", "Latest_UNII_Records.txt"))
    parser.add_argument(
        "--ids-dir", required=True, help="Directory with <pipeline>/{MESH,UMLS,DRUGBANK,UNII} ids files"
    )
    parser.add_argument("--duckdb-dir", required=True, help="The build's duckdb directory")
    parser.add_argument("--build", default="2026jul22")
    parser.add_argument("--output", required=True, help="Markdown report to write")
    parser.add_argument("--full-tsv", help="Also write every lost identifier here")
    args = parser.parse_args()
    concord_parquet = os.path.join(args.duckdb_dir, "Concord.parquet")
    identifiers = os.path.join(args.duckdb_dir, "Identifier.parquet")

    toolkit = get_biolink_model_toolkit(cfg["biolink_version"])
    extra = extra_prefixes_from_config("chemical_extra_prefixes_by_biolink_class")
    kept_prefixes = {
        c: set(toolkit.get_element(c).id_prefixes) | set(extra(c))
        for c in (f"biolink:{name.removesuffix('.txt')}" for name in cfg["chemical_outputs"])
    }

    con = duckdb.connect()
    with tempfile.TemporaryDirectory() as tmpdir:
        _, pairs, umls_ids, ownership = build_concord(args.umls_dir, args.unii_records, args.ids_dir, tmpdir)
        owners = {cui: owner for cui, (owner, _, _) in umls.read_mesh_ownership(ownership).items()}
        fresh = write_fresh_concords(tmpdir, args.umls_dir, umls_ids, pairs)
        load_rows(con, args, tmpdir, fresh, owners)

        # Pairs that are no longer applied: a concord built from ids/UMLS has lost the CUI, and any other is skipped.
        rebuilt = " OR ".join(f"(pair.pipeline = '{p}' AND pair.name = '{n}')" for p, n in REBUILT)
        con.execute(
            f"""CREATE TABLE applied AS SELECT pair.*,
                pair.rebuilt OR (NOT ({rebuilt}) AND coalesce(s.pipeline, pair.pipeline) = pair.pipeline
                            AND coalesce(o.pipeline, pair.pipeline) = pair.pipeline) AS kept
            FROM pair LEFT JOIN owner s ON s.curie = subj LEFT JOIN owner o ON o.curie = obj"""
        )
        con.execute(
            """CREATE TABLE candidate AS
            WITH dropped AS (SELECT * FROM applied WHERE NOT kept),
            side AS (SELECT subj AS cui, obj AS curie, pipeline, name FROM dropped
                     UNION ALL SELECT obj, subj, pipeline, name FROM dropped)
            SELECT side.curie, min(side.cui) AS cui, min(side.pipeline || '/' || side.name) AS concord,
                   min(owner.pipeline) AS owner
            FROM side JOIN owner ON owner.curie = side.cui AND owner.pipeline <> side.pipeline
            WHERE side.curie NOT LIKE 'UMLS:%' GROUP BY 1"""
        )
        # The build's other concords can keep an identifier through pairs with no CUI in them.
        con.execute(
            """CREATE TABLE still AS
            SELECT curie, regexp_extract(filename, 'intermediate/([^/]+)/ids/', 1) AS pipeline
                  FROM read_parquet(?) WHERE curie IN (SELECT curie FROM candidate) AND filename LIKE '%/ids/%'
            UNION SELECT subj, pipeline FROM applied WHERE kept AND subj IN (SELECT curie FROM candidate)
            UNION SELECT obj, pipeline FROM applied WHERE kept AND obj IN (SELECT curie FROM candidate)
            UNION SELECT unnest([subj, obj]), regexp_extract(filename, 'intermediate/([^/]+)/concords/', 1)
                  FROM read_parquet(?) WHERE filename LIKE '%/concords/%' AND subj NOT LIKE 'UMLS:%' AND obj NOT LIKE 'UMLS:%'
                    AND (subj IN (SELECT curie FROM candidate) OR obj IN (SELECT curie FROM candidate))""",
            [identifiers, concord_parquet],
        )
        edge_files = [
            f
            for f in glob.glob(os.path.join(args.duckdb_dir, "parquet", "filename=*", "Edge.parquet"))
            if not any(f"filename={name}" in f for name in NOT_COMPENDIA)
        ]
        now = defaultdict(set)
        for curie, compendium in con.execute(
            """SELECT DISTINCT curie, regexp_extract(filename, 'filename=([^/]+)/', 1)
            FROM read_parquet(?, filename = true, union_by_name = true) WHERE curie IN (SELECT curie FROM candidate)""",
            [edge_files],
        ).fetchall():
            now[curie].add(compendium)
        pipelines = defaultdict(set)
        for curie, pipeline in con.execute("SELECT curie, pipeline FROM still").fetchall():
            pipelines[curie].add(pipeline)

        # Only an identifier that chemicals alone has can be lost to a Polypeptide clique; glom the cliques around those.
        candidates = con.execute("SELECT curie, cui FROM candidate ORDER BY curie").fetchall()
        in_question = [pair for pair in candidates if pair[0] in now and pipelines[pair[0]] == {"chemicals"}]
        dropping = [
            c for c, prefixes in kept_prefixes.items() if {Text.get_prefix(x) for x, _ in in_question} - prefixes
        ]
        near = pairs_near([concord_parquet, fresh], identifiers, dropping, in_question)
        con_slice = slice_holding_whole_cliques(
            [concord_parquet, fresh],
            {curie for pair in near for curie in pair},
            umls.read_cuis_owned_elsewhere(ownership, "chemicals"),
        )
        cliques = replay(con_slice, frozenset(), chemicals.CHEMICAL_BAD_XREFS)
        chemical_type = type_of_each(cliques, *read_types(identifiers, set(cliques), umls_ids))

    lost, outcomes = [], Counter()
    for curie, cui, concord, owner in con.execute("SELECT * FROM candidate ORDER BY curie").fetchall():
        if curie not in now:
            continue
        prefix = Text.get_prefix(curie)
        reason = None
        if not pipelines[curie]:
            reason = "no pipeline has it"
        elif pipelines[curie] == {"chemicals"}:
            clique_type = chemical_type.get(curie)
            if clique_type and prefix not in kept_prefixes[clique_type]:
                reason = f"in a {clique_type} clique"
        outcomes[prefix, reason] += 1
        if reason:
            lost.append((curie, cui, concord, owner, ",".join(sorted(now[curie])), reason))

    moved = {row[1] for row in lost}
    with open(os.path.join(args.umls_dir, "labels")) as inf:
        name_of = dict(line.rstrip("\n").split("\t")[:2] for line in inf if line.partition("\t")[0] in moved)
    out = [f"# Identifiers CUI ownership would leave out of a build like {args.build}", ""]
    out.append(
        fill(
            "Generated by `docs/sources/UMLS/cui-follows-mesh/scripts/count_lost_identifiers.py` (see its docstring). "
            f"Of the identifiers in a {args.build} compendium that a concord joined to a CUI another pipeline now owns, "
            f"{sum(outcomes.values()):,} in all, {len(lost):,} would be in no compendium."
        )
    )
    reasons = sorted({reason for _, reason in outcomes if reason})
    out += [
        "",
        md_table(
            ["Prefix", "Joined to a CUI that moves", "Kept", *(f"Lost: {reason}" for reason in reasons)],
            [
                [p, f"{sum(n for (q, _), n in outcomes.items() if q == p):,}", f"{outcomes[p, None]:,}"]
                + [f"{outcomes[p, reason]:,}" for reason in reasons]
                for p in sorted({p for p, _ in outcomes})
            ],
        ),
    ]
    for reason in reasons:
        rows = [row for row in lost if row[5] == reason]
        step = max(1, len(rows) // EXAMPLES)
        out += [
            "",
            f"## Lost: {reason}",
            "",
            f"{EXAMPLES} spread across the {len(rows):,}:" if len(rows) > EXAMPLES else "",
        ]
        out += [
            "",
            md_table(
                ["Identifier", "CUI", "CUI's name", "Concord pair dropped from", "CUI's owner", f"In {args.build}"],
                [
                    [f"`{c}`", f"`{cui}`", md_escape(name_of.get(cui)), f"`{concord}`", owner, compendia]
                    for c, cui, concord, owner, compendia, _ in rows[::step][:EXAMPLES]
                ],
            ),
        ]
    with open(args.output, "w") as outf:
        outf.write("\n".join(out) + "\n")
    if args.full_tsv:
        with open(args.full_tsv, "w") as outf:
            outf.write("curie\tcui\tcui_name\tconcord\towner\tcompendia\treason\n")
            for row in lost:
                outf.write("\t".join([*row[:2], name_of.get(row[1], ""), *row[2:]]) + "\n")
    print(f"Wrote {args.output}")  # noqa: T201


if __name__ == "__main__":
    main()
