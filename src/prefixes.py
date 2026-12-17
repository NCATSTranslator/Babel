# CURIE prefixes used in Babel
#
# The point here is to keep prefixes in one place so that we can easily deal with things like PUBCHEM->PUBCHEM.COMPOUND
# In principle, we should generate this off of the context file?

MESH = "MESH"
NCIT = "NCIT"
CL = "CL"
CLO = "CLO"
GO = "GO"
FMA = "FMA"
UBERON = "UBERON"
SNOMEDCT = "SNOMEDCT"
OMIM = "OMIM"
OMIMPS = "OMIM.PS"
ENSEMBL = "ENSEMBL"
NCBIGENE = "NCBIGene"
WORMBASE = "WormBase"
MGI = "MGI"
ZFIN = "ZFIN"
DICTYBASE = "dictyBase"
WORMBASE = "WormBase"
FLYBASE = "FB"
RGD = "RGD"
SGD = "SGD"
POMBASE = "POMBASE"
KEGG = "KEGG"
KEGGGENE = "KEGG.GENE"
KEGGDISEASE = "KEGG.DISEASE"
KEGGPATHWAY = "KEGG.PATHWAY"
KEGGREACTION = "KEGG.REACTION"
HGNC = "HGNC"
UMLS = "UMLS"
RXCUI = "RXCUI"
NCIT = "NCIT"
PR = "PR"
UNIPROTKB = "UniProtKB"
MONDO = "MONDO"
DOID = "DOID"
OIO = "OIO"
# Biolink Model v4.4.5 replaced `orphanet:<n>` with `ORDO:Orphanet_<n>` (biolink/biolink-model#1809), so the local
# id keeps the `Orphanet_` of the IRI too. Build an Orphanet CURIE with orphanet.normalize_orphanet_curie(), never
# f"{ORPHANET}:{code}"; see docs/sources/Orphanet/README.md.
ORPHANET = "ORDO"
# The spelling Babel shipped before Biolink v4.4.5, kept only as a second identifier beside each ORDO:Orphanet_<n> so
# that clients still sending orphanet:<n> normalize (#1185). Biolink no longer registers it or maps it to an IRI. Build
# one only with orphanet.legacy_orphanet_curie(). Like every constant here it is in Text.prefixmap, so
# Text.opt_to_curie() writes an UberGraph "Orphanet:558" as "orphanet:558"; norm() then makes it ORDO:Orphanet_558.
ORPHANET_LEGACY = "orphanet"
GARD = "GARD"  # NCATS Genetic and Rare Diseases rare-disease registry from https://rarediseases.info.nih.gov/
HP = "HP"
EMAPA = "EMAPA"
MP = "MP"
MEDDRA = "MEDDRA"
EFO = "EFO"
ICD9 = "ICD9"
ICD10 = "ICD10"
ICD10CM = "ICD10CM"
ICD0 = "ICD0"
# Lower case to match biolink:Disease's id_prefixes, which spell it "icd11" (as does the existing
# ICD11FOUNDATION below) -- the prefix map is not the thing to check here, since it maps "icd11" and
# "icd11.foundation" to the same URI. The data spells it "ICD11:", and Text.recurie()
# rewrites that to "icd11:" via Text.prefixmap; that is the intended normalization, and it does not
# change what survives write_compendium(), which buckets identifiers by upper-cased prefix.
ICD11 = "icd11"
RHEA = "RHEA"
EC = "EC"
PANTHERPATHWAY = "PANTHER.PATHWAY"
SMPDB = "SMPDB"
REACT = "REACT"
WIKIPATHWAYS = "WIKIPATHWAYS"
WIKIDATA = "WIKIDATA"
TCDB = "TCDB"
PUBCHEMCOMPOUND = "PUBCHEM.COMPOUND"
CHEMBLCOMPOUND = "CHEMBL.COMPOUND"
UNII = "UNII"
CHEBI = "CHEBI"
DRUGBANK = "DRUGBANK"
CAS = "CAS"
DRUGCENTRAL = "DrugCentral"
GTOPDB = "GTOPDB"
HMDB = "HMDB"
KEGGCOMPOUND = "KEGG.COMPOUND"
KEGGGLYCAN = "KEGG.GLYCAN"
KEGGDRUG = "KEGG.DRUG"
KEGGDGROUP = "KEGG.DGROUP"
KEGGENVIRON = "KEGG.ENVIRON"
CHEMBANK = "ChemBank"
AEOLUS = "Aeolus"
PHARMGKB_DRUG = "PHARMGKB.DRUG"
BIGG_METABOLITE = "BIGG.METABOLITE"
FOODB_COMPOUND = "foodb.compound"
PUBCHEMSUBSTANCE = "PUBCHEM.SUBSTANCE"
SIDERDRUG = "SIDER.DRUG"
INCHI = "INCHI"
INCHIKEY = "INCHIKEY"
# EPA CompTox Chemicals Dashboard (DTXSID). Biolink 4.5.0 registers it for the chemical classes, between KEGG and UMLS
# in biolink:SmallMolecule's id_prefixes. Defined for completeness: as of the move to 4.6.0 no Babel source writes
# COMPTOX CURIEs.
COMPTOX = "COMPTOX"
# PathBank pathways and the molecules in them. Biolink 4.6.0 registers it, last, for ChemicalEntity, SmallMolecule,
# Pathway, Protein, MacromolecularComplex, MolecularActivity and NucleicAcidEntity. Defined for completeness: as of the
# move to 4.6.0 no Babel source writes PathBank CURIEs.
PATHBANK = "PathBank"
NCBITAXON = "NCBITaxon"
HGNCFAMILY = "HGNC.FAMILY"
PANTHERFAMILY = "PANTHER.FAMILY"
COMPLEXPORTAL = "ComplexPortal"
# Species-specific life-stage ontologies, spelled as biolink:LifeStage's id_prefixes spell them.
HSAPDV = "HsapDv"  # Human Developmental Stages
MMUSDV = "MmusDv"  # Mouse Developmental Stages
ZFS = "ZFS"  # Zebrafish Developmental Stages
FBDV = "FBdv"  # Drosophila Development
WBLS = "WBls"  # C. elegans Development (WormBase life stage)
ICD11FOUNDATION = "icd11.foundation"

PMID = "PMID"
DOI = "doi"
PMC = "PMC"
