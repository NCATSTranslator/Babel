import glob

import src.reports.babel_tests
import src.reports.duckdb_checks
import src.reports.duckdb_reports
from src.model.babel_test_files import find_babel_test_files
from src.snakefiles.util import (
    duckdb_memory_limit_mb,
    get_all_compendia,
    get_all_synonyms_with_drugchemicalconflated,
    get_shared_synonym_audit_parquet_files,
)
import src.exporters.duckdb_exporters as duckdb_exporters
import os
from src.util import get_repo_root

### Write all compendia, synonym and conflation files into DuckDB databases.


# Trivial aggregation rules run locally so they don't consume a SLURM slot.
localrules:
    export_all_compendia_to_duckdb,
    export_all_synonyms_to_duckdb,
    export_all_conflations_to_duckdb,
    export_all_to_duckdb,
    all_duckdb_reports,


# Write all compendia files to DuckDB and Parquet, then create `babel_outputs/duckdb/compendia_done` to signal that we're done.
rule export_all_compendia_to_duckdb:
    input:
        compendium_duckdb_files=expand(
            "{od}/duckdb/duckdbs/filename={fn}/compendium.duckdb",
            od=config["output_directory"],
            fn=map(lambda fn: os.path.splitext(fn)[0], get_all_compendia(config)),
        ),
    output:
        x=config["output_directory"] + "/duckdb/compendia_done",
    shell:
        "echo 'done' >> {output.x}"


# Generic rule for generating the Parquet files for a particular compendia file.
rule export_compendia_to_duckdb:
    input:
        compendium_file=config["output_directory"] + "/compendia/{filename}.txt",
    output:
        duckdb_filename=config["output_directory"] + "/duckdb/duckdbs/filename={filename}/compendium.duckdb",
        node_parquet_file=config["output_directory"] + "/duckdb/parquet/filename={filename}/Node.parquet",
        clique_parquet_file=config["output_directory"] + "/duckdb/parquet/filename={filename}/Clique.parquet",
        edge_parquet_file=config["output_directory"] + "/duckdb/parquet/filename={filename}/Edge.parquet",
    benchmark:
        config["output_directory"] + "/benchmarks/export_compendia_to_duckdb_{filename}.tsv"
    resources:
        # Slowest of the 25 wildcard instances on 2026jul22 was Protein at 2.5h. The three sorts were added
        # after that build, so 6h (from 4h) is headroom until they have a cluster benchmark.
        runtime="6h",
        mem="512G",
        # DuckDB auto-threads and used up to ~2.6 cores on babel-1.17; the cpus_per_task=1 default
        # would pin it to one core. Packing here is memory-bound (512G), so the cores are ~free.
        cpus_per_task=4,
    run:
        print(f"Exporting {input.compendium_file} to {output.duckdb_filename}...")
        duckdb_exporters.export_compendia_to_parquet(
            input.compendium_file,
            output.clique_parquet_file,
            output.edge_parquet_file,
            output.duckdb_filename,
            # At most 64 GB, well below mem, because memory is not the only limit. DuckDB's memory mappings grow with
            # its peak buffer-pool memory, and check_for_identically_labeled_cliques hit the kernel's limit on them
            # at about 85 GiB with memory to spare (issue #846). The sorts spill to disk beyond this, and the
            # rest of the export needs less: before the sorts, its highest peak RSS was 43 GB (SmallMolecule on
            # 2026jul22). A machine with under about 85 GB of RAM gets less: see duckdb_memory_limit_mb().
            memory_limit_mb=duckdb_memory_limit_mb(resources.mem_mb, max_mb=64_000),
        )


# Write all synonyms files to Parquet via DuckDB, then create `babel_outputs/duckdb/synonyms_done` to signal that we're done.
rule export_all_synonyms_to_duckdb:
    input:
        synonyms_duckdb_files=expand(
            "{od}/duckdb/duckdbs/filename={fn}/synonyms.duckdb",
            od=config["output_directory"],
            fn=map(lambda fn: os.path.splitext(fn)[0], get_all_synonyms_with_drugchemicalconflated(config)),
        ),
    output:
        x=config["output_directory"] + "/duckdb/synonyms_done",
    shell:
        "echo 'done' >> {output.x}"


