# The DuckDB exporter can be used to export particular intermediate files into the
# in-process database engine DuckDB (https://duckdb.org) for future querying.
import os.path
import stat
import tempfile
from pathlib import Path

import duckdb

from src.model.intermediates import METADATA_DIRECTORY_FILENAME, metadata_subject_filename
from src.util import ensure_parent_dir, get_logger
from src.utils.duckdb_setup import connect_duckdb, log_duckdb_settings_on_error

logger = get_logger(__name__)


# Some configuration items for controlling loads.
MIN_FILE_SIZE_FOR_SPLITTING_LOAD = 44_000_000_000
CHUNK_LINE_SIZE = 60_000_000


def _prepare_duckdb_output(duckdb_filename):
    """Refuse to clobber an existing DuckDB file and ensure its parent directory exists.

    Shared by every exporter that writes a fresh DuckDB scratch file before emitting Parquet.
    """
    if os.path.exists(duckdb_filename):
        raise RuntimeError(f"Will not overwrite existing file {duckdb_filename}")
    ensure_parent_dir(duckdb_filename)


def _write_sorted_parquet(db, table, sort_column, parquet_filename):
    """Write ``table`` to a Parquet file sorted by ``sort_column``, the column it is looked up by.

    Parquet records each row group's minimum and maximum for every column, and DuckDB skips a row group whose range
    can't hold the value a query asks for. Most compendia are ordered by each clique's smallest CURIE, which scatters the
    clique's other CURIEs (a ``PUBCHEM.COMPOUND:`` CURIE lands wherever its clique's InChIKey sorts), so most ranges
    are wide and a lookup of one CURIE reads much of the file. Sorted, it reads one or two row groups, which is what
    makes querying a published build over HTTP practical (#1374). docs/parquet-sort-order/ measures the difference.

    The cost is that listing a clique's identifiers from Edge.parquet by ``clique_leader`` gets slower: its rows are no
    longer next to each other. A file can be sorted only one way, and "which clique is this CURIE in?" is the question
    Edge.parquet is mainly for.

    The sort happens here, on the way out, rather than when the table is filled, so the Edge and Clique tables in the
    .duckdb file keep the compendium's order. Apart from the leader, Edge's row order is the only place these exports
    record which of a clique's identifiers the Biolink Model prefers. (Node's rows are in no useful order there: the
    join that unpacks the identifiers shuffles them.) Sorting the tables would also gain little with DuckDB 1.5.6,
    which keeps only the first 8 bytes of a string's minimum and maximum in its own format, so it can't tell one
    ``PUBCHEM.COMPOUND:`` CURIE from another. DuckDB 2.0 may well do better there, but the order would still be lost.

    The other exports are left unsorted on purpose:

    - Conflation: row order is the only record of the order of a conflation's members.
    - Concord: it is looked up by ``subj`` or ``obj``, and a sort can serve only one of them.
    - Identifier: most ids files hold one prefix each, so a lookup can already skip most of the row groups.
    - Synonyms: it is looked up by ``label_lc`` or by ``clique_leader``, and it is streamed to Parquet to keep its
      memory down, which a sort would undo.

    :param db: The DuckDB connection holding the table.
    :param table: The table to write.
    :param sort_column: The column to sort by.
    :param parquet_filename: The Parquet file to write.
    """
    db.sql(f"SELECT * FROM {table} ORDER BY {sort_column}").write_parquet(parquet_filename)


