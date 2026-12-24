import src.createcompendia.diseasephenotype as diseasephenotype
import src.assess_compendia as assessments
import src.snakefiles.util as util
import src.datahandlers.hp as hp
import src.datahandlers.orphanet as orphanet
from src.metadata.provenance import write_concord_metadata
from src.model.intermediates import parse_concord_line

### Disease / Phenotypic Feature


# SNOMEDCT will not have an independent list
# MEDDRA will not have an independent list
# They will only have identifiers that enter via links in UMLS


rule disease_mondo_ids:
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/MONDO",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_mondo_ids.tsv"
    run:
        diseasephenotype.write_mondo_ids(output.outfile)


rule disease_doid_ids:
    input:
        infile=config["download_directory"] + "/DOID/labels",
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/DOID",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_doid_ids.tsv"
    shell:
        #This one is a simple enough transform to do with awk
        "awk '{{print $1\"\tbiolink:Disease\"}}' {input.infile} > {output.outfile}"


rule disease_orphanet_ids:
    input:
        infile=config["download_directory"] + "/ORDO/labels",
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/ORDO",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_orphanet_ids.tsv"
    shell:
        #This one is a simple enough transform to do with awk
        "awk '{{print $1\"\tbiolink:Disease\"}}' {input.infile} > {output.outfile}"


rule disease_gard_ids:
    # Every GARD term is a rare disease; the ids file is a simple transform of the labels file,
    # mirroring the DOID/Orphanet ids rules.
    input:
        infile=config["download_directory"] + "/GARD/labels",
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/GARD",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_gard_ids.tsv"
    shell:
        #This one is a simple enough transform to do with awk
        "awk '{{print $1\"\tbiolink:Disease\"}}' {input.infile} > {output.outfile}"


rule disease_efo_ids:
    input:
        efo_owl_file_path=config["download_directory"] + "/EFO/efo.owl",
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/EFO",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_efo_ids.tsv"
    run:
        diseasephenotype.write_efo_ids(input.efo_owl_file_path, output.outfile)


rule disease_ncit_ids:
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/NCIT",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_ncit_ids.tsv"
    run:
        diseasephenotype.write_ncit_ids(output.outfile)


rule disease_mesh_ids:
    input:
        infile=config["download_directory"] + "/MESH/mesh.nt",
        # Records with an NCBI Taxon registry number are left to taxon (#1240).
        mesh_registry=config["download_directory"] + "/MESH/registry.tsv",
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/MESH",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_mesh_ids.tsv"
    run:
        diseasephenotype.write_mesh_ids(output.outfile, input.mesh_registry)


rule disease_umls_ids:
    input:
        badumls=config["input_directory"] + "/badumls",
        mrsty=config["download_directory"] + "/UMLS/MRSTY.RRF",
        umls_labels=config["download_directory"] + "/UMLS/labels",
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/UMLS",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_umls_ids.tsv"
    run:
        diseasephenotype.write_umls_ids(
            input.mrsty,
            output.outfile,
            input.badumls,
            umls_labels=input.umls_labels,
            mesh_ownership=input.mesh_ownership,
        )


rule disease_hp_ids:
    # The location of the RRFs is known to the guts, but should probably come out here.
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/HP",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_hp_ids.tsv"
    retries: 3  # Ubergraph sometimes fails mid-download; per-request retry-with-backoff lives in TripleStore.
    run:
        diseasephenotype.write_hp_ids(output.outfile)


rule disease_mp_ids:
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/MP",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_mp_ids.tsv"
    retries: 3  # Ubergraph sometimes fails mid-download; per-request retry-with-backoff lives in TripleStore.
    run:
        diseasephenotype.write_mp_ids(output.outfile)


rule disease_hp_taxa:
    # Every HP phenotype we ingest describes a human; tag each with NCBITaxon:9606 (Homo sapiens).
    # Derived from the ids file so the taxa cover exactly the ingested identifiers.
    input:
        idfile=config["intermediate_directory"] + "/disease/ids/HP",
    output:
        outfile=config["download_directory"] + "/HP/taxa",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_hp_taxa.tsv"
    params:
        # A param, so that changing this taxon in disease_phenotype_taxa rewrites the file.
        taxon=config["disease_phenotype_taxa"]["HP"],
    run:
        diseasephenotype.write_phenotype_taxa(input.idfile, params.taxon, output.outfile)