# Generic rule for generating the Parquet files for a particular compendia file.
rule export_synonyms_to_duckdb:
    input:
        synonyms_file=config["output_directory"] + "/synonyms/{filename}.txt.gz",
    output:
        duckdb_filename=config["output_directory"] + "/duckdb/duckdbs/filename={filename}/synonyms.duckdb",
        synonyms_parquet_filename=config["output_directory"] + "/duckdb/parquet/filename={filename}/Synonyms.parquet",
    benchmark:
        config["output_directory"] + "/benchmarks/export_synonyms_to_duckdb_{filename}.tsv"
    resources:
        # Protein and GeneProteinConflated have hundreds of UniProt synonyms
        # per entry; after unnesting the names array the row count is large
        # enough to OOM at 128G.
        mem=lambda wildcards: "512G" if wildcards.filename in ("Protein", "GeneProteinConflated") else "128G",
        # Slowest of the 18 wildcard instances on 2026jul22 was GeneProteinConflated at 13 minutes.
        runtime="1h",
        # DuckDB auto-threads and used up to ~2.6 cores on babel-1.17; the cpus_per_task=1 default
        # would pin it to one core. Packing here is memory-bound, so the cores are ~free.
        cpus_per_task=4,
    run:
        duckdb_exporters.export_synonyms_to_parquet(
            input.synonyms_file,
            output.duckdb_filename,
            output.synonyms_parquet_filename,
            memory_limit_mb=duckdb_memory_limit_mb(resources.mem_mb),
        )


# Write all conflation files to Parquet via DuckDB.
rule export_all_conflations_to_duckdb:
    input:
        conflation_parquet_files=expand(
            "{od}/duckdb/parquet/filename={cn}/Conflation.parquet",
            od=config["output_directory"],
            cn=[
                os.path.splitext(fn)[0]
                for fn in config["geneprotein_outputs"]
                + config["drugchemical_outputs"]
                + config["chemicalparent_outputs"]
            ],
        ),
    output:
        x=config["output_directory"] + "/duckdb/conflations_done",
    shell:
        "echo 'done' >> {output.x}"


# Generic rule for generating the Parquet file for a single conflation file.
rule export_conflation_to_duckdb:
    input:
        conflation_file=config["output_directory"] + "/conflation/{conflation_name}.txt",
    output:
        duckdb_filename=config["output_directory"] + "/duckdb/duckdbs/filename={conflation_name}/conflation.duckdb",
        parquet_filename=config["output_directory"] + "/duckdb/parquet/filename={conflation_name}/Conflation.parquet",
    benchmark:
        config["output_directory"] + "/benchmarks/export_conflation_to_duckdb_{conflation_name}.tsv"
    run:
        duckdb_exporters.export_conflation_to_parquet(
            input.conflation_file, wildcards.conflation_name, output.duckdb_filename, output.parquet_filename
        )