def export_compendia_to_parquet(
    compendium_filename, clique_parquet_filename, edge_parquet_filename, duckdb_filename, memory_limit_mb=None
):
    """
    Export a compendium to a Parquet file via a DuckDB.

    :param compendium_filename: The compendium filename to read.
    :param clique_parquet_filename: The filename for the Clique.parquet file.
    :param edge_parquet_filename: The filename for the Edge.parquet file.
    :param duckdb_filename: The DuckDB filename to write.
    :param memory_limit_mb: DuckDB memory limit in MB, beyond which the sorts spill to disk. When set, overrides
        DuckDB's default (most of the system's RAM), which can exceed the SLURM allocation on shared HPC nodes.

    Node.parquet and Edge.parquet are sorted by curie and Clique.parquet by clique_leader, while the Edge and Clique
    tables in the DuckDB file keep the compendium's order: see _write_sorted_parquet().

    The Node.parquet file is written alongside clique_parquet_filename (same directory); the
    Clique and Edge Parquet paths are passed explicitly so the Snakemake rule and this function
    agree on them and Snakemake can track them as declared outputs.
    """

    _prepare_duckdb_output(duckdb_filename)

    # Node.parquet is written alongside the Clique.parquet file and is also declared as a rule
    # output; the Clique and Edge paths arrive as explicit arguments.
    parquet_dir = os.path.dirname(clique_parquet_filename)
    ensure_parent_dir(clique_parquet_filename)
    ensure_parent_dir(edge_parquet_filename)
    node_parquet_filename = os.path.join(parquet_dir, "Node.parquet")

    duckdb_config = {}
    if memory_limit_mb is not None:
        duckdb_config["memory_limit"] = f"{memory_limit_mb}MB"

    compendium_basename = os.path.basename(compendium_filename)
    with connect_duckdb(duckdb_filename, duckdb_config=duckdb_config) as db:
        # Step 1. Create a Nodes table with all the nodes from compendium_filename.
        db.sql(
            """CREATE TABLE Node (curie STRING, curie_prefix STRING, label STRING, label_lc STRING, description STRING[], taxa STRING[])"""
        )

        compendium_filesize = os.path.getsize(compendium_filename)
        if compendium_filesize < MIN_FILE_SIZE_FOR_SPLITTING_LOAD:
            # This seems to be around the threshold where 500G is inadequate on Hatteras. So let's try splitting it.
            logger.info(
                f"Loading {compendium_filename} into DuckDB (size {compendium_filesize}) in a single direct ingest."
            )
            with log_duckdb_settings_on_error(
                db, f"export_compendia_to_parquet: load Node table from {compendium_basename} (single ingest)"
            ):
                db.execute(
                    """INSERT INTO Node
                          WITH extracted AS (
                              SELECT json_extract_string(identifier_row.value, ['i', 'l', 'd', 't']) AS extracted_list
                              FROM read_json($1, format='newline_delimited') AS clique,
                                   json_each(clique.identifiers) AS identifier_row
                          )
                          SELECT
                              extracted_list[1] AS curie,
                              split_part(extracted_list[1], ':', 1) AS curie_prefix,
                              extracted_list[2] AS label,
                              LOWER(label) AS label_lc,
                              extracted_list[3] AS description,
                              extracted_list[4] AS taxa
                          FROM extracted""",
                    [compendium_filename],
                )
        else:
            logger.info(
                f"Loading {compendium_filename} into DuckDB (size {compendium_filesize}) in multiple chunks of {CHUNK_LINE_SIZE:,} lines:"
            )
            chunk_filenames = []
            lines_added = 0
            lines_added_file = 0
            output_file = None
            with open(compendium_filename, encoding="utf-8") as inf:
                for line in inf:
                    if output_file is None:
                        output_file = tempfile.NamedTemporaryFile(delete=False, mode="w", encoding="utf-8")
                        chunk_filenames.append(output_file.name)
                        logger.info(f" - Created chunk file {output_file.name}.")
                    output_file.write(line)
                    lines_added += 1
                    lines_added_file += 1
                    if lines_added % CHUNK_LINE_SIZE == 0:
                        logger.info(f" - Wrote {lines_added_file:,} lines into {output_file.name}.")
                        lines_added_file = 0
                        output_file.close()
                        output_file = None

            if output_file is not None:
                output_file.close()

            logger.info(f"Loaded {len(chunk_filenames)} containing {lines_added:,} lines into chunk files.")
            for chunk_filename in chunk_filenames:
                with log_duckdb_settings_on_error(
                    db,
                    f"export_compendia_to_parquet: load Node table from {compendium_basename} (chunk {chunk_filename})",
                ):
                    db.execute(
                        """INSERT INTO Node
                              WITH extracted AS (
                                  SELECT json_extract_string(identifier_row.value, ['i', 'l', 'd', 't']) AS extracted_list
                                  FROM read_json($1, format='newline_delimited') AS clique,
                                       json_each(clique.identifiers) AS identifier_row
                              )
                              SELECT
                                  extracted_list[1] AS curie,
                                  split_part(extracted_list[1], ':', 1) AS curie_prefix,
                                  extracted_list[2] AS label,
                                  LOWER(label) AS label_lc,
                                  extracted_list[3] AS description,
                                  extracted_list[4] AS taxa
                              FROM extracted""",
                        [chunk_filename],
                    )
                logger.info(f" - Loaded chunk file {chunk_filename} into DuckDB.")
                os.remove(chunk_filename)
                logger.info(f" - Deleted chunk file {chunk_filename}.")

            logger.info(f"Completed loading {compendium_filename} into DuckDB.")
            logger.info(f" - Line count: {lines_added:,}.")

            node_count = db.execute("SELECT COUNT(*) FROM Node").fetchone()[0]
            logger.info(f" - Identifier count: {node_count:,}.")

        with log_duckdb_settings_on_error(
            db, f"export_compendia_to_parquet: write Node Parquet for {compendium_basename}"
        ):
            _write_sorted_parquet(db, "Node", "curie", node_parquet_filename)

        # Step 2. Create a Cliques table with all the cliques from this file.
        db.sql("""CREATE TABLE Clique
                (clique_leader STRING, preferred_name STRING, clique_identifier_count INT, biolink_type STRING,
                information_content FLOAT, taxa STRING[])""")
        with log_duckdb_settings_on_error(
            db, f"export_compendia_to_parquet: build and write Clique table for {compendium_basename}"
        ):
            db.execute(
                """INSERT INTO Clique SELECT
                            json_extract_string(identifiers, '$[0].i') AS clique_leader,
                            preferred_name,
                            len(identifiers) AS clique_identifier_count,
                            type AS biolink_type,
                            ic AS information_content,
                            -- The clique's taxa: write_compendium() writes the union of its identifiers' taxa,
                            -- an empty list if none, so a question about a clique's taxa needs no Edge-Node join.
                            -- Extracted as strings rather than cast, because read_json infers the type from the first
                            -- records: if none of those has a taxon it is JSON[], and a cast to STRING[] would keep
                            -- each CURIE's JSON quotes.
                            json_extract_string(to_json(taxa), '$[*]') AS taxa
                        FROM read_json(?, format='newline_delimited')""",
                [compendium_filename],
            )
            _write_sorted_parquet(db, "Clique", "clique_leader", clique_parquet_filename)

        # Step 2. Create an Edge table with all the clique/CURIE relationships from this file.
        #
        # biolink_type is denormalized onto every edge here, where it is free: it is the same
        # top-level ``type`` field the Clique build above already reads, and each compendium record
        # carries it inline. Storing it per-edge lets the cross-compendium curie report group by
        # (curie_prefix, biolink_type) with a plain scan instead of joining the full Edge table
        # (~1.5B rows) against the Clique table (~200M rows) -- a large-vs-large join that OOM-killed
        # the report rule even on a largemem node.
        db.sql(
            """CREATE TABLE Edge (clique_leader STRING, curie STRING, conflation STRING,
                clique_leader_prefix STRING, curie_prefix STRING, biolink_type STRING)"""
        )
        with log_duckdb_settings_on_error(
            db, f"export_compendia_to_parquet: build and write Edge table for {compendium_basename}"
        ):
            db.execute(
                """INSERT INTO Edge
                    WITH unnested AS (
                        SELECT
                            json_extract_string(identifiers, '$[0].i') AS clique_leader,
                            UNNEST(json_extract_string(identifiers, '$[*].i')) AS curie,
                            'None' AS conflation,
                            type AS biolink_type
                        FROM read_json(?, format='newline_delimited')
                    )
                    SELECT
                        clique_leader,
                        curie,
                        conflation,
                        split_part(clique_leader, ':', 1) AS clique_leader_prefix,
                        split_part(curie, ':', 1) AS curie_prefix,
                        biolink_type
                    FROM unnested""",
                [compendium_filename],
            )
            _write_sorted_parquet(db, "Edge", "curie", edge_parquet_filename)


