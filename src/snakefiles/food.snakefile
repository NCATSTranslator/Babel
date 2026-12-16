import src.createcompendia.food as food
import src.datahandlers.artisanal_concords as artisanal_concords
import src.datahandlers.foodb as foodb
import src.datahandlers.foodon as foodon
import src.assess_compendia as assessments
import src.snakefiles.util as util


rule get_foodon:
    # FoodOn, pinned to one release (config.yaml: food.foodon_owl_url).
    output:
        owl=config["download_directory"] + "/FOODON/foodon.owl",
        metadata_yaml=config["download_directory"] + "/FOODON/metadata.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_foodon.tsv"
    retries: 3  # A plain HTTP download from GitHub.
    params:
        url=config["food"]["foodon_owl_url"],
    run:
        foodon.pull_foodon(params.url, output.owl, output.metadata_yaml)


rule food_foodon_ids:
    # FoodOn's food classes, and their labels and synonyms (src/datahandlers/foodon.py).
    input:
        owl=config["download_directory"] + "/FOODON/foodon.owl",
    output:
        ids=config["intermediate_directory"] + "/food/ids/FOODON",
        labels=config["download_directory"] + "/FOODON/labels",
        synonyms=config["download_directory"] + "/FOODON/synonyms",
    benchmark:
        config["output_directory"] + "/benchmarks/food_foodon_ids.tsv"
    params:
        roots=config["food"]["foodon_roots"],
    run:
        foodon.write_foodon_files(input.owl, params.roots, output.ids, output.labels, output.synonyms)


rule get_foodb_food_csv:
    # FooDB's Food.csv, from its mirror on stars (config.yaml: food.foodb_food_csv_url; src/datahandlers/foodb.py).
    output:
        csv=config["download_directory"] + "/foodb.food/Food.csv",
        metadata_yaml=config["download_directory"] + "/foodb.food/metadata.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_foodb_food_csv.tsv"
    retries: 3  # A plain HTTP download.
    params:
        url=config["food"]["foodb_food_csv_url"],
    run:
        foodb.pull_foodb_food_csv(params.url, output.csv, output.metadata_yaml)


rule food_foodb_ids:
    input:
        csv=config["download_directory"] + "/foodb.food/Food.csv",
    output:
        ids=config["intermediate_directory"] + "/food/ids/foodb.food",
        labels=config["download_directory"] + "/foodb.food/labels",
    benchmark:
        config["output_directory"] + "/benchmarks/food_foodb_ids.tsv"
    run:
        foodb.write_foodb_files(input.csv, output.ids, output.labels)


rule food_mesh_ids:
    # J02 Food and Beverages less its carve-outs, including foods MeSH also files in another pipeline's tree
    # (src/datahandlers/mesh/tree_numbers.py).
    input:
        infile=config["download_directory"] + "/MESH/mesh.nt",
        mesh_registry=config["download_directory"] + "/MESH/registry.tsv",
    output:
        outfile=config["intermediate_directory"] + "/food/ids/MESH",
    benchmark:
        config["output_directory"] + "/benchmarks/food_mesh_ids.tsv"
    run:
        food.write_mesh_ids(output.outfile, input.mesh_registry)


rule get_food_umls_relationships:
    input:
        mrconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        umls_ids=config["intermediate_directory"] + "/food/ids/UMLS",
        mesh_ids=config["intermediate_directory"] + "/food/ids/MESH",
    output:
        outfile=config["intermediate_directory"] + "/food/concords/UMLS",
        metadata_yaml=config["intermediate_directory"] + "/food/concords/metadata-UMLS.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_food_umls_relationships.tsv"
    run:
        food.build_umls_relationships(
            input.mrconso, input.umls_ids, input.mesh_ids, output.outfile, output.metadata_yaml
        )


rule food_umls_ids:
    # Exactly the CUIs rule umls_mesh_ownership gives to food: those whose only UMLS semantic type is T168 "Food"
    # and that no other pipeline holds (config.yaml: food.umls_semantic_type_trees).
    input:
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    output:
        outfile=config["intermediate_directory"] + "/food/ids/UMLS",
    benchmark:
        config["output_directory"] + "/benchmarks/food_umls_ids.tsv"
    run:
        food.write_umls_ids(input.mesh_ownership, output.outfile)