# Export all the intermediate concord, ids, and metadata files into Parquet.
#
# `compendia_done` and `conflations_done` together are the rerun trigger, and between them they
# cover every intermediate concord/ids file:
#   - Most concord/ids files are consumed by a compendium-build rule, so a change propagates up the
#     DAG (concord/ids -> compendium -> compendium.duckdb -> compendia_done).
#   - The drugchemical concords (intermediate/drugchemical/concords/{RXNORM,UMLS,PUBCHEM_RXNORM})
#     are NOT: they are built straight from the RxNorm/UMLS downloads and consumed only by
#     drugchemical_conflation, so their only path here is via conflations_done. Without that input
#     Snakemake could run this rule before they exist (leaving them out of Concord.parquet) and
#     would not rerun it when they change.
# None of the concord/ids files are temp(), so by the time both flags exist the full intermediate
# tree is present on disk for this rule to sweep. The intermediate directory itself is passed as a
# params path to glob, not an input: Snakemake tracks a directory by mtime, which does not reliably
# change when a nested file is rewritten, so depending on it would be both unreliable and redundant
# with the two flag files.
rule export_intermediate_files_to_duckdb:
    input:
        compendia_done=config["output_directory"] + "/duckdb/compendia_done",
        conflations_done=config["output_directory"] + "/duckdb/conflations_done",
    output:
        duckdb_filename=temp(config["output_directory"] + "/duckdb/concords.duckdb"),
        ids_parquet_filename=config["output_directory"] + "/duckdb/Identifier.parquet",
        concord_parquet_filename=config["output_directory"] + "/duckdb/Concord.parquet",
        metadata_parquet_filename=config["output_directory"] + "/duckdb/Metadata.parquet",
    benchmark:
        config["output_directory"] + "/benchmarks/export_intermediate_files_to_duckdb.tsv"
    resources:
        # Provisional; right-size from the benchmark once we have a real run.
        #
        # If this rule turns out to be memory-bound, raising mem= is not the only lever:
        # export_intermediates_to_parquet() materialises each table in DuckDB before writing it
        # out, but DuckDB's read_csv() accepts a *list* of files plus filename=true (which supplies
        # the source-path column for free). The per-file INSERT loop could collapse into one COPY
        # per group -- concords, one-column ids, two-column ids -- streaming straight to Parquet
        # and keeping peak memory proportional to a row group rather than the whole corpus. It was
        # left alone because the empty-tree case then needs its own branch and DuckDB already
        # spills to disk under the memory cap, so measure before rewriting.
        mem="128G",
    params:
        intermediate_directory=config["intermediate_directory"],
    run:
        duckdb_exporters.export_intermediates_to_parquet(
            params.intermediate_directory,
            output.duckdb_filename,
            output.ids_parquet_filename,
            output.concord_parquet_filename,
            output.metadata_parquet_filename,
            memory_limit_mb=duckdb_memory_limit_mb(resources.mem_mb),
        )


# Create `babel_outputs/duckdb/done` once all the files have been converted.
rule export_all_to_duckdb:
    input:
        compendia_done=config["output_directory"] + "/duckdb/compendia_done",
        synonyms_done=config["output_directory"] + "/duckdb/synonyms_done",
        conflations_done=config["output_directory"] + "/duckdb/conflations_done",
        intermediate_ids_parquet=config["output_directory"] + "/duckdb/Identifier.parquet",
        intermediate_concords_parquet=config["output_directory"] + "/duckdb/Concord.parquet",
        intermediate_metadata_parquet=config["output_directory"] + "/duckdb/Metadata.parquet",
    output:
        x=config["output_directory"] + "/duckdb/done",
    shell:
        "echo 'done' >> {output.x}"


# There are some reports we want to run on the Parquet files that have been generated.
rule check_for_identically_labeled_cliques:
    input:
        config["output_directory"] + "/duckdb/done",
    output:
        duckdb_filename=temp(config["output_directory"] + "/duckdb/duckdbs/identically_labeled_clique.duckdb"),
        identically_labeled_cliques_tsv=config["output_directory"]
        + "/reports/duckdb/identically_labeled_cliques.tsv.gz",
    benchmark:
        config["output_directory"] + "/benchmarks/check_for_identically_labeled_cliques.tsv"
    resources:
        # This rule keeps dying with `bad allocation` failing a ~8 MB allocation, and the
        # address-space snapshot pins the cause beyond doubt: mappings=65532 against the kernel's
        # vm.max_map_count=65530 -- an mmap-count limit, NOT a RAM shortage (cgroup peak 85 GiB of a
        # 500 GiB limit, Committed_AS 80 GiB of 1359 GiB). Disabling DuckDB's external file cache did
        # NOT change the count, so the mappings are DuckDB's buffer-pool allocations: VmSize (84.8
        # GiB) tracks the query's peak memory at ~1.3 MB per mapping, and DuckDB's allocator retains
        # the mappings after freeing the pages (cgroup current falls but VmSize/mappings stay at the
        # peak). The mapping count therefore scales with peak buffer-pool memory, which is bounded by
        # memory_limit. So cap memory_limit far below the query's natural ~85 GiB peak: at 16G the
        # spillable two-pass query holds only ~16 GiB of buffers at once (~12k mappings, comfortably
        # under 65530), spilling the rest to disk. The definitive fix is for the cluster to raise
        # vm.max_map_count (issue #846); this keeps the rule running until then. See slurm/README.md.
        mem="512G",
    params:
        parquet_dir=config["output_directory"] + "/duckdb/parquet/",
    run:
        src.reports.duckdb_reports.check_for_identically_labeled_cliques(
            params.parquet_dir,
            output.duckdb_filename,
            output.identically_labeled_cliques_tsv,
            {
                "memory_limit": "16G",
                "threads": 1,
                "preserve_insertion_order": False,
            },
        )


