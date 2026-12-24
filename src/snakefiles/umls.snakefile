import src.datahandlers.umls as umls


rule umls_mesh_ownership:
    # "A UMLS CUI follows its MeSH descriptor" (config.yaml: umls_mesh_owning_pipelines). Decides once, for every
    # MeSH-owning pipeline, which pipeline owns each CUI, so that a CUI one pipeline drops is always added by
    # another; those pipelines' *_umls_ids and compendium rules read this file. It needs every MeSH-owning
    # pipeline's ids/MESH, so a single-target run of one of them builds all six (docs/RunningBabel.md,
    # "Per-target sizing").
    input:
        mrconso=config["download_directory"] + "/UMLS/MRCONSO.RRF",
        mesh_ids=expand(
            config["intermediate_directory"] + "/{pipeline}/ids/MESH",
            pipeline=config["umls_mesh_owning_pipelines"],
        ),
        # The disease pipeline refuses these CUIs, so ownership must never hand them to it.
        badumls=config["input_directory"] + "/badumls",
        # Gene and process concord UMLS to HGNC and GO, never to MeSH, so no pipeline may take their CUIs.
        non_mesh_umls_ids=[
            config["intermediate_directory"] + "/gene/ids/UMLS",
            config["intermediate_directory"] + "/process/ids/UMLS",
        ],
        # MeSH records with an NCBI Taxon registry number are taxon's (#1240). Recording that here means every other
        # pipeline's compendium build skips a concord pair naming one, as it does for a CUI another pipeline owns.
        mesh_registry=config["download_directory"] + "/MESH/registry.tsv",
        # Chemical role owns these outright: every other MeSH-owning pipeline drops its UMLS CUIs, and every other
        # pipeline's compendium build skips a concord pair naming any of them, which would otherwise put a role into
        # a chemical clique. Chemical role's ids/MESH is not among mesh_ids above: its CUIs are chosen by
        # chemical_role.write_umls_ids(), not by MeSH ownership.
        chemical_role_owned=[
            config["intermediate_directory"] + "/chemical_role/ids/MESH",
            config["intermediate_directory"] + "/chemical_role/ids/CHEBI",
            config["intermediate_directory"] + "/chemical_role/ids/UMLS",
            config["intermediate_directory"] + "/chemical_role/secondary_ids/CHEBI",
        ],
        # Not read: a gate. Every MeSH-owning pipeline waits for this rule, so requiring the UMLS/MeSH skew check
        # here stops all six before they build compendia on a MeSH dump that is behind UMLS.
        mesh_skew_checked=config["output_directory"] + "/reports/umls_mesh_skew.checked",
    output:
        outfile=config["intermediate_directory"] + "/umls/mesh_ownership.tsv",
    benchmark:
        config["output_directory"] + "/benchmarks/umls_mesh_ownership.tsv"
    run:
        umls.write_mesh_ownership(
            input.mrconso,
            dict(zip(config["umls_mesh_owning_pipelines"], input.mesh_ids)),
            output.outfile,
            blocklist_files_by_pipeline={"disease": input.badumls},
            non_mesh_umls_ids_files=input.non_mesh_umls_ids,
            mesh_registry=input.mesh_registry,
            owned_ids_files_by_pipeline={"chemical_role": input.chemical_role_owned},
        )
