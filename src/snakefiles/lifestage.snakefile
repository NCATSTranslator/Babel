import src.createcompendia.lifestage as lifestage
import src.datahandlers.zfs as zfs
import src.assess_compendia as assessments
import src.snakefiles.util as util
from src.metadata.provenance import write_concord_metadata
from src.model.intermediates import parse_concord_line

# Life stages: docs/pipelines/lifestage/README.md.


rule lifestage_ubergraph_ids:
    # One rule for the five UberGraph-backed ontologies; UBERGRAPH_STAGE_ROOTS in lifestage.py holds their roots.
    output:
        outfile=config["intermediate_directory"] + "/lifestage/ids/{prefix}",
    benchmark:
        config["output_directory"] + "/benchmarks/lifestage_ubergraph_ids_{prefix}.tsv"
    wildcard_constraints:
        prefix="|".join(lifestage.UBERGRAPH_STAGE_ROOTS),
    retries: 3
    params:
        # Rerun trigger only: the roots are a constant in lifestage.py.
        roots=lambda wildcards: lifestage.UBERGRAPH_STAGE_ROOTS[wildcards.prefix],
        placeholders=lifestage.PLACEHOLDER_STAGES,
    run:
        lifestage.write_ubergraph_ids(wildcards.prefix, output.outfile)


rule get_zfs:
    # Babel's UberGraph does not load ZFS, so its stages come from ZFIN's zfs.owl (src/datahandlers/zfs.py).
    output:
        outfile=config["download_directory"] + "/ZFS/zfs.owl",
        metadata=config["download_directory"] + "/ZFS/metadata.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_zfs.tsv"
    retries: 3
    run:
        zfs.pull_zfs(output.metadata)


rule lifestage_zfs_ids:
    input:
        infile=config["download_directory"] + "/ZFS/zfs.owl",
    output:
        outfile=config["intermediate_directory"] + "/lifestage/ids/ZFS",
        labels=config["download_directory"] + "/ZFS/labels",
    benchmark:
        config["output_directory"] + "/benchmarks/lifestage_zfs_ids.tsv"
    params:
        # Rerun trigger only: the root is a constant in lifestage.py.
        root=lifestage.ZFS_STAGE_ROOT,
        placeholders=lifestage.PLACEHOLDER_STAGES,
    run:
        lifestage.write_zfs_ids(input.infile, output.outfile, output.labels)


rule lifestage_taxa:
    # NodeFactory reads <download_directory>/<prefix>/taxa for a node's taxa; each species ontology has one taxon.
    input:
        idsfile=config["intermediate_directory"] + "/lifestage/ids/{prefix}",
    output:
        outfile=config["download_directory"] + "/{prefix}/taxa",
    benchmark:
        config["output_directory"] + "/benchmarks/lifestage_taxa_{prefix}.tsv"
    wildcard_constraints:
        prefix="|".join(lifestage.SPECIES_TAXA),
    params:
        # Rerun trigger only: the taxa are a constant in lifestage.py.
        taxon=lambda wildcards: lifestage.SPECIES_TAXA[wildcards.prefix],
    run:
        lifestage.write_taxa(wildcards.prefix, input.idsfile, output.outfile)


rule lifestage_mesh_ids:
    input:
        infile=config["download_directory"] + "/MESH/mesh.nt",
        mesh_registry=config["download_directory"] + "/MESH/registry.tsv",
    output:
        outfile=config["intermediate_directory"] + "/lifestage/ids/MESH",
    benchmark:
        config["output_directory"] + "/benchmarks/lifestage_mesh_ids.tsv"
    run:
        lifestage.write_mesh_ids(output.outfile, input.mesh_registry)


rule lifestage_umls_ids:
    input:
        mrsty=config["download_directory"] + "/UMLS/MRSTY.RRF",
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    output:
        outfile=config["intermediate_directory"] + "/lifestage/ids/UMLS",
    benchmark:
        config["output_directory"] + "/benchmarks/lifestage_umls_ids.tsv"
    run:
        lifestage.write_umls_ids(input.mrsty, output.outfile, mesh_ownership=input.mesh_ownership)


rule get_lifestage_umls_relationships:
    input:
        mrconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        infile=config["intermediate_directory"] + "/lifestage/ids/UMLS",
    output:
        outfile=config["intermediate_directory"] + "/lifestage/concords/UMLS",
        metadata_yaml=config["intermediate_directory"] + "/lifestage/concords/metadata-UMLS.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_lifestage_umls_relationships.tsv"
    run:
        lifestage.build_umls_relationships(input.mrconso, input.infile, output.outfile, output.metadata_yaml)