rule disease_mp_taxa:
    # Every MP phenotype describes a mammal; tag each with NCBITaxon:40674 (Mammalia).
    input:
        idfile=config["intermediate_directory"] + "/disease/ids/MP",
    output:
        outfile=config["download_directory"] + "/MP/taxa",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_mp_taxa.tsv"
    params:
        # A param, so that changing this taxon in disease_phenotype_taxa rewrites the file.
        taxon=config["disease_phenotype_taxa"]["MP"],
    run:
        diseasephenotype.write_phenotype_taxa(input.idfile, params.taxon, output.outfile)


rule disease_mondo_taxa:
    # MONDO's own in_taxon assertions, reduced to the most specific taxon per term: NCBITaxon:9606
    # for human diseases, the species for species-specific animal diseases, nothing for
    # cross-species grouping classes. A term's own taxon beats an inherited one. Restricted to the ids
    # file so it covers exactly the ingested ids; raises on an empty or incomplete UberGraph answer.
    input:
        idfile=config["intermediate_directory"] + "/disease/ids/MONDO",
    output:
        outfile=config["download_directory"] + "/MONDO/taxa",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_mondo_taxa.tsv"
    retries: 3  # Ubergraph sometimes fails mid-download; per-request retry-with-backoff lives in TripleStore.
    run:
        diseasephenotype.write_mondo_taxa(input.idfile, output.outfile)


rule disease_omim_ids:
    input:
        infile=config["download_directory"] + "/OMIM/mim2gene.txt",
    output:
        outfile=config["intermediate_directory"] + "/disease/ids/OMIM",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_omim_ids.tsv"
    run:
        diseasephenotype.write_omim_ids(input.infile, output.outfile)


### Concords


rule get_disease_obo_relationships:
    output:
        config["intermediate_directory"] + "/disease/concords/MONDO",
        config["intermediate_directory"] + "/disease/concords/MONDO_close",
        config["intermediate_directory"] + "/disease/concords/MONDO_GARD",
        config["intermediate_directory"] + "/disease/concords/HP",
        config["intermediate_directory"] + "/disease/concords/MP",
        mondo_metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-MONDO.yaml",
        mondo_close_metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-MONDO_close.yaml",
        mondo_gard_metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-MONDO_GARD.yaml",
        hp_metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-HP.yaml",
        mp_metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-MP.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_disease_obo_relationships.tsv"
    retries: 3  # Ubergraph sometimes fails mid-download; per-request retry-with-backoff lives in TripleStore.
    run:
        diseasephenotype.build_disease_obo_relationships(
            config["intermediate_directory"] + "/disease/concords",
            {
                "MONDO": output.mondo_metadata_yaml,
                "MONDO_close": output.mondo_close_metadata_yaml,
                "MONDO_GARD": output.mondo_gard_metadata_yaml,
                "HP": output.hp_metadata_yaml,
                "MP": output.mp_metadata_yaml,
            },
        )


rule get_disease_efo_relationships:
    input:
        efo_owl_file_path=config["download_directory"] + "/EFO/efo.owl",
        infile=config["intermediate_directory"] + "/disease/ids/EFO",
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/EFO",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-EFO.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_disease_efo_relationships.tsv"
    run:
        diseasephenotype.build_disease_efo_relationships(
            input.efo_owl_file_path, input.infile, output.outfile, output.metadata_yaml
        )


rule get_disease_umls_relationships:
    input:
        mrconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        infile=config["intermediate_directory"] + "/disease/ids/UMLS",
        omim=config["intermediate_directory"] + "/disease/ids/OMIM",
        ncit=config["intermediate_directory"] + "/disease/ids/NCIT",
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/UMLS",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-UMLS.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_disease_umls_relationships.tsv"
    run:
        diseasephenotype.build_disease_umls_relationships(
            input.mrconso, input.infile, output.outfile, input.omim, input.ncit, output.metadata_yaml
        )


# The unclaimed Finding CUIs that hold an HP term's preferred term (#1493), then the MedDRA codes of the CUIs
# disease_umls_ids leaves out (#1169). disease_compendia attaches each to the clique its anchor reaches through another
# concord and never merges cliques with them, so this file is not in disease_concords.
rule get_disease_umls_followers:
    input:
        mrconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        mrsty=config["download_directory"] + "/UMLS/MRSTY.RRF",
        infile=config["intermediate_directory"] + "/disease/ids/UMLS",
        badumls=config["input_directory"] + "/badumls",
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/UMLS_followers",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-UMLS_followers.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_disease_umls_followers.tsv"
    run:
        diseasephenotype.build_disease_umls_followers(
            input.mrconso, input.mrsty, input.infile, input.badumls, output.outfile, output.metadata_yaml
        )


