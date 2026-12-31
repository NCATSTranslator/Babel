import src.createcompendia.chemical_role as chemical_role
import src.createcompendia.chemicals as chemicals
import src.assess_compendia as assessments
import src.snakefiles.util as util

### ChemicalRole
#
# What a chemical does rather than what it is: ChEBI's role branch (CHEBI:50906), MeSH D27 descriptors in no other
# pipeline's tree, and the UMLS CUIs that follow those descriptors. See src/createcompendia/chemical_role.py.


rule chemical_role_chebi_ids:
    input:
        # Retired ChEBI IDs, which must not reach glom() (chemicals.read_chebi_replacements(), #1125).
        chebi_secondary_ids=config["download_directory"] + "/CHEBI/secondary_ids.tsv",
        chebi_compounds=config["download_directory"] + "/CHEBI/compounds.tsv",
    output:
        outfile=config["intermediate_directory"] + "/chemical_role/ids/CHEBI",
        metadata_yaml=config["intermediate_directory"] + "/chemical_role/metadata-CHEBI.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/chemical_role_chebi_ids.tsv"
    retries: 3  # UberGraph sometimes fails mid-query and needs a retry.
    run:
        chemical_role.write_chebi_ids(
            output.outfile, output.metadata_yaml, input.chebi_secondary_ids, input.chebi_compounds
        )


rule chemical_role_chebi_secondary_ids:
    # Not an ids file: rule chemical_role_compendia adds these through the property file, after each role. Rule
    # umls_mesh_ownership gives them to chemical role outright, so no chemical clique can take one as well.
    input:
        chebi_ids=config["intermediate_directory"] + "/chemical_role/ids/CHEBI",
        properties_jsonl_gz=[config["intermediate_directory"] + "/chemicals/properties/get_chebi_concord.jsonl.gz"],
    output:
        outfile=config["intermediate_directory"] + "/chemical_role/secondary_ids/CHEBI",
    benchmark:
        config["output_directory"] + "/benchmarks/chemical_role_chebi_secondary_ids.tsv"
    run:
        chemical_role.write_secondary_chebi_ids(input.chebi_ids, input.properties_jsonl_gz, output.outfile)


rule chemical_role_mesh_ids:
    input:
        infile=config["download_directory"] + "/MESH/mesh.nt",
        # Records with an NCBI Taxon registry number are left out of every pipeline but taxon (#1240).
        mesh_registry=config["download_directory"] + "/MESH/registry.tsv",
    output:
        outfile=config["intermediate_directory"] + "/chemical_role/ids/MESH",
    benchmark:
        config["output_directory"] + "/benchmarks/chemical_role_mesh_ids.tsv"
    run:
        chemical_role.write_mesh_ids(output.outfile, input.mesh_registry)


rule chemical_role_umls_ids:
    # Not chosen by MeSH ownership: rule umls_mesh_ownership reads this file and gives every CUI in it to chemical
    # role outright, so the other MeSH-owning pipelines drop them.
    input:
        mrconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        mrsty=config["download_directory"] + "/UMLS/MRSTY.RRF",
        mesh_ids=config["intermediate_directory"] + "/chemical_role/ids/MESH",
    output:
        outfile=config["intermediate_directory"] + "/chemical_role/ids/UMLS",
    benchmark:
        config["output_directory"] + "/benchmarks/chemical_role_umls_ids.tsv"
    run:
        chemical_role.write_umls_ids(input.mrconso, input.mrsty, input.mesh_ids, output.outfile)


### Concords


rule get_chemical_role_umls_relationships:
    input:
        mrconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        infile=config["intermediate_directory"] + "/chemical_role/ids/UMLS",
    output:
        outfile=config["intermediate_directory"] + "/chemical_role/concords/UMLS",
        metadata_yaml=config["intermediate_directory"] + "/chemical_role/concords/metadata-UMLS.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_chemical_role_umls_relationships.tsv"
    run:
        chemical_role.build_umls_relationships(input.mrconso, input.infile, output.outfile, output.metadata_yaml)


rule get_chemical_role_wikidata_relationships:
    input:
        chebi_ids=config["intermediate_directory"] + "/chemical_role/ids/CHEBI",
        mesh_ids=config["intermediate_directory"] + "/chemical_role/ids/MESH",
        # Retired ChEBI IDs, which must not reach glom() (chemicals.read_chebi_replacements(), #1125).
        chebi_secondary_ids=config["download_directory"] + "/CHEBI/secondary_ids.tsv",
        chebi_compounds=config["download_directory"] + "/CHEBI/compounds.tsv",
    output:
        outfile=config["intermediate_directory"] + "/chemical_role/concords/wikidata_mesh_chebi",
        metadata_yaml=config["intermediate_directory"] + "/chemical_role/concords/metadata-wikidata_mesh_chebi.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_chemical_role_wikidata_relationships.tsv"
    retries: 3  # Wikidata's SPARQL endpoint occasionally times out.
    run:
        chemical_role.build_wikidata_relationships(
            input.chebi_ids,
            input.mesh_ids,
            output.outfile,
            output.metadata_yaml,
            input.chebi_secondary_ids,
            input.chebi_compounds,
        )


