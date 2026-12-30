import src.createcompendia.chemicalparent as chemicalparent
import src.createcompendia.inchi_components as inchi_components
from src.createcompendia.drugchemical import chemical_conflation_prefix_sort_order
from src.metadata.provenance import write_metadata
import src.snakefiles.util as util
import src.synonyms.synonymconflation as synonymconflation

### ChemicalParent: chemical cliques that are one parent compound in different forms (issue #1173)


# Trivial done-marker rule runs locally so it doesn't consume a SLURM slot.
localrules:
    chemicalparent,


# Split every multi-component InChI in UniChem, GtoPdb and PubChem -- the three files clique InChIKeys come from --
# into its components with RDKit. Also list the parent key of every InChI with no carbon, whose charge states are never
# grouped, and of every InChI read, since a parent key with no InChI in these files is never grouped either.
# Doesn't depend on any compendium, so it runs alongside the compendium builds.
rule chemicalparent_inchi_components:
    input:
        unichem_structure=config["download_directory"] + "/UNICHEM/structure.tsv.gz",
        gtopdb_ligands=config["download_directory"] + "/GTOPDB/ligands.tsv",
        pubchem_inchikeys=config["download_directory"] + "/PUBCHEM.COMPOUND/CID-InChI-Key.gz",
    output:
        components=config["intermediate_directory"] + "/chemicalparent/inchi_components.tsv",
        carbon_free_parent_keys=config["intermediate_directory"] + "/chemicalparent/carbon_free_parent_keys.tsv",
        inchi_parent_keys=config["intermediate_directory"] + "/chemicalparent/inchi_parent_keys.tsv.gz",
        metadata_yaml=config["intermediate_directory"] + "/chemicalparent/metadata-inchi_components.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/chemicalparent_inchi_components.tsv"
    # UniChem's 14.4M multi-component InChIs take ~2 CPU-hours at ~0.5 ms each (2026-11-14); 16 processes keep it
    # near ten minutes. PubChem's mostly repeat UniChem's and are skipped (see _multi_component_chunks()). threads and cpus_per_task must match or SLURM gives the rule one CPU (see AGENTS.md).
    threads: 16
    resources:
        cpus_per_task=16,
        # Each worker holds a few thousand InChIs; a worker stuck on an InChI RDKit can't parse grows to ~1 GB
        # before write_inchi_components() kills it, so 16 such at once is the worst case. The set of multi-component
        # keys already split adds a few GB in the main process.
        mem="32G",
        runtime="4h",
    run:
        counts = inchi_components.write_inchi_components(
            input.unichem_structure,
            input.gtopdb_ligands,
            input.pubchem_inchikeys,
            output.components,
            output.carbon_free_parent_keys,
            output.inchi_parent_keys,
            threads,
        )
        write_metadata(
            output.metadata_yaml,
            typ="transform",
            name="inchi_components.write_inchi_components()",
            description="Split each multi-component InChI in UniChem's structure.tsv.gz, GtoPdb's ligands.tsv "
            "and PubChem's CID-InChI-Key.gz into its components with RDKit, and list the parent keys of every InChI "
            "and of InChIs with no carbon.",
            sources=[
                {"type": "download", "name": "UniChem structure", "filenames": [input.unichem_structure]},
                {"type": "download", "name": "GtoPdb ligands", "filenames": [input.gtopdb_ligands]},
                {"type": "download", "name": "PubChem InChIKeys", "filenames": [input.pubchem_inchikeys]},
            ],
            counts=counts,
        )


# Apply the reviewed counterion/solvent list: InChIKey -> parent key for every salt or hydrate it resolves.
rule chemicalparent_salt_parents:
    input:
        components=config["intermediate_directory"] + "/chemicalparent/inchi_components.tsv",
        decisions=config["input_directory"] + "/chemical_parent_components.tsv",
    output:
        salt_parents=config["intermediate_directory"] + "/chemicalparent/salt_parents.tsv",
        metadata_yaml=config["intermediate_directory"] + "/chemicalparent/metadata-salt_parents.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/chemicalparent_salt_parents.tsv"
    run:
        counts = inchi_components.write_salt_parents(input.components, input.decisions, output.salt_parents)
        write_metadata(
            output.metadata_yaml,
            typ="transform",
            name="inchi_components.write_salt_parents()",
            description="Map each salt or hydrate to its parent component's parent key, dropping the reviewed "
            "counterions and solvents.",
            sources=[
                {"type": "Babel", "name": "InChI components", "filenames": [input.components]},
                {"type": "manual", "name": "Reviewed component list", "filenames": [input.decisions]},
            ],
            counts=counts,
        )