rule get_disease_doid_relationships:
    input:
        infile=config["download_directory"] + "/DOID/doid.json",
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/DOID",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-DOID.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_disease_doid_relationships.tsv"
    run:
        diseasephenotype.build_disease_doid_relationships(input.infile, output.outfile, output.metadata_yaml)


rule disease_manual_concord:
    # How to write a row of this file, and what one really merges: input_data/manual_concords/README.md.
    input:
        infile="input_data/manual_concords/disease.txt",
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/Manual",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-Manual.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_manual_concord.tsv"
    run:
        count_manual_concords = 0
        with open(input.infile, "r") as inp, open(output.outfile, "w") as outp:
            for line_number, line in enumerate(inp, start=1):
                # Skip blank lines and '#' comments, which only the hand-curated file has.
                if line.strip() == "" or line.lstrip().startswith("#"):
                    continue
                # Every other line must be a valid concord row by the same rule every concord reader
                # applies, so a curation mistake is reported against input_data/, not the copy.
                subject, predicate, obj = parse_concord_line(line, input.infile, line_number)
                outp.write(f"{subject}\t{predicate}\t{obj}\n")
                count_manual_concords += 1
        write_concord_metadata(
            output.metadata_yaml,
            name="Manual Disease/Phenotype Concords",
            description="Manually curated Disease/Phenotype cross-references from the Babel repository",
            sources=[
                {
                    "name": "Babel repository",
                    "url": "https://github.com/NCATSTranslator/Babel",
                }
            ],
            url="https://github.com/NCATSTranslator/Babel/blob/main/input_data/manual_concords/disease.txt",
            concord_filename=output.outfile,
        )


rule get_hp_snomedct_sources:
    # The two frozen files HP's SNOMED CT xrefs are read from since HP 2026-09-01 dropped them (#1203); see
    # disease_hp_snomedct in config.yaml. A file already downloaded is kept if it has the pinned SHA-256.
    output:
        curated=config["download_directory"] + "/HP/snomedct/hpo-snomed.sssom.tsv",
        legacy_hp=config["download_directory"] + "/HP/snomedct/hp-legacy.obo",
    benchmark:
        config["output_directory"] + "/benchmarks/get_hp_snomedct_sources.tsv"
    retries: 3  # In case a server is unreachable for longer than download_url() retries for.
    params:
        # Params, so that moving either pin retriggers the download.
        curated=config["disease_hp_snomedct"]["curated"],
        legacy_hp=config["disease_hp_snomedct"]["legacy_hp"],
    run:
        hp.pull_hp_snomedct_sources(params.curated, params.legacy_hp, output.curated, output.legacy_hp)


rule disease_hp_snomedct_concord:
    # HP's SNOMED CT concepts, which concords/HP no longer has: diseasephenotype.build_hp_snomedct_concord().
    input:
        curated=config["download_directory"] + "/HP/snomedct/hpo-snomed.sssom.tsv",
        legacy_hp=config["download_directory"] + "/HP/snomedct/hp-legacy.obo",
        hp_ids=config["intermediate_directory"] + "/disease/ids/HP",
        # A code any of these names stays anatomy's, so it is left out (build_hp_snomedct_concord() says why).
        anatomy_concords=expand(
            "{dd}/anatomy/concords/{ap}", dd=config["intermediate_directory"], ap=config["anatomy_concords"]
        ),
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/HP_SNOMEDCT",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-HP_SNOMEDCT.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_hp_snomedct_concord.tsv"
    params:
        # The URLs are recorded in the concord's metadata.
        curated_url=config["disease_hp_snomedct"]["curated"]["url"],
        legacy_url=config["disease_hp_snomedct"]["legacy_hp"]["url"],
    run:
        diseasephenotype.build_hp_snomedct_concord(
            input.curated,
            input.legacy_hp,
            input.hp_ids,
            output.outfile,
            output.metadata_yaml,
            anatomy_concords=input.anatomy_concords,
            curated_url=params.curated_url,
            legacy_url=params.legacy_url,
        )


rule disease_orphanet_legacy_concord:
    # Pairs each ORDO:Orphanet_<n> with the orphanet:<n> Babel shipped before Biolink v4.4.5, so clients still
    # sending the old form normalize (#1185); orphanet.write_legacy_concord() says why it can only add an alias.
    input:
        ids=config["intermediate_directory"] + "/disease/ids/ORDO",
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/ORDO_legacy",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-ORDO_legacy.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_orphanet_legacy_concord.tsv"
    run:
        orphanet.write_legacy_concord(input.ids, output.outfile)
        write_concord_metadata(
            output.metadata_yaml,
            name="Orphanet legacy CURIEs",
            description=(
                "Each Orphanet identifier in ids/ORDO paired with its pre-Biolink-v4.4.5 spelling, orphanet:<n>, "
                "by orphanet.write_legacy_concord()."
            ),
            sources=[{"type": "Babel", "name": "ids/ORDO", "filename": input.ids}],
            concord_filename=output.outfile,
        )


