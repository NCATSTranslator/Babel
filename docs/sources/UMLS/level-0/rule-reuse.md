# What a UMLS Level 0 build reuses from a full build

<!-- Written by docs/sources/UMLS/level-0/scripts/variant_rule_reuse.py; rerun it rather than editing. -->

Of the workflow's 300 rules, 125 are downstream of `download_umls` and are rebuilt by a
variant build; the other 175 are not, and `babel-seed-variant` lets the variant inherit their
outputs.

This split is by rule, and a wildcard rule such as `generate_kgx` counts as rebuilt when any of
its jobs is. `babel-seed-variant` decides file by file, so it also reuses the jobs of those rules
that do not depend on UMLS (`generate_kgx_Publication`): what is reused is at least what this
page counts.

## Job time in the babel-1.17 build

Wall-clock time summed over jobs: the compute a build costs, not its elapsed time.

| | Jobs | Hours | Share |
|---|---:|---:|---:|
| Reused: rules with no input (downloads) | 55 | 2.6 | 3% |
| Reused: built from those downloads | 102 | 23.4 | 28% |
| Rebuilt (downstream of the UMLS download) | 181 | 57.2 | 69% |

The first row is what any second build keeps by reusing the download directory, with or
without `babel-seed-variant`. The second row is what seeding the output directory adds.

### Longest reused, non-download jobs

| Job | Hours | Peak memory (GiB) |
|---|---:|---:|
| `generate_pubmed_concords` | 17.5 | 32 |
| `generate_pubmed_compendia` | 1.8 | 122 |
| `chemical_unichem_concordia` | 0.7 | 112 |
| `chembl_labels_and_smiles` | 0.5 | 85 |
| `geneprotein_uniprot_relationships` | 0.3 | 8 |
| `get_protein_uniprotkb_ensembl_relationships` | 0.3 | 0 |
| `extract_taxon_ids_from_uniprotkb` | 0.3 | 0 |
| `get_chemical_unichem_relationships` | 0.3 | 21 |
| `get_uniprotkb_labels` | 0.2 | 40 |
| `hmdb_labels_and_synonyms` | 0.2 | 30 |
| `get_ncbigene_labels_synonyms_and_taxa` | 0.2 | 0 |
| `generate_content_report_for_compendium_Publication` | 0.1 | 0 |
| `check_publications` | 0.1 | 0 |
| `chemical_pubchem_ids` | 0.1 | 0 |
| `check_publications_completeness` | 0.1 | 5 |

### Longest rebuilt jobs

| Job | Hours | Peak memory (GiB) |
|---|---:|---:|
| `protein_compendia` | 7.6 | 337 |
| `geneprotein_conflated_synonyms` | 5.2 | 112 |
| `chemical_compendia` | 5.1 | 334 |
| `gene_compendia` | 4.1 | 175 |
| `export_compendia_to_duckdb_Protein` | 3.1 | 32 |
| `drugchemical_conflated_synonyms` | 2.8 | 1 |
| `generate_kgx_SmallMolecule` | 2.7 | 0 |
| `generate_sapbert_training_data_GeneProteinConflated.txt` | 2.3 | 0 |
| `protein` | 2.1 | 0 |
| `generate_kgx_Protein` | 1.9 | 1 |
| `export_compendia_to_duckdb_SmallMolecule` | 1.9 | 39 |
| `chemical` | 1.9 | 0 |
| `generate_sapbert_training_data_Protein.txt` | 1.7 | 0 |
| `generate_sapbert_training_data_DrugChemicalConflated.txt` | 1.6 | 0 |
| `generate_kgx_Publication` | 1.2 | 0 |

### Benchmarks with no current rule

7 benchmark files (5.4 hours) name no rule in the current
workflow, because the rule was renamed or removed after that build. They are in neither total:

`download_pubmed`, `generate_clique_leader_report`, `generate_curie_report`,
`generate_summary_content_report_for_compendia`, `get_unichem`, `keggcompound_labels`,
`verify_pubmed`.

## Rules

### Reused