rule chemicalparent_conflation:
    input:
        chemical_compendia=expand("{do}/compendia/{co}", do=config["output_directory"], co=config["chemical_outputs"]),
        salt_parents=config["intermediate_directory"] + "/chemicalparent/salt_parents.tsv",
        carbon_free_parent_keys=config["intermediate_directory"] + "/chemicalparent/carbon_free_parent_keys.tsv",
        inchi_parent_keys=config["intermediate_directory"] + "/chemicalparent/inchi_parent_keys.tsv.gz",
    output:
        outfile=config["output_directory"] + "/conflation/ChemicalParent.txt",
        metadata_yaml=config["output_directory"] + "/metadata/ChemicalParent.yaml",
    benchmark:
        config["output_directory"] + "/benchmarks/chemicalparent_conflation.tsv"
    resources:
        # Pass 1 holds one 8-byte hash per InChIKey clique (116M on 2025dec11: ~1 GB, twice that while sorting);
        # the salt-parents map holds 4.66M keys (~1 GB); pass 2 holds only the cliques that group, and of
        # inchi_parent_keys.tsv.gz only the parent keys pass 1 found shared are kept. Not yet benchmarked on the
        # cluster.
        mem="16G",
        # Not benchmarked either. It reads every chemical compendium twice, and drugchemical_conflation took 31
        # minutes for one lighter pass over the same files on 2026jul22, so the profile's 2h default is too tight.
        # Matches the other rules that scan the chemical compendia; replace once a benchmark exists.
        runtime="4h",
    params:
        biolink_version=config["biolink_version"],
    run:
        chemicalparent.build_conflation(
            input.chemical_compendia,
            input.salt_parents,
            input.carbon_free_parent_keys,
            input.inchi_parent_keys,
            chemical_conflation_prefix_sort_order(params.biolink_version),
            output.outfile,
            output.metadata_yaml,
        )


# DrugChemical and ChemicalParent merged into one conflation, for drugchemicalparent_conflated_synonyms alone:
# merge_conflation_groups() joins each ChemicalParent group to any DrugChemical group it shares a clique with, behind
# DrugChemical's leader. Written to intermediate/, not conflation/: check_conflation_files asserts conflation/'s exact
# contents, and NodeNorm's loaders would have to accept a new file there (docs/Conflation.md, "Adding a conflation").
rule drugchemicalparent_conflation:
    input:
        drugchemical_conflation=config["output_directory"] + "/conflation/DrugChemical.txt",
        chemicalparent_conflation=config["output_directory"] + "/conflation/ChemicalParent.txt",
    output:
        merged_conflation=config["intermediate_directory"] + "/chemicalparent/DrugChemicalParent.txt",
    benchmark:
        config["output_directory"] + "/benchmarks/drugchemicalparent_conflation.tsv"
    run:
        synonymconflation.merge_conflation_groups(
            # DrugChemical first, so its leader leads a merged group.
            [input.drugchemical_conflation, input.chemicalparent_conflation],
            output.merged_conflation,
        )


# The chemical synonym files with DrugChemical and ChemicalParent both applied, so NameRes can try ChemicalParent
# beside DrugChemical (see drugchemicalparentconflated_synonym_outputs in config.yaml). A stopgap until NameRes
# conflates at query time (NCATSTranslator/NameResolution#224).
rule drugchemicalparent_conflated_synonyms:
    input:
        merged_conflation=[config["intermediate_directory"] + "/chemicalparent/DrugChemicalParent.txt"],
        chemical_compendia=expand("{do}/compendia/{co}", do=config["output_directory"], co=config["chemical_outputs"]),
        chemical_synonyms_gz=expand(
            "{do}/synonyms/{co}.gz", do=config["output_directory"], co=config["chemical_outputs"]
        ),
    output:
        drugchemicalparent_conflated_gz=expand(
            "{do}/synonyms/{fn}.gz",
            do=config["output_directory"],
            fn=config["drugchemicalparentconflated_synonym_outputs"],
        ),
    benchmark:
        config["output_directory"] + "/benchmarks/drugchemicalparent_conflated_synonyms.tsv"
    resources:
        # mem estimate: conflate_synonyms() holds every synonym record of a conflated clique until it writes the
        # merged records. ChemicalParent conflates ~2.4M cliques into ~1.2M groups for charge states alone on
        # 2026jul22 (docs/conflation/chemical-parent/2026jul22.md), before salts and hydrates, on top of
        # DrugChemical's far smaller set, which runs in the 16G default. GeneProtein, at ~18M cliques, is given 512G.
        # Replace this with the first cluster benchmark.
        mem="128G",
        # drugchemical_conflated_synonyms reads the same synonym files and took 2.7h on 2026jul22.
        runtime="6h",
    run:
        synonymconflation.conflate_synonyms(
            input.chemical_synonyms_gz,
            input.chemical_compendia,
            input.merged_conflation,
            output.drugchemicalparent_conflated_gz[0],
        )


rule chemicalparent:
    input:
        config["output_directory"] + "/conflation/ChemicalParent.txt",
        expand(
            "{do}/synonyms/{fn}.gz",
            do=config["output_directory"],
            fn=config["drugchemicalparentconflated_synonym_outputs"],
        ),
    output:
        done=config["output_directory"] + "/reports/chemicalparent_done",
    run:
        util.write_done(output.done)