rule disease_efo_label_concord:
    # EFO's disease classes are concorded through their exactMatches only, and few have one, so most would ship as
    # single-identifier cliques beside an existing clique with the same label. This links each of them to an
    # identically labelled identifier -- see docs/sources/EFO/label-matches/README.md and build_efo_label_concord().
    input:
        efo_ids=config["intermediate_directory"] + "/disease/ids/EFO",
        efo_labels=config["download_directory"] + "/EFO/labels",
        match_ids=expand(
            "{dd}/disease/ids/{ap}",
            dd=config["intermediate_directory"],
            ap=config["disease_efo_label_match_prefixes"],
        ),
        match_labels=expand(
            "{dd}/{ap}/labels",
            dd=config["download_directory"],
            ap=config["disease_efo_label_match_prefixes"],
        ),
        # Every disease concord but this one and GARD_label, which reads this one's output.
        other_concords=expand(
            "{dd}/disease/concords/{ap}",
            dd=config["intermediate_directory"],
            ap=[concord for concord in config["disease_concords"] if concord not in ("EFO_label", "GARD_label")],
        ),
        bad_matches="input_data/efo_label_badxrefs.txt",
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/EFO_label",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-EFO_label.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_efo_label_concord.tsv"
    run:
        diseasephenotype.build_efo_label_concord(
            input.efo_ids,
            input.efo_labels,
            input.match_ids,
            input.match_labels,
            input.other_concords,
            input.bad_matches,
            output.outfile,
            output.metadata_yaml,
        )


rule disease_gard_label_concord:
    # GARD publishes no cross-references, so the ~277 registry terms MONDO and DOID do not map
    # would otherwise ship as single-identifier cliques duplicating concepts Babel already names.
    # This links each of them to an identically labelled identifier -- see
    # docs/sources/GARD/label-matches/README.md and build_gard_label_concord()'s docstring.
    input:
        gard_labels=config["download_directory"] + "/GARD/labels",
        match_ids=expand(
            "{dd}/disease/ids/{ap}",
            dd=config["intermediate_directory"],
            ap=config["disease_gard_label_match_prefixes"],
        ),
        match_labels=expand(
            "{dd}/{ap}/labels",
            dd=config["download_directory"],
            ap=config["disease_gard_label_match_prefixes"],
        ),
        # Every OTHER disease concord: a GARD id any of them names is left alone. Derived from the
        # config list rather than naming MONDO_GARD and DOID, so a source that starts emitting GARD
        # xrefs is covered without editing this rule.
        other_concords=expand(
            "{dd}/disease/concords/{ap}",
            dd=config["intermediate_directory"],
            ap=[concord for concord in config["disease_concords"] if concord != "GARD_label"],
        ),
    output:
        outfile=config["intermediate_directory"] + "/disease/concords/GARD_label",
        metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-GARD_label.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/disease_gard_label_concord.tsv"
    run:
        diseasephenotype.build_gard_label_concord(
            input.gard_labels,
            input.match_ids,
            input.match_labels,
            input.other_concords,
            output.outfile,
            output.metadata_yaml,
        )