`anatomy_cl_ids`, `anatomy_emapa_ids`, `anatomy_go_ids`, `anatomy_mesh_ids`, `anatomy_ncit_ids`,
`anatomy_uberon_ids`, `cell_line`, `cell_line_compendia`, `check_cell_line`,
`check_cell_line_completeness`, `check_genefamily`, `check_genefamily_completeness`,
`check_macromolecular_complex`, `check_macromolecular_complex_completeness`, `check_publications`,
`check_publications_completeness`, `chembl_labels_and_smiles`, `chemical_chebi_ids`,
`chemical_chembl_ids`, `chemical_drugbank_food_extracts`, `chemical_drugbank_ids`,
`chemical_drugcentral_ids`, `chemical_gtopdb_ids`, `chemical_hmdb_ids`, `chemical_mesh_ids`,
`chemical_ncit_food_codes`, `chemical_ncit_nonfood_codes`, `chemical_pubchem_ids`,
`chemical_rxnorm_ids`, `chemical_unichem_concordia`, `chemical_unii_ids`, `disease_doid_ids`,
`disease_efo_ids`, `disease_gard_ids`, `disease_hp_ids`, `disease_hp_taxa`,
`disease_manual_concord`, `disease_mesh_ids`, `disease_mondo_ids`, `disease_mp_ids`,
`disease_mp_taxa`, `disease_ncit_ids`, `disease_omim_ids`, `disease_orphanet_ids`,
`download_pubmed2db`, `download_rxnorm`, `download_unichem_reference`, `download_unichem_structure`,
`extract_taxon_ids_from_uniprotkb`, `filter_unichem`, `gene_ensembl_ids`, `gene_hgnc_ids`,
`gene_mods_ids`, `gene_ncbi_ids`, `gene_omim_ids`, `genefamily`, `genefamily_compendia`,
`genefamily_hgncfamily_ids`, `genefamily_pantherfamily_ids`, `geneprotein_uniprot_relationships`,
`generate_content_report_for_compendium_CellLine`,
`generate_content_report_for_compendium_GeneFamily`,
`generate_content_report_for_compendium_MacromolecularComplex`,
`generate_content_report_for_compendium_Publication`, `generate_pubmed_compendia`,
`generate_pubmed_concords`, `get_CLO_labels`, `get_EC`, `get_EC_labels`, `get_EFO`,
`get_EFO_labels`, `get_HMDB`, `get_SMPDB`, `get_SMPDB_labels`, `get_anatomy_obo_relationships`,
`get_chebi`, `get_chebi_concord`, `get_chembl`, `get_chemical_drugcentral_relationships`,
`get_chemical_mesh_relationships`, `get_chemical_pubchem_cas_concord`,
`get_chemical_pubchem_mesh_concord`, `get_chemical_rxnorm_relationships`,
`get_chemical_unichem_relationships`, `get_chemical_wikipedia_relationships`, `get_clo`,
`get_clo_ids`, `get_complexportal`, `get_complexportal_labels_and_synonyms`,
`get_disease_doid_relationships`, `get_disease_efo_relationships`, `get_disease_obo_relationships`,
`get_doid`, `get_doid_labels_and_synonyms`, `get_drugbank_labels_and_synonyms`,
`get_drugbank_vocabulary`, `get_drugcentral`, `get_ensembl`, `get_gard`,
`get_gard_labels_and_synonyms`, `get_gene_medgen_relationships`,
`get_gene_ncbigene_ensembl_relationships`, `get_gene_ncbigene_relationships`, `get_gtopdb`,
`get_gtopdb_inchikey_concord`, `get_hgnc`, `get_hgnc_labels_and_synonyms`, `get_hgncfamily`,
`get_hgncfamily_labels`, `get_icrdf`, `get_mesh`, `get_mesh_labels`, `get_mesh_registry`,
`get_mesh_synonyms`, `get_mesh_xml`, `get_mods`, `get_mods_labels`, `get_ncbigene`,
`get_ncbigene_labels_synonyms_and_taxa`, `get_ncbitaxon`, `get_ncit`, `get_obo_descriptions`,
`get_obo_labels`, `get_obo_synonyms`, `get_omim`, `get_omim_labels`, `get_orphanet`,
`get_orphanet_labels_and_synonyms`, `get_panther_pathway_labels`, `get_panther_pathways`,
`get_pantherfamily`, `get_pantherfamily_labels`, `get_process_go_relationships`,
`get_process_rhea_relationships`, `get_protein_ncit_uniprotkb_relationships`,
`get_protein_pr_uniprotkb_relationships`, `get_protein_uniprotkb_ensembl_relationships`,
`get_pubchem`, `get_pubchem_structures`, `get_reactome`, `get_reactome_labels`, `get_rhea`,
`get_rhea_labels`, `get_taxon_relationships`, `get_umls_gene_protein_mappings`, `get_unii`,
`get_uniprotkb_idmapping`, `get_uniprotkb_labels`, `get_uniprotkb_sprot`, `get_uniprotkb_trembl`,
`get_wikidata_cell_relationships`, `gtopdb_labels_and_synonyms`, `hmdb_labels_and_synonyms`,
`macromolecular_complex`, `macromolecular_complex_compendia`, `ncbitaxon_labels_and_synonyms`,
`process_ec_ids`, `process_go_ids`, `process_panther_ids`, `process_reactome_ids`,
`process_rhea_ids`, `process_smpdb_ids`, `protein_ensembl_ids`, `protein_mesh_ids`,
`protein_pr_ids`, `protein_uniprotkb_ids`, `pubchem_labels`, `pubchem_rxnorm_annotations`,
`pubchem_rxnorm_relationships`, `pubchem_synonyms`, `publications`, `rxnorm_relationships`,
`taxon_mesh_ids`, `taxon_ncbi_ids`, `unii_labels_and_synonyms`.