def export_conflation_to_parquet(conflation_filename, conflation_type, duckdb_filename, parquet_filename):
    """
    Export a conflation file to a Parquet file via DuckDB.

    The conflation file is NDJSON where each line is a JSON array of CURIEs; the first element
    is the conflation group leader.

    :param conflation_filename: The conflation file (NDJSON) to read.
    :param conflation_type: A string identifying the conflation type, e.g. 'GeneProtein'.
    :param duckdb_filename: A temporary DuckDB file to use during export.
    :param parquet_filename: The output Parquet file path.
    """
    _prepare_duckdb_output(duckdb_filename)
    ensure_parent_dir(parquet_filename)

    with connect_duckdb(duckdb_filename) as db:
        db.sql(
            "CREATE TABLE Conflation (conflation_type STRING, conflation_leader STRING, curie STRING, curie_prefix STRING)"
        )
        with log_duckdb_settings_on_error(
            db,
            f"export_conflation_to_parquet: build and write {conflation_type} Conflation from {os.path.basename(conflation_filename)}",
        ):
            db.execute(
                """INSERT INTO Conflation
                WITH raw AS (
                    SELECT column0 AS line_text
                    FROM read_csv(?, header=False, columns={'column0': 'VARCHAR'})
                    WHERE trim(column0) != ''
                ),
                unnested AS (
                    SELECT
                        ? AS conflation_type,
                        json_extract_string(line_text::JSON, '$[0]') AS conflation_leader,
                        UNNEST(json_extract_string(line_text::JSON, '$[*]')) AS curie
                    FROM raw
                )
                SELECT
                    conflation_type,
                    conflation_leader,
                    curie,
                    split_part(curie, ':', 1) AS curie_prefix
                FROM unnested""",
                [conflation_filename, conflation_type],
            )
            db.table("Conflation").write_parquet(parquet_filename)


