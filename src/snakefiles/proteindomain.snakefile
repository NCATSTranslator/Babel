import src.createcompendia.proteindomain as proteindomain
import src.assess_compendia as assessments
import src.snakefiles.util as util


rule proteindomain_ncit_ids:
    output:
        outfile=config["intermediate_directory"] + "/proteindomain/ids/NCIT",
        # Outside ids/: check_proteindomain_completeness reads every file in that directory as an ids file.
        metadata_yaml=config["intermediate_directory"] + "/proteindomain/metadata-NCIT.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/proteindomain_ncit_ids.tsv"
    retries: 3  # UberGraph sometimes fails mid-query.
    run:
        proteindomain.write_ncit_ids(output.outfile, output.metadata_yaml)


rule proteindomain_compendia:
    input:
        labels=os.path.join(config["download_directory"], "common", config["common"]["labels"][0]),
        synonyms=os.path.join(config["download_directory"], "common", config["common"]["synonyms"][0]),
        idlists=expand(
            "{dd}/proteindomain/ids/{ap}", dd=config["intermediate_directory"], ap=config["proteindomain_ids"]
        ),
        metadata_yamls=expand(
            "{dd}/proteindomain/metadata-{ap}.yaml",
            dd=config["intermediate_directory"],
            ap=config["proteindomain_ids"],
        ),
        icrdf_filename=config["download_directory"] + "/icRDF.tsv",
    output:
        expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["proteindomain_outputs"]),
        temp(expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["proteindomain_outputs"])),
        expand("{od}/metadata/{ap}.yaml", od=config["output_directory"], ap=config["proteindomain_outputs"]),
    benchmark:
        config["output_directory"] + "/benchmarks/proteindomain_compendia.tsv"
    run:
        proteindomain.build_compendia(input.idlists, input.metadata_yamls, input.icrdf_filename)


rule check_proteindomain_completeness:
    input:
        input_compendia=expand(
            "{od}/compendia/{ap}", od=config["output_directory"], ap=config["proteindomain_outputs"]
        ),
    output:
        report_file=config["output_directory"] + "/reports/proteindomain_completeness.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_proteindomain_completeness.tsv"
    run:
        assessments.assess_completeness(
            config["intermediate_directory"] + "/proteindomain/ids", input.input_compendia, output.report_file
        )


rule check_proteindomain:
    input:
        infile=config["output_directory"] + "/compendia/ProteinDomain.txt",
    output:
        outfile=config["output_directory"] + "/reports/ProteinDomain.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_proteindomain.tsv"
    run:
        assessments.assess(input.infile, output.outfile)


rule proteindomain:
    input:
        config["output_directory"] + "/reports/proteindomain_completeness.txt",
        synonyms=expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["proteindomain_outputs"]),
        reports=expand("{od}/reports/{ap}", od=config["output_directory"], ap=config["proteindomain_outputs"]),
    output:
        synonyms_gzipped=expand(
            "{od}/synonyms/{ap}.gz", od=config["output_directory"], ap=config["proteindomain_outputs"]
        ),
        x=config["output_directory"] + "/reports/proteindomain_done",
    benchmark:
        config["output_directory"] + "/benchmarks/proteindomain.tsv"
    run:
        util.gzip_files(input.synonyms)
        util.write_done(output.x)