# Export a synonym file that the published `duckdb/parquet/` tree leaves out, for the shared-synonym
# audit alone: the pre-conflation chemical files, which export_all_synonyms_to_duckdb replaces with
# DrugChemicalConflated. Both outputs are temp() and sit outside `duckdb/parquet/`, so they are never
# published beside DrugChemicalConflated (where a `**/Synonyms.parquet` glob would count every chemical
# synonym twice) and are deleted once check_for_shared_synonyms has read them. See
# get_shared_synonym_audit_parquet_files().
rule export_audit_synonyms_to_duckdb:
    input:
        synonyms_file=config["output_directory"] + "/synonyms/{filename}.txt.gz",
    output:
        duckdb_filename=temp(config["output_directory"] + "/duckdb/duckdbs/audit_filename={filename}/synonyms.duckdb"),
        synonyms_parquet_filename=temp(
            config["output_directory"] + "/duckdb/audit_parquet/filename={filename}/Synonyms.parquet"
        ),
    benchmark:
        config["output_directory"] + "/benchmarks/export_audit_synonyms_to_duckdb_{filename}.tsv"
    resources:
        # Same export as export_synonyms_to_duckdb, over the pre-conflation chemical files. Together they
        # hold the synonyms of DrugChemicalConflated, which that rule exports at 128G.
        mem="128G",
        runtime="1h",
        cpus_per_task=4,
    run:
        duckdb_exporters.export_synonyms_to_parquet(
            input.synonyms_file,
            output.duckdb_filename,
            output.synonyms_parquet_filename,
            memory_limit_mb=duckdb_memory_limit_mb(resources.mem_mb),
        )


# Report every synonym carried by more than one clique within an audit group (config.yaml:
# shared_synonym_audit_groups; issue #638). Report only -- see check_for_shared_synonyms().
#
# The inputs are exactly the group's Synonyms.parquet files: the published ones where they exist, and
# export_audit_synonyms_to_duckdb's temp() ones for the pre-conflation chemical files.
rule check_for_shared_synonyms:
    input:
        synonyms_parquet=lambda wildcards: get_shared_synonym_audit_parquet_files(config, wildcards.audit_group),
    output:
        duckdb_filename=temp(config["output_directory"] + "/duckdb/duckdbs/shared_synonyms_{audit_group}.duckdb"),
        shared_synonyms_tsv=config["output_directory"] + "/reports/duckdb/shared_synonyms/{audit_group}.tsv.gz",
        summary_json=config["output_directory"] + "/reports/duckdb/shared_synonyms/{audit_group}.json",
    benchmark:
        config["output_directory"] + "/benchmarks/check_for_shared_synonyms_{audit_group}.tsv"
    wildcard_constraints:
        audit_group="|".join(config["shared_synonym_audit_groups"]),
    resources:
        # Measured locally (macOS, /usr/bin/time -l) on 2026jul22, with the report code as of 118a7e02;
        # disease (1 s, 0.74 GB) is far smaller:
        #   drugchemicalconflated (23 GB of Parquet): 2.5 min, 16.1 GB peak RSS, 1.14M pairs.
        #   chemical, every chemical_outputs file including Food (22 GB; the build's synonyms-conflated/
        #     directory keeps the pre-conflation files): 2.8 min, 16.7 GB peak RSS, 1.15M pairs.
        # Keeping Drug and SmallMolecule apart adds only ~1% more (string, clique) pairs, and peak RSS sits
        # within 1 GB of DuckDB's 16G memory_limit, so pass 2's string-valued GROUP BY is not overshooting
        # it the way the untracked string heap did in check_for_identically_labeled_cliques. memory_limit is capped at 16G below
        # for the same reason as that rule (the vm.max_map_count mmap-count limit, issue #846), so mem
        # only needs headroom above it; runtime allows for slower cluster I/O. Re-check against the
        # benchmarks after the first cluster run.
        mem="64G",
        runtime="1h",
    run:
        src.reports.duckdb_reports.check_for_shared_synonyms(
            input.synonyms_parquet,
            output.duckdb_filename,
            output.shared_synonyms_tsv,
            output.summary_json,
            wildcards.audit_group,
            {
                "memory_limit": "16G",
                "threads": 1,
                "preserve_insertion_order": False,
            },
        )