rule get_chemical_role_chebi_relationships:
    input:
        chebi_ids=config["intermediate_directory"] + "/chemical_role/ids/CHEBI",
        # Written by the chemicals pipeline's get_chebi_concord for every ChEBI entry, roles included.
        chebi_concord=config["intermediate_directory"] + "/chemicals/concords/CHEBI",
    output:
        outfile=config["intermediate_directory"] + "/chemical_role/concords/CHEBI",
        metadata_yaml=config["intermediate_directory"] + "/chemical_role/concords/metadata-CHEBI.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_chemical_role_chebi_relationships.tsv"
    run:
        chemical_role.build_chebi_relationships(
            input.chebi_ids, input.chebi_concord, output.outfile, output.metadata_yaml
        )


rule chemical_role_manual_concord:
    # How to write a row of this file, and what one really merges: input_data/manual_concords/README.md.
    input:
        infile=config["input_directory"] + "/manual_concords/chemical_role.txt",
        idlists=expand(
            "{dd}/chemical_role/ids/{ap}", dd=config["intermediate_directory"], ap=config["chemical_role_ids"]
        ),
    output:
        outfile=config["intermediate_directory"] + "/chemical_role/concords/Manual",
        metadata_yaml=config["intermediate_directory"] + "/chemical_role/concords/metadata-Manual.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/chemical_role_manual_concord.tsv"
    run:
        chemical_role.build_manual_relationships(input.infile, input.idlists, output.outfile, output.metadata_yaml)


rule chemical_role_compendia:
    input:
        labels=expand("{dd}/{ap}/labels", dd=config["download_directory"], ap=config["chemical_role_labels"]),
        synonyms=expand("{dd}/{ap}/synonyms", dd=config["download_directory"], ap=config["chemical_role_synonyms"]),
        concords=expand(
            "{dd}/chemical_role/concords/{cc}",
            dd=config["intermediate_directory"],
            cc=config["chemical_role_concords"],
        ),
        metadata_yamls=expand(
            "{dd}/chemical_role/concords/metadata-{cc}.yaml",
            dd=config["intermediate_directory"],
            cc=config["chemical_role_concords"],
        )
        + [config["intermediate_directory"] + "/chemical_role/metadata-CHEBI.yaml"],
        idlists=expand(
            "{dd}/chemical_role/ids/{ap}", dd=config["intermediate_directory"], ap=config["chemical_role_ids"]
        ),
        icrdf_filename=config["download_directory"] + "/icRDF.tsv",
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
        # ChEBI secondary IDs, written by the chemicals pipeline's get_chebi_concord for every ChEBI entry,
        # roles included; without it, a ChEBI role's secondary IDs stop normalizing once it moves here.
        properties_jsonl_gz=[config["intermediate_directory"] + "/chemicals/properties/get_chebi_concord.jsonl.gz"],
        # For the names of ChEBI entries newer than UberGraph's copy of ChEBI (chemicals.read_missing_chebi_labels()).
        chebi_labels=config["download_directory"] + "/CHEBI/labels",
        chebi_secondary_ids=config["download_directory"] + "/CHEBI/secondary_ids.tsv",
        chebi_compounds=config["download_directory"] + "/CHEBI/compounds.tsv",
    output:
        expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["chemical_role_outputs"]),
        temp(expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["chemical_role_outputs"])),
        output_metadata=expand(
            "{od}/metadata/{ap}.yaml", od=config["output_directory"], ap=config["chemical_role_outputs"]
        ),
    benchmark:
        config["output_directory"] + "/benchmarks/chemical_role_compendia.tsv"
    params:
        # Rerun triggers only: see get_write_compendium_config() in src/snakefiles/util.py.
        **util.get_write_compendium_config(config),
        # Rerun trigger only: see anatomy_unique_prefixes in config.yaml.
        unique_prefixes=config["chemical_role_unique_prefixes"],
        # Rerun trigger only: see chemical_role_extra_prefixes_by_biolink_class in config.yaml.
        extra_prefixes=config["chemical_role_extra_prefixes_by_biolink_class"],
    run:
        chemical_role.build_compendia(
            input.concords,
            input.metadata_yamls,
            input.idlists,
            input.icrdf_filename,
            mesh_ownership=input.mesh_ownership,
            labels=chemicals.read_missing_chebi_labels(
                input.chebi_labels, input.chebi_secondary_ids, input.chebi_compounds
            ),
            properties_jsonl_gz_files=input.properties_jsonl_gz,
        )


rule check_chemical_role_completeness:
    input:
        input_compendia=expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["chemical_role_outputs"]),
    output:
        report_file=config["output_directory"] + "/reports/chemical_role_completeness.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_chemical_role_completeness.tsv"
    run:
        assessments.assess_completeness(
            config["intermediate_directory"] + "/chemical_role/ids", input.input_compendia, output.report_file
        )


rule check_chemical_role:
    input:
        infile=config["output_directory"] + "/compendia/ChemicalRole.txt",
    output:
        outfile=config["output_directory"] + "/reports/ChemicalRole.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_chemical_role.tsv"
    run:
        assessments.assess(input.infile, output.outfile)


rule chemical_role:
    input:
        config["output_directory"] + "/reports/chemical_role_completeness.txt",
        synonyms=expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["chemical_role_outputs"]),
        reports=expand("{od}/reports/{ap}", od=config["output_directory"], ap=config["chemical_role_outputs"]),
    output:
        synonyms_gzipped=expand(
            "{od}/synonyms/{ap}.gz", od=config["output_directory"], ap=config["chemical_role_outputs"]
        ),
        x=config["output_directory"] + "/reports/chemical_role_done",
    benchmark:
        config["output_directory"] + "/benchmarks/chemical_role.tsv"
    run:
        util.gzip_files(input.synonyms)
        util.write_done(output.x)
