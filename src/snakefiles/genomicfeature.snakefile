import re

import src.createcompendia.genomicfeature as genomicfeature
import src.assess_compendia as assessments
import src.snakefiles.util as util


rule genomicfeature_ncit_ids:
    output:
        outfile=config["intermediate_directory"] + "/genomicfeature/ids/NCIT",
        # Outside ids/: check_genomicfeature_completeness reads every file in that directory as an ids file.
        metadata_yaml=config["intermediate_directory"] + "/genomicfeature/metadata-NCIT.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/genomicfeature_ncit_ids.tsv"
    retries: 3  # UberGraph sometimes fails mid-query.
    run:
        genomicfeature.write_ncit_ids(output.outfile, output.metadata_yaml)


rule genomicfeature_compendia:
    input:
        labels=os.path.join(config["download_directory"], "common", config["common"]["labels"][0]),
        synonyms=os.path.join(config["download_directory"], "common", config["common"]["synonyms"][0]),
        idlists=expand(
            "{dd}/genomicfeature/ids/{ap}", dd=config["intermediate_directory"], ap=config["genomicfeature_ids"]
        ),
        metadata_yamls=expand(
            "{dd}/genomicfeature/metadata-{ap}.yaml",
            dd=config["intermediate_directory"],
            ap=config["genomicfeature_ids"],
        ),
        icrdf_filename=config["download_directory"] + "/icRDF.tsv",
    output:
        expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["genomicfeature_outputs"]),
        temp(expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["genomicfeature_outputs"])),
        expand("{od}/metadata/{ap}.yaml", od=config["output_directory"], ap=config["genomicfeature_outputs"]),
    benchmark:
        config["output_directory"] + "/benchmarks/genomicfeature_compendia.tsv"
    run:
        genomicfeature.build_compendia(input.idlists, input.metadata_yamls, input.icrdf_filename)


rule check_genomicfeature_completeness:
    input:
        input_compendia=expand(
            "{od}/compendia/{ap}", od=config["output_directory"], ap=config["genomicfeature_outputs"]
        ),
    output:
        report_file=config["output_directory"] + "/reports/genomicfeature_completeness.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_genomicfeature_completeness.tsv"
    run:
        assessments.assess_completeness(
            config["intermediate_directory"] + "/genomicfeature/ids", input.input_compendia, output.report_file
        )


# One report per output. The wildcard is limited to genomicfeature_outputs so this rule cannot claim
# another pipeline's reports/<Type>.txt.
rule check_genomicfeature:
    input:
        infile=config["output_directory"] + "/compendia/{genomicfeature_output}",
    output:
        outfile=config["output_directory"] + "/reports/{genomicfeature_output}",
    benchmark:
        config["output_directory"] + "/benchmarks/check_genomicfeature_{genomicfeature_output}.tsv"
    wildcard_constraints:
        genomicfeature_output="|".join(re.escape(o) for o in config["genomicfeature_outputs"]),
    run:
        assessments.assess(input.infile, output.outfile)


rule genomicfeature:
    input:
        config["output_directory"] + "/reports/genomicfeature_completeness.txt",
        synonyms=expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["genomicfeature_outputs"]),
        reports=expand("{od}/reports/{ap}", od=config["output_directory"], ap=config["genomicfeature_outputs"]),
    output:
        synonyms_gzipped=expand(
            "{od}/synonyms/{ap}.gz", od=config["output_directory"], ap=config["genomicfeature_outputs"]
        ),
        x=config["output_directory"] + "/reports/genomicfeature_done",
    benchmark:
        config["output_directory"] + "/benchmarks/genomicfeature.tsv"
    run:
        util.gzip_files(input.synonyms)
        util.write_done(output.x)