rule check_for_duplicate_curies:
    input:
        config["output_directory"] + "/duckdb/done",
        config["output_directory"] + "/duckdb/compendia_done",
    output:
        duckdb_filename=temp(config["output_directory"] + "/duckdb/duckdbs/duplicate_curies.duckdb"),
        duplicate_curies=config["output_directory"] + "/reports/duckdb/duplicate_curies.tsv",
    benchmark:
        config["output_directory"] + "/benchmarks/check_for_duplicate_curies.tsv"
    resources:
        # Pass 1 is a GROUP BY over every CURIE in the full Edge set (~1B distinct groups) and is
        # the memory bottleneck; the two-pass rewrite does not shrink it. On the 1.17 graph this
        # rule died with `terminate called ... bad allocation`: a *background-thread* DuckDB OOM
        # (only possible with threads > 1) that aborts the process with SIGABRT, and an untracked
        # allocation that overshot the cgroup hard limit because memory_limit 1400G left only ~13%
        # headroom under mem 1500G. It now follows the same safe recipe as its report siblings:
        # single-threaded (no uncatchable background-thread OOM, no per-thread hash-table
        # multiplication) with memory_limit (1000G) well below mem (1500G) for headroom, and a
        # large temp dir so the spillable pass-1 aggregate spills instead of falling back to RAM.
        mem="1500G",
    params:
        parquet_dir=config["output_directory"] + "/duckdb/parquet/",
    run:
        src.reports.duckdb_reports.check_for_duplicate_curies(
            params.parquet_dir,
            output.duckdb_filename,
            output.duplicate_curies,
            {
                "memory_limit": "1000G",
                "threads": 1,
                "preserve_insertion_order": False,
                "max_temp_directory_size": "1500GB",
            },
        )


rule check_for_duplicate_clique_leaders:
    input:
        # Only the compendia's Clique.parquet files are read, but waiting for duckdb/done keeps this 400G DuckDB
        # aggregation from overlapping the Edge/synonym/conflation exports on a run where mem is not enforced per
        # job (a local run). Starting it at compendia_done would fail the build a few hours sooner, no more.
        config["output_directory"] + "/duckdb/done",
        config["output_directory"] + "/duckdb/compendia_done",
    output:
        duckdb_filename=temp(config["output_directory"] + "/duckdb/duckdbs/duplicate_clique_leaders.duckdb"),
        duplicate_clique_leaders_tsv=config["output_directory"] + "/reports/duckdb/duplicate_clique_leaders.tsv",
    benchmark:
        config["output_directory"] + "/benchmarks/check_for_duplicate_clique_leaders.tsv"
    resources:
        # The two-pass query keeps peak memory low, but stay generous so the spillable
        # pass-1 aggregation does not have to fall back to the (NFS-backed) temp directory.
        mem="512G",
    params:
        parquet_dir=config["output_directory"] + "/duckdb/parquet/",
    run:
        src.reports.duckdb_reports.check_for_duplicate_clique_leaders(
            params.parquet_dir,
            output.duckdb_filename,
            output.duplicate_clique_leaders_tsv,
            {
                "memory_limit": "400G",
                "threads": 4,
                "preserve_insertion_order": False,
            },
        )