rule lifestage_manual_concord:
    # How to write a row of this file, and what one really merges: input_data/manual_concords/README.md.
    input:
        infile="input_data/manual_concords/lifestage.txt",
    output:
        outfile=config["intermediate_directory"] + "/lifestage/concords/Manual",
        metadata_yaml=config["intermediate_directory"] + "/lifestage/concords/metadata-Manual.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/lifestage_manual_concord.tsv"
    run:
        with open(input.infile) as inp, open(output.outfile, "w") as outp:
            for line_number, line in enumerate(inp, start=1):
                if line.strip() == "" or line.lstrip().startswith("#"):
                    continue
                subject, predicate, obj = parse_concord_line(line, input.infile, line_number)
                outp.write(f"{subject}\t{predicate}\t{obj}\n")
        write_concord_metadata(
            output.metadata_yaml,
            name="Manual Life Stage Concords",
            description="Manually curated MeSH-UBERON life-stage cross-references from the Babel repository",
            sources=[{"name": "Babel repository", "url": "https://github.com/NCATSTranslator/Babel"}],
            url="https://github.com/NCATSTranslator/Babel/blob/main/input_data/manual_concords/lifestage.txt",
            concord_filename=output.outfile,
        )


rule lifestage_compendia:
    input:
        # Listed only so they are built: NodeFactory reads labels from these and the common UberGraph labels, and
        # taxa from <download_directory>/<prefix>/taxa.
        labels=expand("{dd}/{ap}/labels", dd=config["download_directory"], ap=config["lifestage_labels"]),
        common_labels=config["download_directory"] + "/common/ubergraph/labels",
        taxa=expand("{dd}/{ap}/taxa", dd=config["download_directory"], ap=sorted(lifestage.SPECIES_TAXA)),
        concords=expand(
            "{dd}/lifestage/concords/{ap}", dd=config["intermediate_directory"], ap=config["lifestage_concords"]
        ),
        metadata_yamls=expand(
            "{dd}/lifestage/concords/metadata-{ap}.yaml",
            dd=config["intermediate_directory"],
            ap=config["lifestage_concords"],
        ),
        idlists=expand("{dd}/lifestage/ids/{ap}", dd=config["intermediate_directory"], ap=config["lifestage_ids"]),
        icrdf_filename=config["download_directory"] + "/icRDF.tsv",
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    output:
        expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["lifestage_outputs"]),
        temp(expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["lifestage_outputs"])),
        output_metadata=expand("{od}/metadata/{ap}.yaml", od=config["output_directory"], ap=config["lifestage_outputs"]),
    benchmark:
        config["output_directory"] + "/benchmarks/lifestage_compendia.tsv"
    params:
        # Rerun triggers only: see get_write_compendium_config() in src/snakefiles/util.py.
        **util.get_write_compendium_config(config),
        # Rerun trigger only: see anatomy_unique_prefixes in config.yaml.
        unique_prefixes=config["lifestage_unique_prefixes"],
        # Rerun trigger only: see lifestage_extra_prefixes_by_biolink_class in config.yaml.
        extra_prefixes=config["lifestage_extra_prefixes_by_biolink_class"],
    run:
        lifestage.build_compendia(
            input.concords,
            input.metadata_yamls,
            input.idlists,
            input.icrdf_filename,
            mesh_ownership=input.mesh_ownership,
        )


rule check_lifestage_completeness:
    input:
        input_compendia=expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["lifestage_outputs"]),
    output:
        report_file=config["output_directory"] + "/reports/lifestage_completeness.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_lifestage_completeness.tsv"
    run:
        assessments.assess_completeness(
            config["intermediate_directory"] + "/lifestage/ids", input.input_compendia, output.report_file
        )


rule check_lifestage:
    input:
        infile=config["output_directory"] + "/compendia/LifeStage.txt",
    output:
        outfile=config["output_directory"] + "/reports/LifeStage.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_lifestage.tsv"
    run:
        assessments.assess(input.infile, output.outfile)


rule lifestage:
    input:
        config["output_directory"] + "/reports/lifestage_completeness.txt",
        synonyms=expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["lifestage_outputs"]),
        reports=expand("{od}/reports/{ap}", od=config["output_directory"], ap=config["lifestage_outputs"]),
    output:
        synonyms_gzipped=expand("{od}/synonyms/{ap}.gz", od=config["output_directory"], ap=config["lifestage_outputs"]),
        x=config["output_directory"] + "/reports/lifestage_done",
    benchmark:
        config["output_directory"] + "/benchmarks/lifestage.tsv"
    run:
        util.gzip_files(input.synonyms)
        util.write_done(output.x)