def export_synonyms_to_parquet(synonyms_filename_gz, duckdb_filename, synonyms_parquet_filename, memory_limit_mb=None):
    """
    Export a synonyms file to a DuckDB directory.

    :param synonyms_filename_gz: The synonym file (gzipped JSONL) to export to Parquet.
    :param duckdb_filename: A DuckDB file to temporarily store data in.
    :param synonyms_parquet_filename: The Parquet file to store the synonyms in.
    :param memory_limit_mb: DuckDB memory limit in MB. When set, overrides DuckDB's default
        (75% of system RAM), which can exceed the SLURM allocation on shared HPC nodes.
    """

    _prepare_duckdb_output(duckdb_filename)

    duckdb_config = {}
    if memory_limit_mb is not None:
        duckdb_config["memory_limit"] = f"{memory_limit_mb}MB"

    with connect_duckdb(duckdb_filename, duckdb_config=duckdb_config) as db:
        synonyms_jsonl = db.read_json(synonyms_filename_gz, format="newline_delimited")

        # We can't execute the following query unless we have at least one row in the input data.
        result = db.execute("SELECT COUNT(*) AS row_count FROM synonyms_jsonl").fetchone()
        row_count = result[0]

        if row_count > 0:
            # Write directly to Parquet without an intermediate in-memory Synonym table.
            # INSERT INTO a table would materialise all unnested rows in RAM; .write_parquet()
            # streams row groups to disk so peak memory stays proportional to one row group.
            with log_duckdb_settings_on_error(
                db, f"export_synonyms_to_parquet: write Parquet from {os.path.basename(synonyms_filename_gz)}"
            ):
                db.sql("""
                    SELECT curie AS clique_leader, preferred_name,
                        LOWER(preferred_name) AS preferred_name_lc,
                        CONCAT('biolink:', json_extract_string(types, '$[0]')) AS biolink_type,
                        unnest(names) AS label, LOWER(label) AS label_lc
                    FROM synonyms_jsonl
                """).write_parquet(synonyms_parquet_filename)
        else:
            db.sql("""
                SELECT NULL::VARCHAR AS clique_leader, NULL::VARCHAR AS preferred_name,
                    NULL::VARCHAR AS preferred_name_lc, NULL::VARCHAR AS biolink_type,
                    NULL::VARCHAR AS label, NULL::VARCHAR AS label_lc
                WHERE FALSE
            """).write_parquet(synonyms_parquet_filename)

        synonyms_jsonl.close()