rule assert_no_unexpected_duplicate_clique_leaders:
    # The control behind the report above: a duplicate clique leader not on the committed allowlist fails
    # the build (see src.reports.duckdb_reports.assert_no_unexpected_duplicate_clique_leaders). The report is
    # written first so it can be read when this rule goes red.
    input:
        duplicate_clique_leaders_tsv=config["output_directory"] + "/reports/duckdb/duplicate_clique_leaders.tsv",
        allowlist=config["input_directory"] + "/known_duplicate_clique_leaders.tsv",
    output:
        checked=config["output_directory"] + "/reports/duckdb/duplicate_clique_leaders.checked",
    localrule: True
    run:
        src.reports.duckdb_reports.assert_no_unexpected_duplicate_clique_leaders(
            input.duplicate_clique_leaders_tsv, input.allowlist, output.checked
        )


rule run_babel_tests:
    # Run the BabelTests in tests/babel_tests/ against this build's own Parquet exports. Each file is what a
    # merged pull request said the next build would contain (docs/PullRequests.md); this writes one row per
    # result, and assert_babel_tests_pass below fails the build on any that is false.
    input:
        config["output_directory"] + "/duckdb/done",
        # The files of the checkout the build runs from, so that a build is held to the assertions in
        # its own commit, and so that editing or deleting one re-runs this rule.
        test_files=[str(path) for path in find_babel_test_files(get_repo_root())],
    output:
        babel_tests_tsv=config["output_directory"] + "/reports/duckdb/babel_tests.tsv",
    benchmark:
        config["output_directory"] + "/benchmarks/run_babel_tests.tsv"
    resources:
        # mem estimate: 0.3 GB peak RSS over 2026jul22's exports on one thread, 1.2 GB on twelve
        # (docs/tools/BabelTests.md). The cost is
        # the scan of every Edge.parquet for the CURIEs the files name, so it grows with the build and
        # not with the number of files; 16G, the default, leaves room for both.
        mem="16G",
    params:
        parquet_dir=config["output_directory"] + "/duckdb/parquet/",
        # Every compendium must have been exported: a missing one would make each CURIE in it look
        # like one that doesn't normalize, which passes DoesNotResolve.
        expected_compendia=[os.path.splitext(fn)[0] for fn in get_all_compendia(config)],
        # Read by ParquetNodeNorm for the class ancestors ResolvesWithType compares against.
        biolink_version=config["biolink_version"],
    run:
        src.reports.babel_tests.run_babel_tests(
            get_repo_root(),
            params.parquet_dir,
            output.babel_tests_tsv,
            expected_compendia=params.expected_compendia,
            # Without these DuckDB sizes itself to the whole node, not to this job's one CPU and 16G.
            duckdb_config={"memory_limit": "12G", "threads": 1},
        )


rule assert_babel_tests_pass:
    # The control behind the report above (see src.reports.babel_tests.assert_babel_tests_pass). The report
    # is written first so it can be read when this rule goes red.
    input:
        babel_tests_tsv=config["output_directory"] + "/reports/duckdb/babel_tests.tsv",
    output:
        checked=config["output_directory"] + "/reports/duckdb/babel_tests.checked",
    localrule: True
    run:
        src.reports.babel_tests.assert_babel_tests_pass(input.babel_tests_tsv, output.checked)