rule disease_compendia:
    input:
        bad_doid_xrefs="input_data/doid_badxrefs.txt",
        bad_efo_xrefs="input_data/efo_badxrefs.txt",
        bad_hpo_xrefs="input_data/badHPx.txt",
        bad_mondo_xrefs="input_data/mondo_badxrefs.txt",
        bad_mp_xrefs="input_data/mp_badxrefs.txt",
        bad_umls_xrefs="input_data/umls_badxrefs.txt",
        close_matches=config["intermediate_directory"] + "/disease/concords/MONDO_close",
        umls_followers=config["intermediate_directory"] + "/disease/concords/UMLS_followers",
        umls_followers_metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-UMLS_followers.yaml",
        # Attached like UMLS_followers, not glommed, so it isn't in disease_concords either.
        hp_snomedct=config["intermediate_directory"] + "/disease/concords/HP_SNOMEDCT",
        hp_snomedct_metadata_yaml=config["intermediate_directory"] + "/disease/concords/metadata-HP_SNOMEDCT.yaml",
        labels=expand("{dd}/{ap}/labels", dd=config["download_directory"], ap=config["disease_labelsandsynonyms"]),
        synonyms=expand("{dd}/{ap}/synonyms", dd=config["download_directory"], ap=config["disease_labelsandsynonyms"]),
        concords=expand(
            "{dd}/disease/concords/{ap}", dd=config["intermediate_directory"], ap=config["disease_concords"]
        ),
        metadata_yamls=expand(
            "{dd}/disease/concords/metadata-{ap}.yaml",
            dd=config["intermediate_directory"],
            ap=config["disease_concords"],
        ),
        # Records which Orphanet release the labels came from; Orphanet has no concord to carry it.
        orphanet_metadata_yaml=config["download_directory"] + "/ORDO/metadata.yaml",
        idlists=expand("{dd}/disease/ids/{ap}", dd=config["intermediate_directory"], ap=config["disease_ids"]),
        # Per-prefix taxa files (read by TaxonFactory in write_compendium to set each
        # identifier's `t` field); declared here so they exist before the compendium is built.
        taxa=expand(
            "{dd}/{ap}/taxa",
            dd=config["download_directory"],
            ap=[*config["disease_phenotype_taxa"], *config["disease_asserted_taxa"]],
        ),
        icrdf_filename=config["download_directory"] + "/icRDF.tsv",
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    output:
        expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["disease_outputs"]),
        temp(expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["disease_outputs"])),
        expand("{od}/metadata/{ap}.yaml", od=config["output_directory"], ap=config["disease_outputs"]),
    benchmark:
        config["output_directory"] + "/benchmarks/disease_compendia.tsv"
    params:
        # Rerun triggers only: see get_write_compendium_config() in src/snakefiles/util.py.
        **util.get_write_compendium_config(config),
        # Rerun trigger only: see anatomy_unique_prefixes in config.yaml.
        unique_prefixes=config["disease_unique_prefixes"],
    run:
        # A new prefix's bad-xref file must be registered HERE (as a rule input above and a key
        # in this dict) and in diseasephenotype.DEFAULT_BAD_XREFS. A key that matches no concord
        # basename (a typo, or the two dicts drifting) is caught by compute_cliques_for_impact_report().
        diseasephenotype.build_compendium(
            input.concords,
            [
                *input.metadata_yamls,
                input.orphanet_metadata_yaml,
                input.umls_followers_metadata_yaml,
                input.hp_snomedct_metadata_yaml,
            ],
            input.idlists,
            input.close_matches,
            {
                "DOID": input.bad_doid_xrefs,
                "EFO": input.bad_efo_xrefs,
                "HP": input.bad_hpo_xrefs,
                "MONDO": input.bad_mondo_xrefs,
                "MP": input.bad_mp_xrefs,
                "UMLS": input.bad_umls_xrefs,
            },
            input.icrdf_filename,
            mesh_ownership=input.mesh_ownership,
            followers=input.umls_followers,
            hp_snomedct=input.hp_snomedct,
        )


rule check_disease_completeness:
    input:
        input_compendia=expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["disease_outputs"]),
    output:
        report_file=config["output_directory"] + "/reports/disease_completeness.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_disease_completeness.tsv"
    run:
        assessments.assess_completeness(
            config["intermediate_directory"] + "/disease/ids", input.input_compendia, output.report_file
        )


rule check_disease:
    input:
        infile=config["output_directory"] + "/compendia/Disease.txt",
    output:
        outfile=config["output_directory"] + "/reports/Disease.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_disease.tsv"
    run:
        assessments.assess(input.infile, output.outfile)


rule check_phenotypic_feature:
    input:
        infile=config["output_directory"] + "/compendia/PhenotypicFeature.txt",
    output:
        outfile=config["output_directory"] + "/reports/PhenotypicFeature.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_phenotypic_feature.tsv"
    run:
        assessments.assess(input.infile, output.outfile)


rule disease:
    input:
        config["output_directory"] + "/reports/disease_completeness.txt",
        synonyms=expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["disease_outputs"]),
        reports=expand("{od}/reports/{ap}", od=config["output_directory"], ap=config["disease_outputs"]),
    output:
        synonyms_gzipped=expand("{od}/synonyms/{ap}.gz", od=config["output_directory"], ap=config["disease_outputs"]),
        x=config["output_directory"] + "/reports/disease_done",
    benchmark:
        config["output_directory"] + "/benchmarks/disease.tsv"
    run:
        util.gzip_files(input.synonyms)
        util.write_done(output.x)