def _insert_metadata(db, path, subject_filename):
    """Insert one metadata sidecar file into the Metadata table, recording the subject it
    describes and the full path to that subject.

    For a `metadata-<subject>.yaml` sidecar, the subject path is the sibling file it describes; for
    a bare `metadata.yaml`, which describes its directory, the subject path is that directory.
    """
    logger.info(f"Loading metadata from {path} describing subject {subject_filename}")
    if path.name.lower() == METADATA_DIRECTORY_FILENAME:
        subject_file_path = path.parent
    else:
        subject_file_path = path.parent / subject_filename
    db.execute(
        "INSERT INTO Metadata VALUES (?, ?, ?, ?)",
        [str(path), subject_filename, str(subject_file_path), path.read_text(encoding="utf-8")],
    )


def _iter_loadable_files(root, kind):
    """Yield `(path, subject_filename)` for each non-empty file of the given `kind`
    ('concords' or 'ids') under `root`.

    Directories and empty files are skipped. `subject_filename` is the metadata subject for a
    metadata sidecar file (see `metadata_subject_filename()` in `src/model/intermediates.py`) and `None` for a data file the caller
    should bulk-load; the caller routes on it. The generator has no side effects so partial
    consumption can't silently drop metadata.
    """
    for path in root.glob(f"**/{kind}/**/*"):
        # One stat() serves both the directory and the empty-file checks.
        st = path.stat()
        if stat.S_ISDIR(st.st_mode):
            logger.info(f"Skipping directory {path}")
            continue
        if st.st_size == 0:
            logger.warning(f"Skipping empty {kind} file {path}")
            continue

        yield path, metadata_subject_filename(path.name)


