import src.createcompendia.taxon as taxon
import src.assess_compendia as assessments
import src.snakefiles.util as util


rule taxon_ncbi_ids:
    input:
        infile=config["download_directory"] + "/NCBITaxon/labels",
    output:
        outfile=config["intermediate_directory"] + "/taxon/ids/NCBITaxon",
    benchmark:
        config["output_directory"] + "/benchmarks/taxon_ncbi_ids.tsv"
    shell:
        #This one is a simple enough transform to do with awk
        "awk '{{print $1\"\tbiolink:OrganismTaxon\"}}' {input.infile} > {output.outfile}"


rule taxon_mesh_ids:
    input:
        infile=config["download_directory"] + "/MESH/mesh.nt",
        # Every record with an NCBI Taxon registry number is claimed here, whatever its MeSH record class (#1240).
        mesh_registry=config["download_directory"] + "/MESH/registry.tsv",
    output:
        outfile=config["intermediate_directory"] + "/taxon/ids/MESH",
    benchmark:
        config["output_directory"] + "/benchmarks/taxon_mesh_ids.tsv"
    run:
        taxon.write_mesh_ids(output.outfile, input.mesh_registry)


rule taxon_umls_ids:
    input:
        mrsty=config["download_directory"] + "/UMLS/MRSTY.RRF",
        umls_labels=config["download_directory"] + "/UMLS/labels",
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    output:
        outfile=config["intermediate_directory"] + "/taxon/ids/UMLS",
    benchmark:
        config["output_directory"] + "/benchmarks/taxon_umls_ids.tsv"
    run:
        taxon.write_umls_ids(
            input.mrsty, output.outfile, umls_labels=input.umls_labels, mesh_ownership=input.mesh_ownership
        )


rule get_taxon_umls_relationships:
    input:
        mrconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        infile=config["intermediate_directory"] + "/taxon/ids/UMLS",
    output:
        outfile=config["intermediate_directory"] + "/taxon/raw_concords/UMLS",
    benchmark:
        config["output_directory"] + "/benchmarks/get_taxon_umls_relationships.tsv"
    run:
        taxon.build_taxon_umls_relationships(input.mrconso, input.infile, output.outfile)


rule get_taxon_relationships:
    input:
        mesh_registry=config["download_directory"] + "/MESH/registry.tsv",
    output:
        outfile=config["intermediate_directory"] + "/taxon/raw_concords/NCBI_MESH",
    benchmark:
        config["output_directory"] + "/benchmarks/get_taxon_relationships.tsv"
    run:
        taxon.build_relationships(output.outfile, mesh_registry=input.mesh_registry)


# Both taxon concords are finished in one rule because deciding what to do with a merged NCBITaxon ID in
# one of them can depend on the other: a MeSH record can link to a taxon through its UMLS CUI, and vice
# versa. See taxon.update_obsolete_ncbitaxon_ids().
rule taxon_update_obsolete_ncbitaxon_ids:
    input:
        umls=config["intermediate_directory"] + "/taxon/raw_concords/UMLS",
        ncbi_mesh=config["intermediate_directory"] + "/taxon/raw_concords/NCBI_MESH",
        taxdump=config["download_directory"] + "/NCBITaxon/taxdump.tar",
        mesh_labels=config["download_directory"] + "/MESH/labels",
        umls_labels=config["download_directory"] + "/UMLS/labels",
        umls_synonyms=config["download_directory"] + "/UMLS/synonyms",
        # For the NCBI_MESH metadata's sources (mesh.mesh_registry_sources()).
        mesh_rdf_source=config["download_directory"] + "/MESH/rdf_source.json",
        mesh_xml_sources=config["download_directory"] + "/MESH/xml_sources.json",
    output:
        umls=config["intermediate_directory"] + "/taxon/concords/UMLS",
        umls_metadata=config["intermediate_directory"] + "/taxon/concords/metadata-UMLS.yaml",
        ncbi_mesh=config["intermediate_directory"] + "/taxon/concords/NCBI_MESH",
        ncbi_mesh_metadata=config["intermediate_directory"] + "/taxon/concords/metadata-NCBI_MESH.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/taxon_update_obsolete_ncbitaxon_ids.tsv"
    run:
        taxon.write_taxon_concords(
            {
                "UMLS": (input.umls, output.umls, output.umls_metadata),
                "NCBI_MESH": (input.ncbi_mesh, output.ncbi_mesh, output.ncbi_mesh_metadata),
            },
            input.taxdump,
            label_files=[input.mesh_labels, input.umls_labels],
            # No MESH/synonyms: get_mesh_synonyms writes an empty file. A MeSH record's entry terms reach
            # update_obsolete_ncbitaxon_ids() as the synonyms of its UMLS partner instead.
            synonym_files=[input.umls_synonyms],
            mesh_rdf_source=input.mesh_rdf_source,
            mesh_xml_sources=input.mesh_xml_sources,
        )