# Declarative checks: every src/reports/duckdb_checks/*.yaml is an SQL query over the build's Parquet tables plus the
# result it should have (src/reports/duckdb_checks.py, docs/DuckDBChecks.md). This rule runs them all and writes the
# results; assert_duckdb_checks_pass below fails the build on any check that misses its expectation, so a failed
# build still has every result to read.
rule run_duckdb_checks:
    input:
        config["output_directory"] + "/duckdb/done",
        config["output_directory"] + "/duckdb/compendia_done",
        # Listed so that adding or editing a check reruns this rule.
        checks=sorted(glob.glob("src/reports/duckdb_checks/*.yaml")),
    output:
        duckdb_filename=temp(config["output_directory"] + "/duckdb/duckdbs/checks.duckdb"),
        summary_json=config["output_directory"] + "/reports/duckdb/checks/summary.json",
    benchmark:
        config["output_directory"] + "/benchmarks/run_duckdb_checks.tsv"
    resources:
        # mem estimate: run_checks() holds DuckDB to CHECKS_DUCKDB_CONFIG's 16G memory_limit and 50GB spill
        # (src/reports/duckdb_checks.py), so mem only needs headroom above that. Every check today is a scan:
        # mixed_taxa_cliques reads Clique.taxa. Replace with the benchmark after the first cluster run.
        # runtime: each check is interrupted at CHECK_TIME_LIMIT_SECONDS (30 min), failing the rule and naming it,
        # so this only has to cover that limit per check; raise it as checks are added.
        mem="32G",
        runtime="2h",
    params:
        parquet_dir=config["output_directory"] + "/duckdb/parquet",
        checks_dir=config["output_directory"] + "/reports/duckdb/checks",
    run:
        src.reports.duckdb_checks.run_checks(
            params.parquet_dir,
            output.duckdb_filename,
            params.checks_dir,
        )


rule assert_duckdb_checks_pass:
    input:
        summary_json=config["output_directory"] + "/reports/duckdb/checks/summary.json",
    output:
        checked=config["output_directory"] + "/reports/duckdb/checks.checked",
    localrule: True
    run:
        src.reports.duckdb_checks.assert_checks_pass(input.summary_json, output.checked)


rule generate_prefix_report:
    input:
        config["output_directory"] + "/duckdb/done",
        config["output_directory"] + "/duckdb/compendia_done",
    output:
        duckdb_filename=temp(config["output_directory"] + "/duckdb/duckdbs/prefix_report.duckdb"),
        prefix_report_json=config["output_directory"] + "/reports/duckdb/prefix_report.json",
    benchmark:
        config["output_directory"] + "/benchmarks/generate_prefix_report.tsv"
    resources:
        # This single rule replaces the former generate_curie_report + generate_clique_leader_report,
        # so the full Edge set is now scanned once rather than twice. Every aggregate is a spillable
        # GROUP BY <prefix>, and the distinct/clique counts use approx_count_distinct() (a fixed-size
        # HLL sketch per group) instead of an exact, non-spillable COUNT(DISTINCT) that OOMed over the
        # full Edge set. memory_limit is kept well below mem for headroom under the cgroup hard limit;
        # single thread keeps per-thread state low. See slurm/README.md.
        mem="1500G",
    params:
        parquet_dir=config["output_directory"] + "/duckdb/parquet/",
        # A param, so that changing release_name rewrites the report, which records it.
        release_name=config["release_name"],
    run:
        src.reports.duckdb_reports.generate_prefix_report(
            params.parquet_dir,
            output.duckdb_filename,
            output.prefix_report_json,
            params.release_name,
            {
                "memory_limit": "1000G",
                "threads": 1,
                "preserve_insertion_order": False,
            },
        )


rule all_duckdb_reports:
    input:
        config["output_directory"] + "/duckdb/done",
        identically_labeled_cliques_tsv=config["output_directory"]
        + "/reports/duckdb/identically_labeled_cliques.tsv.gz",
        shared_synonyms_json=expand(
            "{od}/reports/duckdb/shared_synonyms/{group}.json",
            od=config["output_directory"],
            group=config["shared_synonym_audit_groups"],
        ),
        duplicate_curies=config["output_directory"] + "/reports/duckdb/duplicate_curies.tsv",
        duplicate_clique_leaders_checked=config["output_directory"] + "/reports/duckdb/duplicate_clique_leaders.checked",
        duckdb_checks_checked=config["output_directory"] + "/reports/duckdb/checks.checked",
        prefix_report_json=config["output_directory"] + "/reports/duckdb/prefix_report.json",
        babel_tests_checked=config["output_directory"] + "/reports/duckdb/babel_tests.checked",
    output:
        x=config["output_directory"] + "/reports/duckdb/done",
    shell:
        "echo 'done' >> {output.x}"