### Rebuilt

`all`, `all_duckdb_reports`, `all_outputs`, `all_reports`, `anatomy`, `anatomy_compendia`,
`anatomy_umls_ids`, `assert_no_unexpected_duplicate_clique_leaders`, `check_activity`,
`check_anatomical_entity`, `check_anatomy_completeness`, `check_cell`, `check_cellular_component`,
`check_chemical_completeness`, `check_chemical_entity`, `check_chemical_mixture`,
`check_compendia_files`, `check_complex_mixture`, `check_conflation_files`, `check_disease`,
`check_disease_completeness`, `check_drug`, `check_food`, `check_for_duplicate_clique_leaders`,
`check_for_duplicate_curies`, `check_for_identically_labeled_cliques`, `check_for_shared_synonyms`,
`check_gene`, `check_gene_completeness`, `check_gross_anatomical_structure`,
`check_molecular_mixture`, `check_pathway`, `check_phenotypic_feature`, `check_polypeptide`,
`check_process`, `check_process_completeness`, `check_protein`, `check_protein_completeness`,
`check_small_molecule`, `check_synonyms_gzipped_files`, `check_taxon`, `check_taxon_completeness`,
`check_umls_mesh_skew`, `check_umls_subset`, `chemical`, `chemical_compendia`, `chemical_umls_ids`,
`compress_umls`, `disease`, `disease_compendia`, `disease_gard_label_concord`, `disease_umls_ids`,
`download_umls`, `drugchemical`, `drugchemical_conflated_synonyms`, `drugchemical_conflation`,
`export_all_compendia_to_duckdb`, `export_all_conflations_to_duckdb`,
`export_all_synonyms_to_duckdb`, `export_all_to_duckdb`, `export_all_to_kgx`,
`export_all_to_sapbert_training`, `export_audit_synonyms_to_duckdb`, `export_compendia_to_duckdb`,
`export_conflation_to_duckdb`, `export_intermediate_files_to_duckdb`, `export_synonyms_to_duckdb`,
`gene`, `gene_compendia`, `gene_umls_ids`, `geneprotein`, `geneprotein_conflated_synonyms`,
`geneprotein_conflation`, `generate_cliques_table`, `generate_compendia_summary_report`,
`generate_content_report_for_compendium_AnatomicalEntity`,
`generate_content_report_for_compendium_BiologicalProcess`,
`generate_content_report_for_compendium_Cell`,
`generate_content_report_for_compendium_CellularComponent`,
`generate_content_report_for_compendium_ChemicalEntity`,
`generate_content_report_for_compendium_ChemicalMixture`,
`generate_content_report_for_compendium_ComplexMolecularMixture`,
`generate_content_report_for_compendium_Disease`, `generate_content_report_for_compendium_Drug`,
`generate_content_report_for_compendium_Food`, `generate_content_report_for_compendium_Gene`,
`generate_content_report_for_compendium_GrossAnatomicalStructure`,
`generate_content_report_for_compendium_MolecularActivity`,
`generate_content_report_for_compendium_MolecularMixture`,
`generate_content_report_for_compendium_OrganismTaxon`,
`generate_content_report_for_compendium_Pathway`,
`generate_content_report_for_compendium_PhenotypicFeature`,
`generate_content_report_for_compendium_Polypeptide`,
`generate_content_report_for_compendium_Protein`,
`generate_content_report_for_compendium_SmallMolecule`,
`generate_content_report_for_compendium_umls`, `generate_kgx`, `generate_mapping_sources_table`,
`generate_prefix_comparison`, `generate_prefix_report`, `generate_prefix_table`,
`generate_sapbert_training_data`, `generate_umls_mesh_skew_report`,
`get_anatomy_umls_relationships`, `get_chemical_umls_relationships`,
`get_disease_umls_relationships`, `get_gene_umls_relationships`, `get_process_umls_relationships`,
`get_protein_ncit_umls_relationships`, `get_protein_umls_relationships`,
`get_taxon_umls_relationships`, `get_umls_labels_and_synonyms`, `leftover_umls`, `process`,
`process_compendia`, `process_umls_ids`, `protein`, `protein_compendia`, `protein_umls_ids`,
`taxon`, `taxon_compendia`, `taxon_umls_ids`, `umls_mesh_ownership`, `umls_relationships`,
`untyped_chemical_compendia`.