rule taxon_compendia:
    input:
        labels=expand("{dd}/{ap}/labels", dd=config["download_directory"], ap=config["taxon_labels"]),
        synonyms=expand("{dd}/{ap}/synonyms", dd=config["download_directory"], ap=config["taxon_synonyms"]),
        concords=expand("{dd}/taxon/concords/{ap}", dd=config["intermediate_directory"], ap=config["taxon_concords"]),
        metadata_yamls=expand(
            "{dd}/taxon/concords/metadata-{ap}.yaml", dd=config["intermediate_directory"], ap=config["taxon_concords"]
        ),
        idlists=expand("{dd}/taxon/ids/{ap}", dd=config["intermediate_directory"], ap=config["taxon_ids"]),
        common_files=util.common_download_files(config),
        icrdf_filename=config["download_directory"] + "/icRDF.tsv",
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    output:
        expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["taxon_outputs"]),
        temp(expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["taxon_outputs"])),
        output_metadata=expand("{od}/metadata/{ap}.yaml", od=config["output_directory"], ap=config["taxon_outputs"]),
    benchmark:
        config["output_directory"] + "/benchmarks/taxon_compendia.tsv"
    resources:
        # babel-1.17 flagged this as the tightest rule still on the 16 GB default and the first to
        # watch for an OOM as NCBITaxon grows; 2026jul22 peaked at 14.1 GiB = 15.1 GB, 95% of the
        # default, so it gets a block.
        mem="24G",
    params:
        # Rerun triggers only: see get_write_compendium_config() in src/snakefiles/util.py.
        **util.get_write_compendium_config(config),
        # Rerun trigger only: see anatomy_unique_prefixes in config.yaml.
        unique_prefixes=config["taxon_unique_prefixes"],
    run:
        taxon.build_compendia(
            input.concords,
            input.metadata_yamls,
            input.idlists,
            input.icrdf_filename,
            mesh_ownership=input.mesh_ownership,
        )


rule check_taxon_completeness:
    input:
        input_compendia=expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["taxon_outputs"]),
    output:
        report_file=config["output_directory"] + "/reports/taxon_completeness.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_taxon_completeness.tsv"
    run:
        assessments.assess_completeness(
            config["intermediate_directory"] + "/taxon/ids", input.input_compendia, output.report_file
        )


rule check_taxon:
    input:
        infile=config["output_directory"] + "/compendia/OrganismTaxon.txt",
    output:
        outfile=config["output_directory"] + "/reports/OrganismTaxon.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_taxon.tsv"
    run:
        assessments.assess(input.infile, output.outfile)


rule taxon:
    input:
        config["output_directory"] + "/reports/taxon_completeness.txt",
        synonyms=expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["taxon_outputs"]),
        reports=expand("{od}/reports/{ap}", od=config["output_directory"], ap=config["taxon_outputs"]),
    output:
        synonyms_gzipped=expand("{od}/synonyms/{ap}.gz", od=config["output_directory"], ap=config["taxon_outputs"]),
        x=config["output_directory"] + "/reports/taxon_done",
    benchmark:
        config["output_directory"] + "/benchmarks/taxon.tsv"
    run:
        util.gzip_files(input.synonyms)
        util.write_done(output.x)