rule get_artisanal_concords_release:
    # One ArtisanalConcords release file, pinned to its tag (config.yaml: food.artisanal_concords).
    output:
        sssom=config["download_directory"] + "/ArtisanalConcords/{name}.sssom.tsv",
        metadata_yaml=config["download_directory"] + "/ArtisanalConcords/{name}.metadata.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/get_artisanal_concords_release_{name}.tsv"
    retries: 3  # A plain HTTP download from GitHub.
    params:
        url=lambda wildcards: artisanal_concords_url_for_file(wildcards.name),
    run:
        artisanal_concords.pull_release(params.url, output.sssom, output.metadata_yaml)


def artisanal_concords_url_for_file(name):
    """The configured release URL whose file is ``<name>.sssom.tsv``."""
    for entry in config["food"]["artisanal_concords"].values():
        if entry["url"].rsplit("/", 1)[1] == f"{name}.sssom.tsv":
            return entry["url"]
    raise ValueError(f"No food.artisanal_concords entry downloads {name}.sssom.tsv")


def artisanal_concords_file_for(concord):
    """The downloaded release file for a food.artisanal_concords entry."""
    url = config["food"]["artisanal_concords"][concord]["url"]
    return config["download_directory"] + "/ArtisanalConcords/" + url.rsplit("/", 1)[1]


rule food_artisanal_concord:
    # A food concord from an ArtisanalConcords release: its skos:exactMatch rows.
    input:
        sssom=lambda wildcards: artisanal_concords_file_for(wildcards.concord),
    output:
        outfile=config["intermediate_directory"] + "/food/concords/{concord}",
        metadata_yaml=config["intermediate_directory"] + "/food/concords/metadata-{concord}.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/food_artisanal_concord_{concord}.tsv"
    wildcard_constraints:
        concord="|".join(config["food"]["artisanal_concords"]),
    params:
        url=lambda wildcards: config["food"]["artisanal_concords"][wildcards.concord]["url"],
        prefixes=lambda wildcards: config["food"]["artisanal_concords"][wildcards.concord]["prefixes"],
    run:
        artisanal_concords.write_exact_match_concord(
            input.sssom, params.prefixes, output.outfile, output.metadata_yaml, params.url
        )


rule food_compendia:
    input:
        labels=expand("{dd}/{ap}/labels", dd=config["download_directory"], ap=config["food_labels"]),
        synonyms=expand("{dd}/{ap}/synonyms", dd=config["download_directory"], ap=config["food_synonyms"]),
        concords=expand("{dd}/food/concords/{ap}", dd=config["intermediate_directory"], ap=config["food_concords"]),
        metadata_yamls=expand(
            "{dd}/food/concords/metadata-{ap}.yaml", dd=config["intermediate_directory"], ap=config["food_concords"]
        ),
        idlists=expand("{dd}/food/ids/{ap}", dd=config["intermediate_directory"], ap=config["food_ids"]),
        icrdf_filename=config["download_directory"] + "/icRDF.tsv",
        mesh_ownership=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    output:
        expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["food_outputs"]),
        temp(expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["food_outputs"])),
        output_metadata=expand("{od}/metadata/{ap}.yaml", od=config["output_directory"], ap=config["food_outputs"]),
    benchmark:
        config["output_directory"] + "/benchmarks/food_compendia.tsv"
    run:
        food.build_compendia(
            input.concords,
            input.metadata_yamls,
            input.idlists,
            input.icrdf_filename,
            mesh_ownership=input.mesh_ownership,
        )


rule check_food_completeness:
    input:
        input_compendia=expand("{od}/compendia/{ap}", od=config["output_directory"], ap=config["food_outputs"]),
    output:
        report_file=config["output_directory"] + "/reports/food_completeness.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_food_completeness.tsv"
    run:
        assessments.assess_completeness(
            config["intermediate_directory"] + "/food/ids", input.input_compendia, output.report_file
        )


rule check_food:
    input:
        infile=config["output_directory"] + "/compendia/Food.txt",
    output:
        outfile=config["output_directory"] + "/reports/Food.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/check_food.tsv"
    run:
        assessments.assess(input.infile, output.outfile)


rule food:
    input:
        config["output_directory"] + "/reports/food_completeness.txt",
        synonyms=expand("{od}/synonyms/{ap}", od=config["output_directory"], ap=config["food_outputs"]),
        reports=expand("{od}/reports/{ap}", od=config["output_directory"], ap=config["food_outputs"]),
    output:
        synonyms_gzipped=expand("{od}/synonyms/{ap}.gz", od=config["output_directory"], ap=config["food_outputs"]),
        x=config["output_directory"] + "/reports/food_done",
    benchmark:
        config["output_directory"] + "/benchmarks/food.tsv"
    run:
        util.gzip_files(input.synonyms)
        util.write_done(output.x)
