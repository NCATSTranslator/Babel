import src.createcompendia.drugchemical as drugchemical
import src.synonyms.synonymconflation as synonymconflation
import src.snakefiles.util as util
from src.metadata.provenance import write_concord_metadata

### Drug / Chemical


# Trivial done-marker rule runs locally so it doesn't consume a SLURM slot.
localrules:
    drugchemical,


rule rxnorm_relationships:
    input:
        rxnconso=config["download_directory"] + "/RxNorm/RXNCONSO.RRF",
        rxnrel=config["download_directory"] + "/RxNorm/RXNREL.RRF",
    output:
        outfile_concords=config["intermediate_directory"] + "/drugchemical/concords/RXNORM",
        metadata_yaml=config["intermediate_directory"] + "/drugchemical/concords/metadata-RXNORM.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/rxnorm_relationships.tsv"
    run:
        drugchemical.build_rxnorm_relationships(
            input.rxnconso, input.rxnrel, output.outfile_concords, output.metadata_yaml
        )


rule umls_relationships:
    input:
        umlsconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        umlsrel=config["download_directory"] + "/UMLS/MRREL.RRF",
    output:
        outfile_concords=config["intermediate_directory"] + "/drugchemical/concords/UMLS",
        metadata_yaml=config["intermediate_directory"] + "/drugchemical/concords/metadata-UMLS.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/umls_relationships.tsv"
    run:
        drugchemical.build_rxnorm_relationships(
            input.umlsconso, input.umlsrel, output.outfile_concords, output.metadata_yaml
        )


rule pubchem_rxnorm_relationships:
    input:
        infile=config["download_directory"] + "/PUBCHEM.COMPOUND/RXNORM.json",
    output:
        outfile_concords=config["intermediate_directory"] + "/drugchemical/concords/PUBCHEM_RXNORM",
        metadata_yaml=config["intermediate_directory"] + "/drugchemical/concords/metadata-PUBCHEM_RXNORM.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/pubchem_rxnorm_relationships.tsv"
    run:
        drugchemical.build_pubchem_relationships(input.infile, output.outfile_concords, output.metadata_yaml)


rule drugchemical_conflation:
    input:
        drug_compendium=config["output_directory"] + "/compendia/" + "Drug.txt",
        chemical_compendia=expand("{do}/compendia/{co}", do=config["output_directory"], co=config["chemical_outputs"]),
        rxnorm_concord=config["intermediate_directory"] + "/drugchemical/concords/RXNORM",
        rxnorm_metadata=config["intermediate_directory"] + "/drugchemical/concords/metadata-RXNORM.yaml",
        umls_concord=config["intermediate_directory"] + "/drugchemical/concords/UMLS",
        umls_metadata=config["intermediate_directory"] + "/drugchemical/concords/metadata-UMLS.yaml",
        pubchem_concord=config["intermediate_directory"] + "/drugchemical/concords/PUBCHEM_RXNORM",
        pubchem_metadata=config["intermediate_directory"] + "/drugchemical/concords/metadata-PUBCHEM_RXNORM.yaml",
        drugchemical_manual_concord=config["input_directory"] + "/manual_concords/drugchemical.tsv",
        icrdf_filename=config["download_directory"] + "/icRDF.tsv",
    output:
        outfile=config["output_directory"] + "/conflation/DrugChemical.txt",
        metadata_yaml=config["output_directory"] + "/metadata/DrugChemical.yaml",
        exclusions=config["output_directory"] + "/reports/drugchemical/excluded_pairs.tsv.gz",
    benchmark:
        config["output_directory"] + "/benchmarks/drugchemical_conflation.tsv"
    resources:
        # Peaked at 57.0 GiB = 61.2 GB on both babel-1.17 and 2026jul22 (see docs/tools/Resources.md),
        # i.e. 96% of 64 GB -- raised a bucket rather than run the next release that close to an OOM.
        mem="96G",
    params:
        # Rerun trigger only: see anatomy_unique_prefixes in config.yaml.
        unique_prefixes=config["drugchemical_unique_prefixes"],
        # Rerun triggers only: build_conflation() reads both, the second through InformationContentFactory.
        biolink_version=config["biolink_version"],
        ubergraph_iri_stem_to_prefix_map=config["ubergraph_iri_stem_to_prefix_map"],
    run:
        drugchemical.build_conflation(
            input.drugchemical_manual_concord,
            input.rxnorm_concord,
            input.umls_concord,
            input.pubchem_concord,
            input.drug_compendium,
            input.chemical_compendia,
            input.icrdf_filename,
            output.outfile,
            input_metadata_yamls=[input.rxnorm_metadata, input.umls_metadata, input.pubchem_metadata],
            output_metadata_yaml=output.metadata_yaml,
            exclusions_outfilename=output.exclusions,
        )


rule drugchemical_conflated_synonyms:
    input:
        drugchemical_conflation=[config["output_directory"] + "/conflation/DrugChemical.txt"],
        chemical_compendia=expand("{do}/compendia/{co}", do=config["output_directory"], co=config["chemical_outputs"]),
        chemical_synonyms_gz=expand(
            "{do}/synonyms/{co}.gz", do=config["output_directory"], co=config["chemical_outputs"]
        ),
    output:
        drugchemical_conflated_gz=config["output_directory"] + "/synonyms/DrugChemicalConflated.txt.gz",
    benchmark:
        config["output_directory"] + "/benchmarks/drugchemical_conflated_synonyms.tsv"
    resources:
        # 2.7h on 2026jul22; 6h left the remaining-time estimate misleading.
        runtime="4h",
    run:
        synonymconflation.conflate_synonyms(
            input.chemical_synonyms_gz,
            input.chemical_compendia,
            input.drugchemical_conflation,
            output.drugchemical_conflated_gz,
        )


rule drugchemical:
    input:
        config["output_directory"] + "/conflation/DrugChemical.txt",
        config["output_directory"] + "/synonyms/DrugChemicalConflated.txt.gz",
    output:
        done=config["output_directory"] + "/reports/drugchemical_done",
    run:
        util.write_done(output.done)