def export_intermediates_to_parquet(
    intermediate_directory,
    duckdb_filename,
    ids_parquet_filename,
    concords_parquet_filename,
    metadata_parquet_filename,
    memory_limit_mb=None,
):
    """
    Export all the intermediate files into Parquet files, which will be easier to download and manipulate
    than the multiple original files.

    The `filename` column in every output table is the absolute path of the source file, so
    `intermediate_directory` is resolved to an absolute path before globbing (config passes it in
    relative to the run directory).

    :param intermediate_directory: The intermediate directory containing the concords.
    :param duckdb_filename: A DuckDB file to temporarily store data in.
    :param ids_parquet_filename: The Parquet file to store the IDs.
    :param concords_parquet_filename: The Parquet file to store the concords.
    :param metadata_parquet_filename: The Parquet file to store the ID and concord metadata in.
    :param memory_limit_mb: DuckDB memory limit in MB. When set, overrides DuckDB's default
        (75% of system RAM), which can exceed the SLURM allocation on shared HPC nodes.
    """

    _prepare_duckdb_output(duckdb_filename)
    # DuckDB's write_parquet won't create missing parent directories, so ensure each output's
    # directory exists -- this exporter is public and its Parquet paths need not share a directory.
    for parquet_filename in (ids_parquet_filename, concords_parquet_filename, metadata_parquet_filename):
        ensure_parent_dir(parquet_filename)

    duckdb_config = {}
    if memory_limit_mb is not None:
        duckdb_config["memory_limit"] = f"{memory_limit_mb}MB"

    with connect_duckdb(duckdb_filename, duckdb_config=duckdb_config) as db:
        # We don't include labels here: the Node-writing code currently emits only nulls for them,
        # so there is nothing useful to join against.
        db.sql("""CREATE TABLE Concord (filename STRING, subj STRING, pred STRING, obj STRING)""")
        db.sql("""CREATE TABLE Identifier (filename STRING, curie STRING, biolink_type STRING)""")
        db.sql(
            """CREATE TABLE Metadata (filename STRING, subject_filename STRING, subject_file_path STRING, metadata_json STRING)"""
        )

        # Resolve to an absolute path so every `filename` value (and the metadata subject paths
        # derived from it) is absolute, as the DataFormats docs promise -- config passes the
        # intermediate directory in relative to the run directory.
        intermediate_path = Path(intermediate_directory).resolve()

        # Load concord files. A line that isn't three tab-separated columns fails the export, just as
        # it fails every other concord reader (src/model/intermediates.py:parse_concord_line). This load
        # used to skip such lines (ignore_errors + store_rejects, logged as warnings) on the grounds
        # that write_concord_metadata() also skipped them; it no longer does, and an export that
        # quietly drops rows the build would have rejected publishes a Concord table that disagrees
        # with the compendia. read_csv's strict mode is a backstop, not a second copy of the parser:
        # it checks the column count but accepts a trailing tab, and doesn't look for the empty or
        # padded columns parse_concord_line() rejects (tests/test_duckdb_exporters.py pins this).
        # Every concord a compendium reads has already been through that parser by the time this
        # export runs, so re-scanning ~15 GB of concords in Python here would buy nothing.
        for concord_path, subject_filename in _iter_loadable_files(intermediate_path, "concords"):
            if subject_filename is not None:
                _insert_metadata(db, concord_path, subject_filename)
                continue
            logger.info(f"Loading concords from {concord_path}")
            try:
                db.execute(
                    "INSERT INTO Concord SELECT $1 AS filename, subj, pred, obj "
                    "FROM read_csv($1, delim='\\t', header=false, quote='', "
                    "columns={'subj': 'VARCHAR', 'pred': 'VARCHAR', 'obj': 'VARCHAR'})",
                    [str(concord_path)],
                )
            except duckdb.InvalidInputException as err:
                raise RuntimeError(f"Malformed concord file {concord_path}: {err}") from err

        # Load identifier files.
        for ids_path, subject_filename in _iter_loadable_files(intermediate_path, "ids"):
            if subject_filename is not None:
                _insert_metadata(db, ids_path, subject_filename)
                continue
            # ID files sometimes have a single column and sometimes have two, so we need to
            # determine which one this is. This is a cheap heuristic: it inspects only the first
            # two lines, not the whole file. A later line with a different column count is not
            # caught here and will instead surface as a read_csv error below.
            with open(ids_path, encoding="utf-8") as f:
                first_line = f.readline()
                second_line = f.readline()

            num_cols = len(first_line.rstrip("\n").split("\t"))
            if second_line and len(second_line.rstrip("\n").split("\t")) != num_cols:
                raise RuntimeError(
                    f"Inconsistent number of columns in {ids_path}: {num_cols} (first line: '{first_line}', second line: '{second_line}')."
                )
            if num_cols == 1:
                logger.info(f"Loading identifiers from {ids_path} without a Biolink type column")
                select_type, csv_columns = "NULL AS biolink_type", "{'curie': 'VARCHAR'}"
            elif num_cols == 2:
                logger.info(f"Loading identifiers from {ids_path} with a Biolink type column")
                select_type, csv_columns = "biolink_type", "{'curie': 'VARCHAR', 'biolink_type': 'VARCHAR'}"
            else:
                raise RuntimeError(
                    f"Unexpected number of columns in {ids_path}: {num_cols} (first line: '{first_line}')."
                )
            db.execute(
                f"INSERT INTO Identifier SELECT $1 AS filename, csv.curie, {select_type} "
                f"FROM read_csv($1, delim='\\t', header=false, quote='', columns={csv_columns}) AS csv",
                [str(ids_path)],
            )

        db.table("Concord").write_parquet(concords_parquet_filename)
        db.table("Identifier").write_parquet(ids_parquet_filename)
        db.table("Metadata").write_parquet(metadata_parquet_filename)
