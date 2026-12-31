import csv
import gzip
import hashlib
import json
import os
from collections import Counter, defaultdict

import jsonlines
import requests

import src.datahandlers.mesh as mesh
import src.datahandlers.umls as umls
from src.babel_utils import (
    get_prefixes,
    get_user_agent,
    glom,
    read_badxrefs,
    read_identifier_file,
    remove_overused_xrefs,
    unique_prefixes_from_config,
)
from src.categories import (
    CHEMICAL_ENTITY,
    CHEMICAL_MIXTURE,
    DRUG,
    MOLECULAR_MIXTURE,
    POLYPEPTIDE,
    SMALL_MOLECULE,
)
from src.createcompendia.chemicalparent import split_inchikey
from src.datahandlers.unichem import UNICHEM_REFERENCE_TSV_HEADER, UNICHEM_STRUCT_TSV_HEADER
from src.datahandlers.unichem import data_sources as unichem_data_sources
from src.datahandlers.unii import UNII_ORGANISM_COLUMNS, read_unii_records
from src.metadata.provenance import write_combined_metadata, write_concord_metadata
from src.model.compendia import write_typed_compendia
from src.model.intermediates import read_concord_pairs
from src.prefixes import (
    CHEBI,
    CHEMBLCOMPOUND,
    DRUGBANK,
    DRUGCENTRAL,
    GTOPDB,
    INCHIKEY,
    KEGGCOMPOUND,
    MESH,
    NCIT,
    PUBCHEMCOMPOUND,
    RXCUI,
    UMLS,
    UNII,
)
from src.properties import HAS_ALTERNATIVE_ID, Property
from src.sdfreader import POLYMER_SGROUP_KEY, POLYMER_SGROUP_TYPES, read_sdf
from src.ubergraph import UberGraph
from src.util import (
    Text,
    ensure_parent_dir,
    get_config,
    get_logger,
    get_memory_usage_summary,
    get_repo_root,
    open_maybe_gzipped,
)
from src.utils.download import HTTP_TIMEOUT_SECS
from src.utils.extra_prefixes import extra_prefixes_from_config

logger = get_logger(__name__)

# Individually wrong chemical concord pairs, dropped (in either direction) before glom() in build_untyped_compendia().
# Each attaches a record with no structure of its own -- a biologic, polymer, mixture or conjugate -- to the clique of
# a structure it is not; glom()'s INCHIKEY guard cannot stop that because the record has no key. Found with
# babel-inchikey-audit and reviewed by hand (docs/tools/InchikeyAudit.md); each entry states its reason. The
# untyped_chemical_compendia rule declares the file as an input through this constant, so an edit re-runs the rule. So
# do the rules for the DrugCentral and Wikidata concords, whose writers give it to redirect_retired_chebi_ids().
CHEMICAL_BAD_XREFS = str(get_repo_root() / "input_data/chemical_badxrefs.txt")

# First line of the copy of the bad xref pairs that build_untyped_compendia() writes to
# intermediate/chemicals/partials/applied_badxrefs.txt. babel-inchikey-audit needs exactly the pairs a build applied:
# given input_data/chemical_badxrefs.txt as it stands today, which may list pairs added after the build, it would
# label edges that build applied as filtered and drop their components from the audit without an error. So
# read_applied_badxrefs() refuses any file that does not start with this line.
APPLIED_BADXREFS_HEADER = "# Bad xref pairs applied by chemicals.build_untyped_compendia()"


def write_applied_badxrefs(path, pairs, source):
    """Write the bad xref ``pairs`` a build applied to ``path``, headed by ``APPLIED_BADXREFS_HEADER`` and the
    ``source`` file's path and SHA-256, in the format :func:`src.babel_utils.read_badxrefs` reads. ``pairs`` is every
    pair in ``source``, and again with the replacement for a ChEBI ID that a published one has replaced."""
    ensure_parent_dir(path)
    with open(source, "rb") as f:
        sha256 = hashlib.sha256(f.read()).hexdigest()
    with open(path, "w") as outf:
        outf.write(f"{APPLIED_BADXREFS_HEADER}\n")
        outf.write(f"# Copied from {source} (sha256 {sha256}). Pass this file to babel-inchikey-audit --badxrefs.\n")
        outf.write("# A pair naming a ChEBI ID that a published one has replaced is here twice, once with each ID.\n")
        for subj, obj in sorted(pairs):
            outf.write(f"{subj} {obj}\n")


def read_applied_badxrefs(path):
    """Read a :func:`write_applied_badxrefs` file into ``(subject, object)`` pairs.

    :raises ValueError: if ``path`` does not start with ``APPLIED_BADXREFS_HEADER`` -- above all when it is the repo's
        ``input_data/chemical_badxrefs.txt`` rather than the copy a build wrote.
    """
    with open(path) as f:
        first = f.readline().rstrip("\n")
    if first != APPLIED_BADXREFS_HEADER:
        raise ValueError(
            f"{path} is not a list of applied bad xref pairs written by build_untyped_compendia() (its first line "
            f"is {first!r}, not {APPLIED_BADXREFS_HEADER!r}). Pass the build's "
            f"intermediate/chemicals/partials/applied_badxrefs.txt, not input_data/chemical_badxrefs.txt."
        )
    return read_badxrefs(path)


# The ChEBI SDF data-item tags make_chebi_relations() asks read_sdf() for, normalized the way
# normalize_sdf_tag() normalizes them: lowercased, spaces stripped, underscores kept.
#
# ChEBI renames these between releases and the parser silently omits a tag it does not recognize, so
# a rename empties the corresponding ingest without any error. That is how babel-1.18 shipped with
# no ChEBI secondary IDs at all: `Secondary ChEBI ID` had become `SECONDARY_ID`, and at the same time
# `PubChem Database Links` had split into separate Compound and Substance tags. Both of our keys
# stopped matching anything. `check_chebi_sdf_keys()` below now fails the build instead.
#
# Re-audit these against a new SDF with docs/sources/CHEBI/sdf_tags/audit_sdf_tags.py.
CHEBI_SDF_KEY_KEGG = "keggcompounddatabaselinks"
CHEBI_SDF_KEY_PUBCHEM = "pubchemcompounddatabaselinks"
CHEBI_SDF_KEY_INCHIKEY = "inchikey"

# The SDF's SECONDARY_ID tag is watched as a canary but no longer read: secondary IDs come from
# secondary_ids.tsv instead (see CHEBI_SECONDARY_IDS_HEADER), because the SDF lists only ChEBI
# entries that have a structure. Reading the SDF lost every secondary ID of a structureless entry,
# such as CHEBI:21241 of CHEBI:176783 "vitamin C" (#621).
CHEBI_SDF_KEY_SECONDARY_ID = "secondary_id"

# Only the KEGG, PubChem and InChIKey keys are consumed by make_chebi_relations(). chebiid is what
# read_sdf() keys its entries by, and secondary_id/chebiname/smiles are carried purely as canaries: they
# cost nothing to watch, and a rename that trips one of them says "ChEBI has reworked this file, re-audit all of it"
# well before the rename lands on a tag we do consume. check_chebi_sdf_keys() fails the build on any
# key in this set, canaries included -- that is deliberate. To stop watching one, delete it from here
# rather than softening the check.
CHEBI_SDF_KEYS = frozenset(
    {
        "chebiid",
        "chebiname",
        "smiles",
        CHEBI_SDF_KEY_SECONDARY_ID,
        CHEBI_SDF_KEY_KEGG,
        CHEBI_SDF_KEY_PUBCHEM,
        CHEBI_SDF_KEY_INCHIKEY,
    }
)

# Header of the file listing the ChEBI polymers whose structure is another substance's (find_unit_structure_chebis()),
# written by make_chebi_relations() and read by read_unit_structure_chebis().
UNIT_STRUCTURE_CHEBIS_TSV_HEADER = "chebi_id"

# ChEBI polymers whose InChIKey is that of a single molecule ChEBI has no record of, but another source does.
# find_unit_structure_chebis() finds a polymer that shares its InChIKey with another ChEBI record by itself; it can't
# see these. In 2026jul22 each led the molecule's clique, so CID 75282 and UNII:42Q902RIYE "ethylene glycol
# diacrylate" normalized to "poly(ethylene glycol diacrylate)" (#1394).
#
# Reviewed by hand on 2026-12-27, from the 375 polymers that have an InChIKey or PubChem link and share neither with a
# non-polymer ChEBI record. One is listed only if UNII, HMDB, MeSH or CAS (through PubChem) has the molecule as
# drawn, under that molecule's own name. The rest keep their structure because it leads to the right records:
# PubChem's own record of the polymer, or a drug's (polysorbate 80, colestipol, paromomycin sulfate). A name given by
# PubChem alone is not enough, since PubChem makes a CID of any structure it is sent, this one included. To review them
# again: docs/sources/CHEBI/scripts/polymer_inchikeys.py lists them with what each is merged with. In every build, the
# DuckDB check chebi_polymers_merged_with_other_sources_molecules reports new candidates, going by their names.
#
# List a polymer's acid and anion together: ChemicalParent groups cliques whose InChIKeys differ only in protonation, so
# the one left with its structure would be grouped with the molecule.
#
# Rerun that script after adding one, and read the cliques it says are joined: glom() refuses to put two InChIKeys in
# one clique, so a polymer without one can go where its key kept it out. CHEBI:16374 "menaquinone" is not listed for
# that reason, although its key is menaquinone-1's (CID 276204): without it, DrugCentral's mapping of menatetrenone
# (DrugCentral:1685) to it puts every menaquinone in menaquinone-4's clique.
CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE = frozenset(
    {
        "CHEBI:468",  # poly[(1->4)-beta-D-mannuronic acid]: UNII:A625BAU59G beta-D-mannopyranuronic acid
        "CHEBI:1269",  # 2-polyprenylphenol: UNII:DSD6L5GGZ9 2-(3-methyl-2-buten-1-yl)phenol
        "CHEBI:13796",  # S-polyprenyl-L-cysteine: CAS:71050-10-7, S-geranyl-L-cysteine (CID 88843433)
        "CHEBI:28624",  # tetrahydrofolyl-poly(glutamic acid): HMDB:HMDB0006825 tetrahydrofolyl-[Glu](2)
        "CHEBI:29379",  # metasilicic acid: CAS:57956-13-5, trisilicic acid (CID 11966309)
        "CHEBI:35414",  # N-monoacetylalkane-alpha,omega-diamine: CAS:4078-13-1, N-(3-aminopropyl)acetamide
        "CHEBI:53360",  # poly(ethylene glycol) methyl ether methacrylate: CAS:6976-93-8, 2-methoxyethyl methacrylate
        "CHEBI:53379",  # poly(ethylene glycol diacrylate): UNII:42Q902RIYE ethylene glycol diacrylate
        "CHEBI:53541",  # diamino-poly(ethylene glycol): UNII:FFW1773ZZ6 bis(2-aminoethyl) ether
        "CHEBI:53774",  # tergitol: UNII:ZMD36H3ESX 2-(p-nonylphenoxy)ethanol
        "CHEBI:60473",  # 5,10-methylenetetrahydrofolate polyglutamate: HMDB:HMDB0304209 5,10-methylenetetrahydrofolate
        "CHEBI:62731",  # 2-methoxy-6-(all-trans-polyprenyl)phenol: CAS:28012-18-2, the prenyl phenol (CID 14636489)
        "CHEBI:63044",  # jeffamine monoamine: CAS:1038338-13-4, 1-(2-aminopropoxy)-2-methoxyethane
        "CHEBI:64921",  # 3,4-dihydroxy-5-polyprenylbenzoic acid: CAS:101330-67-0, the prenyl acid (CID 57339269)
        "CHEBI:64694",  # 3,4-dihydroxy-5-polyprenylbenzoate: the anion of CHEBI:64921, whose key differs only in charge
        "CHEBI:84443",  # 3-methoxy-4-hydroxy-5-all-trans-polyprenylbenzoate: the anion of CHEBI:84442
        "CHEBI:85311",  # poly[(1->4)-beta-D-mannuronate]: the anion of CHEBI:468
        "CHEBI:84442",  # 3-methoxy-4-hydroxy-5-all-trans-polyprenylbenzoic acid: MESH:C080719 proglobeflowery acid
        "CHEBI:137935",  # S-polyprenyl-L-cysteine zwitterion: as CHEBI:13796
        "CHEBI:139326",  # methoxypoly(ethylene glycol)-maleimide: CAS:79364-17-3, 1-(2-methoxyethyl)maleimide
        "CHEBI:140522",  # [(1->4)-alpha-D-galacturonosyl methyl ester](n): UNII:JTJ6J39PVG methyl galacturonate
        "CHEBI:231819",  # 2-methoxy-6-all-trans-polyprenyl-1,4-benzoquinone: CAS:130223-26-6, the prenyl quinone
        "CHEBI:231829",  # 2-methoxy-5-methyl-6-all-trans-polyprenylbenzoquinone: CAS:1619244-01-7, the prenyl quinone
    }
)

# ChEBI polymers that keep their InChIKey and PubChem link although a non-polymer ChEBI record has the same structure,
# because other sources give the polymer itself that structure. Leaving the links out would not take the InChIKey out of
# the polymer's clique, only the ChEBI record. Check that with docs/sources/CHEBI/scripts/polymer_inchikeys.py before
# adding one.
CHEBI_POLYMERS_KEEPING_A_SHARED_STRUCTURE = frozenset(
    {
        # dermatan sulfate polyanion: PubChem's and DrugBank's dermatan sulfate (CID 32756, DB15880) have its InChIKey,
        # and its PubChem link is to that CID. The disaccharide's neutral form is CHEBI:145592.
        # Which of these records are the polysaccharide is a question for a chemist (#1604).
        "CHEBI:58465",
    }
)

# How to read database_accession.tsv. `source_id` names the database ChEBI recorded a value from; for
# MANUAL_X_REF, CITATION and REGISTRY_NUMBER that database is also the identifier's namespace (it is
# source.tsv's `prefix` column: kegg.compound, pubmed, reaxys).
#
# CAS is the exception. A CAS registry number is a shared identifier many databases redistribute, so
# there the namespace is fixed by `type` and source_id records only who supplied it -- `498-15-7`
# arrives under KEGG COMPOUND, ChemIDplus and NIST alike, and 27% of CAS values are shared across
# sources against 2 of 106,179 for CITATION.
#
# So a source_id match alone does not identify an accession, and the three constants below have to be
# applied together. See docs/sources/CHEBI/README.md, whose audit script regenerates that evidence.

# Sources whose MANUAL_X_REF rows we take, matched on source.tsv's `name` column rather than on the
# current id numbers (45 and 68) so that a renumbering raises instead of silently emptying this
# ingest -- the same failure mode as the SDF tag renames.
CHEBI_DBX_SOURCE_NAMES = {
    "KEGG COMPOUND": KEGGCOMPOUND,
    "PubChem Compound": PUBCHEMCOMPOUND,
}

# The type whose accession_number is the source database's own identifier. Restricting to it is what
# keeps shared-namespace rows out: `17  7  498-15-7  CAS  1  45` is a CAS registry number ChEBI
# sourced *from* KEGG COMPOUND, not a KEGG accession, and taking source_id at face value would emit
# 10,615 such CAS numbers as KEGG/PubChem CURIEs.
#
# Ingesting those rows as CAS: xrefs in their own right is issue #956, not an oversight here.
CHEBI_DBX_ACCESSION_TYPE = "MANUAL_X_REF"

# Curation states we accept, resolved by name against status.tsv. ChEBI also publishes SUBMITTED
# rows -- a depositor's unreviewed claim -- which we exclude: 793 of the KEGG COMPOUND rows and 30 of
# the 55 PubChem Compound ones, so the exclusion costs little and these feed glom() as equivalences.
#
# Whether SUBMITTED is in fact reviewed by some other route is issue #957; if it turns out to be
# trustworthy, adding it here is the whole change.
CHEBI_DBX_ACCEPTED_STATUSES = frozenset({"CHECKED", "OK"})

# The header of ChEBI's flat_files/secondary_ids.tsv: one row per secondary ID, both columns bare
# ChEBI numbers (`176783  21241` makes CHEBI:21241 a secondary ID of CHEBI:176783 "vitamin C"). It
# covers every ChEBI entry, with or without a structure, where the SDF's SECONDARY_ID tag covers only
# the entries with one: in the 2026-12 release the two agree on every entry in the SDF, and the flat
# file adds 2,401 secondary IDs on 1,185 structureless entries (#621;
# docs/sources/CHEBI/scripts/compare_secondary_ids.py recounts this).
CHEBI_SECONDARY_IDS_HEADER = ["compound_id", "secondary_id"]


def write_untyped_compendium(path, cliques):
    """Write `cliques` to `path` as JSONL: one sorted array of CURIEs per line.

    This is the handoff between the `untyped_chemical_compendia` and `chemical_compendia` rules --
    the largest clique state in Babel, ~20 GB at production scale. It previously held
    ``repr(set(...))`` read back with ``ast.literal_eval``: Python source used as a wire format
    between two rules, which is both the slowest deserializer in the standard library and
    unreadable by anything that is not Python. Measured over a 53 MB replicated anatomy clique state,
    the ``repr(set)`` round trip took 11.80 s (1.30 s to write, 10.50 s to read) against JSONL's
    5.00 s (2.07 s + 2.93 s): 2.4x. Scaled to babel-1.18's 256 million chemical identifiers, that is
    ~985 s against ~418 s, about 9.5 minutes saved per build. The harness that measured this,
    ``docs/rust-decision/boundary_cost.py``, comes from NCATSTranslator/Babel#988 and is carried
    into NCATSTranslator/Babel#1091; neither has merged yet.

    Members are sorted within each line, so a given clique always serialises to the same text and
    two builds' files can be compared with `sort | diff` rather than being re-parsed. Line *order*
    is still whatever the set iterates in and is not stable between runs; sorting ~100M lines to
    fix that would cost more than the diffability is worth.
    """
    with open(path, "w") as outf:
        for clique in cliques:
            outf.write(json.dumps(sorted(clique)) + "\n")


def read_untyped_compendium(path):
    """Read the file written by :func:`write_untyped_compendium` into a set of frozensets.

    :raises RuntimeError: if the file is in the pre-JSONL ``repr(set)`` format. Snakemake will not
        rebuild a partial that is newer than its inputs, so a tree carried over from an older
        checkout arrives here in the old format; saying so beats failing inside the JSON parser.
    """
    cliques = set()
    with open(path) as inf:
        for line_number, line in enumerate(inf, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("{"):
                raise RuntimeError(
                    f"{path} line {line_number} is in the pre-JSONL `repr(set)` format written by "
                    f"an older Babel. Delete it and Snakemake will rerun untyped_chemical_compendia, "
                    f"which rewrites it along with that rule's other outputs: rm {path}"
                )
            cliques.add(frozenset(json.loads(stripped)))
    return cliques


def get_type_from_smiles(smiles):
    if "." in smiles:
        return MOLECULAR_MIXTURE
    else:
        return SMALL_MOLECULE


def write_umls_ids(mrsty, outfile, *, umls_labels, mesh_ownership=None):
    """Select the UMLS CUIs the chemical pipeline claims by semantic type.

    ``mesh_ownership`` (the umls_mesh_ownership rule's output) makes a CUI follow its MeSH descriptor
    (umls.apply_mesh_ownership): a CUI another pipeline owns is dropped here and a CUI this pipeline owns is added.
    The protein semantic-type blocklist below still applies to typing by semantic type; a T116 CUI whose MeSH
    descriptor is in a chemical D-tree re-enters through MeSH ownership, which runs after the blocklist
    (https://github.com/NCATSTranslator/Babel/issues/308).
    """
    groups = [
        "A1.4.1.1.1.1",  # antibiotic
        "A1.4.1.1.3.2",  # Hormone
        "A1.4.1.1.3.4",  # Vitamin
        "A1.4.1.1.3.5",  # Immunologic Factor
        "A1.4.1.1.4",  # Indicator, Reagent, or Diagnostic Aid
        "A1.4.1.2",  # Chemical Viewed Structurally
        "A1.4.1.2.1",  # Organic Chemical
        "A1.4.1.2.1.5",  # Nucleic Acid, Nucleoside, or Nucleotide
        "A1.4.1.2.2",  # Inorganic Chemical
        "A1.4.1.2.3",  # Element, Ion, or Isotope
        "A1.3.3",  # Clinical Drug
    ]
    # Leaving out these ones:
    exclude_umls_sty_trees = {
        "A1.4.1.1.3.6",  # Receptor
        "A1.4.1.1.3.3",  # Enzyme
        "A1.4.1.2.1.7",  # Amino Acid, Peptide, or Protein
    }
    umlsmap = {a: CHEMICAL_ENTITY for a in groups}
    umlsmap["A1.3.3"] = DRUG
    umls.write_umls_ids(
        mrsty,
        umlsmap,
        outfile,
        blocklist_umls_semantic_type_tree=exclude_umls_sty_trees,
        umls_labels=umls_labels,
        mesh_ownership=mesh_ownership,
        pipeline="chemicals",
    )


def write_rxnorm_ids(infile, outfile):
    groups = [
        "A1.4.1.1.1.1",  # antibiotic
        "A1.4.1.1.3.2",  # Hormone
        "A1.4.1.1.3.3",  # Enzyme
        "A1.4.1.1.3.4",  # Vitamin
        "A1.4.1.1.3.5",  # Immunologic Factor
        "A1.4.1.1.4",  # Indicator, Reagent, or Diagnostic Aid
        "A1.4.1.2",  # Chemical Viewed Structurally
        "A1.4.1.2.1",  # Organic Chemical
        "A1.4.1.2.1.5",  # Nucleic Acid, Nucleoside, or Nucleotide
        "A1.4.1.2.2",  # Inorganic Chemical
        "A1.4.1.2.3",  # Element, Ion, or Isotope
        "A1.4",  # Substance
        "A1.3.3",  # Clinical Drug
        "A1.4.1.1.1",  # Pharmacologic Substance
    ]
    # Leaving out these ones:
    filter_types = [
        "A1.4.1.1.3.6",  # Receptor
        "A1.4.1.2.1.7",
    ]  # Amino Acid, Peptide, or Protein
    umlsmap = {a: CHEMICAL_ENTITY for a in groups}
    umlsmap["A1.3.3"] = DRUG
    umlsmap["A1.4.1.1.1"] = DRUG
    umls.write_rxnorm_ids(umlsmap, filter_types, infile, outfile, prefix=RXCUI, styfile="RXNSTY.RRF")


def build_chemical_umls_relationships(mrconso, idfile, outfile, metadata_yaml):
    umls.build_sets(
        mrconso,
        idfile,
        outfile,
        {"MSH": MESH, "DRUGBANK": DRUGBANK, "RXNORM": RXCUI},
        provenance_metadata_yaml=metadata_yaml,
    )


# The UMLS atoms that tie a CUI to one FDA substance, as MRCONSO SAB -> term types:
# - MTHSPL "SU" (substance) atoms, whose code is the substance's UNII. The other MTHSPL term types (DP,
#   MTH_RXN_DP) are drug products whose codes are SPL set ids, and 518 SU atoms carry the code NOCODE.
# - NCI "PT" (preferred term) atoms, whose code is an NCIt concept that the FDA UNII record of the same
#   substance also names. Every NCIt code has exactly one PT atom. The other NCI term types must not be used:
#   SY and BN atoms put one code on many CUIs (NCIt C422 "Dexamethasone" reaches 62 CUIs through brand names
#   such as Decadron and Baycadron).
# Measured against UMLS 2026AA; see docs/sources/UMLS/UmlsUnii.md.
UMLS_UNII_MTHSPL_TTYS = frozenset({"SU"})
UMLS_UNII_NCI_TTYS = frozenset({"PT"})


def build_umls_unii_relationships(mrconso, unii_records, umls_ids, unii_ids, outfile, metadata_yaml):
    """Concord UMLS CUIs to UNIIs, by the CUI's SPL substance code and by the NCIt concept its UNII record names.

    Neither UniChem (structures only) nor the UMLS concord (MeSH, DrugBank, RxNorm) links a UNII with no
    structure -- a biologic, polymer, oligonucleotide or mixture -- to its CUI, so the two sat in separate
    cliques under the same name. UMLS and FDA both assert the link: MTHSPL substance atoms carry the UNII,
    and the FDA UNII record carries the NCIt concept that UMLS gives the CUI.

    A pair is written only when it is **one-to-one over both routes together**: the CUI reaches exactly one
    UNII and the UNII is reached by exactly one CUI. A CUI with two UNIIs is usually one concept standing for
    two forms FDA keeps apart (``UMLS:C0972333`` "vardenafil hydrochloride" reaches the trihydrate's UNII
    through SPL and the anhydrous UNII through NCIt), and writing both would join their cliques through the
    CUI. The count is taken over every CUI and every UNII in the two sources, before the ids-file filters
    below, so an ambiguity involving a CUI or UNII outside this pipeline still counts. A UNII the CUI's clique
    holds through an older concord is out of this function's sight; build_untyped_compendia() refuses those
    joins (CONCORDS_JOINING_ONE_PER_CLIQUE).

    :param mrconso: The file path of MRCONSO.RRF.
    :param unii_records: The file path of Latest_UNII_Records.txt.
    :param umls_ids: This pipeline's ``ids/UMLS``; only its CUIs are concorded.
    :param unii_ids: This pipeline's ``ids/UNII``; only its UNIIs are concorded. write_unii_ids() leaves out
        whole organisms, and a concord alone would otherwise bring one into a chemical clique.
    :param outfile: The concord to write, ``CUI<tab>eq<tab>UNII``, sorted.
    :param metadata_yaml: Where to write the concord's provenance.
    :return: A Counter of candidate pairs by outcome ("written", or "dropped: <reason>").
    :raises RuntimeError: if the UNII records have no NCIT column, or either route links no CUI to a UNII. Half the
        concord would be missing, and the one-to-one count would miss that half's ambiguities, so the other half
        would write pairs it should refuse.
    """
    known_uniis = set()
    ncit_to_uniis = defaultdict(set)
    for row in read_unii_records(unii_records):
        if "NCIT" not in row:
            raise RuntimeError(
                f"{unii_records} has no NCIT column (its columns: {list(row)}). If FDA renamed it, update the readers "
                f"of read_unii_records() that use it."
            )
        unii = f"{UNII}:{row['UNII']}"
        known_uniis.add(unii)
        ncit = (row["NCIT"] or "").strip()  # None if the row is short.
        if ncit:
            ncit_to_uniis[ncit].add(unii)
    atoms = umls.read_cui_to_source_ids(
        mrconso, {"MTHSPL": (UNII, UMLS_UNII_MTHSPL_TTYS), "NCI": (NCIT, UMLS_UNII_NCI_TTYS)}
    )
    routes = {
        # Drops NOCODE and the few SU codes that are not UNIIs.
        "MTHSPL": {cui: codes & known_uniis for cui, codes in atoms["MTHSPL"].items()},
        "NCI": {
            cui: set().union(*(ncit_to_uniis.get(code.split(":", 1)[1], ()) for code in codes))
            for cui, codes in atoms["NCI"].items()
        },
    }
    cui_to_uniis = defaultdict(set)
    for source, linked in routes.items():
        if not any(linked.values()):
            raise RuntimeError(
                f"{mrconso}'s {source} atoms link no CUI to a UNII in {unii_records}. UMLS may have renamed the source "
                f"or its term types (UMLS_UNII_MTHSPL_TTYS, UMLS_UNII_NCI_TTYS), or FDA the codes it is matched to."
            )
        for cui, uniis in linked.items():
            cui_to_uniis[cui] |= uniis
    unii_to_cuis = defaultdict(set)
    for cui, uniis in cui_to_uniis.items():
        for unii in uniis:
            unii_to_cuis[unii].add(cui)

    wanted_cuis = umls.read_umls_ids(umls_ids)
    wanted_uniis = umls.read_umls_ids(unii_ids)
    counts = Counter()
    pairs = []
    for cui, uniis in cui_to_uniis.items():
        for unii in uniis:
            if len(uniis) > 1:
                counts["dropped: CUI has several UNIIs"] += 1
            elif len(unii_to_cuis[unii]) > 1:
                counts["dropped: UNII has several CUIs"] += 1
            elif cui not in wanted_cuis:
                counts["dropped: CUI not in ids/UMLS"] += 1
            elif unii not in wanted_uniis:
                counts["dropped: UNII not in ids/UNII"] += 1
            else:
                counts["written"] += 1
                pairs.append((cui, unii))
    with open(outfile, "w") as outf:
        for cui, unii in sorted(pairs):
            outf.write(f"{cui}\teq\t{unii}\n")
    logger.info(f"UMLS-UNII concord: {dict(sorted(counts.items()))}")

    write_concord_metadata(
        metadata_yaml,
        name="build_umls_unii_relationships()",
        sources=[{"type": "UMLS", "name": "MRCONSO"}, {"type": "UNII", "name": "Latest_UNII_Records.txt"}],
        description=(
            "One-to-one CUI-UNII pairs from UMLS MTHSPL substance atoms and from NCI preferred-term atoms joined "
            f"to the NCIT column of {unii_records}, restricted to {umls_ids} and {unii_ids}."
        ),
        concord_filename=outfile,
    )
    return counts


# Concord basenames whose pairs build_untyped_compendia() applies through glom_without_joining_two(), mapped to
# the prefix that guard keeps to one per joined clique. UMLS_UNII: build_umls_unii_relationships() can only check
# that a pair is one-to-one within its own two routes. It cannot see a UNII the CUI's clique already holds
# through an older concord (a MeSH descriptor's or DrugBank record's UNII), and glom()'s INCHIKEY guard does not
# stop the join when either clique has no structure, so the pair would merge two FDA substances (a salt and its
# base, "X" and "X, UNSPECIFIED FORM"). Only the build's own cliques can answer this: glom() is transitive.
# UNII is not simply added to unique_prefixes for this file, because that would also refuse a CUI with no UNII
# joining a clique that some older concord already gave two UNIIs.
# A concord is recognized by its file's basename, so a script that calls build_untyped_compendia() on files of its own
# must name them as the pipeline does, or their pairs are glommed unguarded.
CONCORDS_JOINING_ONE_PER_CLIQUE = {"UMLS_UNII": UNII}


def glom_without_joining_two(dicts, pairs, prefix, unique_prefixes):
    """glom() each pair in turn, refusing one that would join two cliques that each hold a ``prefix`` CURIE.

    Pairs are applied one at a time, so a pair earlier in the list counts: two pairs can no more join two
    ``prefix`` CURIEs through one clique between them than one pair can. A CURIE in no clique yet stands for a
    clique of itself. Cliques that are already one are left to glom(), which leaves them alone.

    :param dicts: glom()'s clique state, updated in place.
    :param pairs: The concord pairs, as two-CURIE sequences.
    :param prefix: The prefix of which at most one clique in a join may hold any CURIEs.
    :param unique_prefixes: Passed through to glom().
    :return: The pairs refused, in order.
    """
    tag = f"{prefix}:"
    refused = []
    for a, b in pairs:
        side_a = dicts.get(a, {a})
        if b not in side_a:
            side_b = dicts.get(b, {b})
            if any(c.startswith(tag) for c in side_a) and any(c.startswith(tag) for c in side_b):
                refused.append((a, b))
                continue
        glom(dicts, [(a, b)], unique_prefixes=unique_prefixes)
    return refused


def build_chemical_rxnorm_relationships(conso, idfile, outfile, metadata_yaml):
    umls.build_sets(
        conso,
        idfile,
        outfile,
        {"MSH": MESH, "DRUGBANK": DRUGBANK},
        cui_prefix=RXCUI,
        provenance_metadata_yaml=metadata_yaml,
    )


def write_pubchem_ids(labelfile, smilesfile, outfile):
    # Trying to be memory efficient here.  We could just ingest the whole smilesfile which would make this code easier
    # but since they're already sorted, let's give it a shot
    with (
        open(labelfile) as inlabels,
        gzip.open(smilesfile, "rt", encoding="utf-8") as insmiles,
        open(outfile, "w") as outf,
    ):
        sn = -1
        flag_file_ended = False
        for labelline in inlabels:
            x = labelline.split("\t")[0]
            pn = int(Text.curie_suffix(x))
            while not flag_file_ended and sn < pn:
                line = insmiles.readline()
                if line == "":
                    # Get this: a blank line in readline() means that we've reached the end-of-file.
                    # (A '\n' would indicate that we've just read a blank line.)
                    flag_file_ended = True
                    break
                smiline = line.strip().split("\t")
                if len(smiline) != 2:
                    raise RuntimeError(f"Could not parse line from {smilesfile}: '{line}'")
                sn = int(smiline[0])

            if sn == pn:
                # We have a smiles for this id
                stype = get_type_from_smiles(smiline[1])
                outf.write(f"{x}\t{stype}\n")
            else:
                # sn > pn, we went past it.  No smiles for that
                print("no smiles:", x, pn, sn)
                outf.write(f"{x}\t{CHEMICAL_ENTITY}\n")


def write_mesh_ids(outfile, mesh_registry):
    """Write the chemical ids/MESH from MeSH trees D01-D26 and the SCR_Chemical records, leaving out every record
    with an NCBI Taxon registry number in mesh_registry (rule get_mesh_registry's TSV).

    Which D-trees chemicals takes, and which subtrees it leaves to protein, is declared in the chemicals and
    protein sections of src/datahandlers/mesh/tree_numbers.py. Chemicals' exclusions are derived from what
    protein owns, so the two can't drift (#735).

    The registry-number records are virus SCRs that NLM classes as SCR_Chemical but links to an NCBI Taxon ID,
    e.g. MESH:C000626778 "maize chlorotic mottle virus"; mesh.write_ids() leaves them to taxon (#1240).
    """
    mesh.write_pipeline_ids("chemicals", outfile, mesh_registry)


# def write_obo_ids(irisandtypes,outfile,exclude=[]):
#    order = [CHEMICAL_SUBSTANCE]
#    obo.write_obo_ids(irisandtypes, outfile, order, exclude=[])


def write_chebi_ids(outfile, secondary_ids, compounds):
    """Write every ChEBI chemical entity in UberGraph, with its Biolink type, to `outfile`.

    UberGraph still lists some IDs that ChEBI has retired (17 in 2026jul22), each of which would lead a clique
    of its own while write_compendium() also adds it to its replacement's clique (#1125). So a retired ID is
    written as its replacement, unless UberGraph lists that too. Writing the replacement, rather than only
    skipping the retired ID, keeps the entry when UberGraph's copy of ChEBI is older than the merge
    (replace_retired_chebi_types()).

    :param secondary_ids: ChEBI's secondary_ids.tsv (read_chebi_replacements()).
    :param compounds: ChEBI's compounds.tsv (likewise).
    """
    replacements = read_chebi_replacements(secondary_ids, compounds)
    # We're not using obo.write_obo_ids here because we need to 1) grab smiles as well and 2) figure out the types
    chemical_entity_id = f"{CHEBI}:24431"
    racimate_id = f"{CHEBI}:60911"
    mixture_id = f"{CHEBI}:60004"
    peptide_id = f"{CHEBI}:16670"
    uber = UberGraph()
    uberres_chems = uber.get_subclasses_and_smiles(chemical_entity_id)
    uberres_racimates = set([x["descendent"] for x in uber.get_subclasses_of(racimate_id)])  # no smiles for this one
    uberres_mixtures = set([x["descendent"] for x in uber.get_subclasses_of(mixture_id)])  # no smiles for this one
    uberres_peptides = set([x["descendent"] for x in uber.get_subclasses_of(peptide_id)])  # no smiles for this one
    rows = []
    for k in uberres_chems:
        desc = k["descendent"]
        if not desc.startswith("CHEBI"):
            continue
        if desc in uberres_racimates:
            ctype = MOLECULAR_MIXTURE
        elif desc in uberres_peptides:
            ctype = POLYPEPTIDE
        elif desc in uberres_mixtures:
            ctype = CHEMICAL_MIXTURE
        elif "SMILES" in k:
            # Is it a mixture?
            ctype = get_type_from_smiles(k["SMILES"])
        else:
            # What is it?
            ctype = CHEMICAL_ENTITY
        rows.append((desc, ctype))
    with open(outfile, "w") as idfile:
        for curie, ctype in replace_retired_chebi_types(rows, replacements):
            idfile.write(f"{curie}\t{ctype}\n")


def replace_retired_chebi_types(rows, replacements):
    """
    Return the (CURIE, Biolink type) `rows` of ids/CHEBI with each retired ID changed to its replacement, or left out
    if the replacement has a row of its own.

    Each CURIE is returned once. If two retired IDs with one replacement have different types, it gets the one
    config.yaml's chemical_type_order prefers, as a clique would. With a row for each, read_identifier_file() would
    keep the last, so the type would depend on the order UberGraph returned them in.

    :param rows: A list of (CURIE, Biolink type) pairs.
    :param replacements: read_chebi_replacements()'s mapping.
    """
    order = get_config()["chemical_type_order"]
    listed = {curie for curie, _ in rows}
    types = {}
    for curie, biolink_type in rows:
        current = replacements.get(curie, curie)
        if current != curie and current in listed:
            continue
        types[current] = min(types.get(current, biolink_type), biolink_type, key=order.index)
    return list(types.items())


def write_unii_ids(infile, outfile):
    """UNII contains a bunch of junk like leaves.   We are going to try to clean it a bit to get things
    that are actually chemicals.  In biolink 2.0 we cn revisit exactly what happens here."""
    with open(outfile, "w") as outf:
        for row in read_unii_records(infile):
            # Whole organisms / crude organism-derived substances (a plant or an eye of newt or
            # something) are not chemicals; skip them. UNII_ORGANISM_COLUMNS is the shared
            # definition, also used by the DrugBank food-and-extract retype (issue #828).
            if not any(row.get(col) for col in UNII_ORGANISM_COLUMNS):
                outf.write(f"{UNII}:{row['UNII']}\t{CHEMICAL_ENTITY}\n")


def write_drugbank_ids(infile, outfile):
    """We don't have a good drugbank source, so we're going to dig through unichem and get out drugbank ids."""
    # doublecheck so that we know we're getting the right value
    drugbank_id = "2"
    assert unichem_data_sources[drugbank_id] == DRUGBANK
    written = set()
    with open(infile) as inf, open(outfile, "w") as outf:
        header_line = inf.readline()
        assert header_line == UNICHEM_REFERENCE_TSV_HEADER, f"Incorrect header line in {infile}: {header_line}"
        for line in inf:
            x = line.rstrip().split("\t")
            if x[1] == drugbank_id:
                if x[2] in written:
                    continue
                dbid = f"{DRUGBANK}:{x[2]}"
                outf.write(f"{dbid}\t{CHEMICAL_ENTITY}\n")
                written.add(x[2])


def write_chemical_ids_from_labels_and_smiles(labelfile, smifile, outfile):
    smiles = {}
    with open(smifile) as inf:
        for line in inf:
            x = line.strip().split("\t")
            smiles[x[0]] = x[1]
    with open(labelfile) as inf, open(outfile, "w") as outf:
        for line in inf:
            hmdbid = line.split("\t")[0]
            if hmdbid in smiles:
                ctype = get_type_from_smiles(smiles[hmdbid])
            else:
                ctype = CHEMICAL_ENTITY
            outf.write(f"{hmdbid}\t{ctype}\n")


# The exact column list of GtoPdb's ligands.tsv, as parse_smifile() expects it. Any change upstream should stop
# the build rather than silently shift which column is read as the ID or the SMILES, so the header is compared
# against this list in full. Update it (and check the column names write_gtopdb_ids() passes) when GtoPdb changes
# the file.
GTOPDB_LIGANDS_COLUMNS = [
    '"Ligand ID"',
    '"Name"',
    '"Species"',
    '"Type"',
    '"Approved"',
    '"Withdrawn"',
    '"Labelled"',
    '"Radioactive"',
    '"PubChem SID"',
    '"PubChem CID"',
    '"UniProt ID"',
    '"Ensembl ID"',
    '"ChEMBL ID"',
    '"Ligand Subunit IDs"',
    '"Ligand Subunit Name"',
    '"Ligand Subunit UniProt IDs"',
    '"Ligand Subunit Ensembl IDs"',
    '"IUPAC name"',
    '"INN"',
    '"Synonyms"',
    '"SMILES"',
    '"InChIKey"',
    '"InChI"',
    '"GtoImmuPdb"',
    '"GtoMPdb"',
    '"Antibacterial"',
]


def parse_smifile(infile, outfile, smicol, idcol, pref, stripquotes=False):
    """Write a `CURIE<TAB>Biolink type` row for every ligand in GtoPdb's ligands.tsv, typed from its SMILES.

    `idcol` and `smicol` name the ID and SMILES columns exactly as the header spells them (quotes included); both
    must be in GTOPDB_LIGANDS_COLUMNS. The version line is skipped, the header must match GTOPDB_LIGANDS_COLUMNS
    exactly, and blank lines are skipped. With `stripquotes`, each field's surrounding double quotes are removed.
    Raises ValueError for an unknown column name, a modified header, or a data row before the header.
    """
    for param, column in (("idcol", idcol), ("smicol", smicol)):
        if column not in GTOPDB_LIGANDS_COLUMNS:
            raise ValueError(f"parse_smifile() {param}={column!r} is not a column of GTOPDB_LIGANDS_COLUMNS")
    # Both names are in the expected header, which a header row must match exactly, so these always succeed.
    idcol_index = GTOPDB_LIGANDS_COLUMNS.index(idcol)
    smicol_index = GTOPDB_LIGANDS_COLUMNS.index(smicol)
    seen_header = False
    with open(infile) as inf, open(outfile, "w") as outf:
        for line in inf:
            if not line.strip():
                # A blank line (such as a trailing one) has no columns to read.
                continue
            if line.startswith('"# GtoPdb Version'):
                # Version line! Skip.
                continue
            if line.startswith('"Ligand ID"'):
                # Header line! Check, then skip.
                header = line.strip().split("\t")
                if header != GTOPDB_LIGANDS_COLUMNS:
                    # An explicit raise rather than an assert, which `python -O` would skip.
                    raise ValueError(f"SMIFile {infile} has a modified header, please update: {header}")
                seen_header = True
                continue
            if not seen_header:
                # Also what a header that doesn't start with exactly '"Ligand ID"' (a BOM, leading whitespace, a
                # renamed first column) looks like, since it is then read as data.
                raise ValueError(f"SMIFile {infile} has a data row before its '\"Ligand ID\"' header: {line!r}")
            # Drop the line ending first, or the last field keeps it and stripquotes leaves a stray quote on it.
            x = line.rstrip("\r\n").split("\t")
            if stripquotes:
                x = [xi[1:-1] for xi in x]
            smi = x[smicol_index]
            dcid = f"{pref}:{x[idcol_index]}"
            ctype = get_type_from_smiles(smi)
            outf.write(f"{dcid}\t{ctype}\n")


def write_drugcentral_ids(infile, outfile):
    smicol = 1
    idcol = 0
    with open(infile) as inf, open(outfile, "w") as outf:
        for line in inf:
            x = line.strip().split("\t")
            if x[smicol] == "None":
                outf.write(f"{x[idcol]}\t{CHEMICAL_ENTITY}\n")
            else:
                outf.write(f"{x[idcol]}\t{get_type_from_smiles(x[smicol])}\n")


def write_gtopdb_ids(infile, outfile):
    parse_smifile(infile, outfile, '"SMILES"', '"Ligand ID"', GTOPDB, stripquotes=True)


def read_unit_structure_chebis(filename):
    """Read the ChEBI IDs make_chebi_relations() writes to its unit_structures_outfile, checking the header."""
    with open(filename) as inf:
        header = inf.readline().rstrip("\n")
        if header != UNIT_STRUCTURE_CHEBIS_TSV_HEADER:
            raise ValueError(f"{filename}: expected header {UNIT_STRUCTURE_CHEBIS_TSV_HEADER!r}, got {header!r}")
        return {line.rstrip("\n") for line in inf if line.strip()}


def write_unichem_concords(structfile, reffile, outdir, chebi_secondary_ids, chebi_compounds, *, excluded_records):
    """Write one UNICHEM_<source> concord per UniChem source: each record's CURIE -> its InChIKey.

    A row for a ChEBI ID that ChEBI has retired is dropped if UniChem has a row for the replacement, and moved to
    the replacement if not (redirect_retired_unichem_rows()). UniChem's structure for a retired ID is often one that
    ChEBI has since corrected: in 2026jul22 there were 15 such rows, every replacement had a row of its own, and 11
    of the 15 gave a different InChIKey from it. INCHIKEY is a unique prefix, so moving those could give the
    replacement the superseded structure, depending on row order (#1125). But when UniChem predates a merge into a
    new entry, the retired ID's row is all that links the structure to ChEBI.

    `excluded_records` are left out only after that. Leaving out a polymer's own row first would make its retired
    ID's row look like the only one, and move the repeat unit's InChIKey back onto the polymer.

    :param chebi_secondary_ids: ChEBI's secondary_ids.tsv (read_chebi_replacements()).
    :param chebi_compounds: ChEBI's compounds.tsv (likewise).
    :param excluded_records: CURIEs whose UniChem InChIKey describes something other than the record, left out of
        the concords: the ChEBI polymers find_unit_structure_chebis() finds, whose InChIKey is that of the repeat
        unit drawn inside the polymer bracket, a substance of its own. CHEBI:16838 "polyphosphate" has
        hydrogenphosphate's, and the row merged it into hydrogenphosphate's clique (issue #1394). Dropped here rather
        than in combine_unichem() so the concord files hold only what is glommed, as src/model/glom_edges.py assumes
        when it models the build.
    """
    chebi_replacements = read_chebi_replacements(chebi_secondary_ids, chebi_compounds)
    inchikeys = read_inchikeys(structfile)
    excluded_counts = Counter()
    concfiles = {}
    row_counts = {}
    # Held back until the whole file is read, which is when we know whether a replacement has a row of its own.
    chebi_pairs = []
    double_prefix_warned = set()  # sources where we already logged the strip-warning
    for num, name in unichem_data_sources.items():
        concname = f"{outdir}/UNICHEM_{name}"
        print(concname)
        concfiles[num] = open(concname, "w")
        row_counts[num] = 0
    try:
        with open(reffile) as inf:
            header_line = inf.readline()
            assert header_line == UNICHEM_REFERENCE_TSV_HEADER, f"Incorrect header line in {reffile}: {header_line}"
            for line in inf:
                x = line.rstrip().split("\t")
                src_id = x[1]
                compound_id = x[2]
                if src_id not in unichem_data_sources:
                    # rule filter_unichem re-runs when data_sources changes (its params), so this
                    # means the filtered file came from somewhere else or an older checkout.
                    raise RuntimeError(
                        f"{reffile} has a row for UniChem source {src_id!r}, which is not in "
                        f"unichem_data_sources (src/datahandlers/unichem.py): it was filtered for a different "
                        f"list of sources. Delete it and re-run rule filter_unichem."
                    )
                expected_prefix = unichem_data_sources[src_id]
                outf = concfiles[src_id]
                assert x[3] == "1", (  # Only '1' (current) assignments should be in this file
                    f"Expected assignment '1' (current) but got {x[3]!r} for src_id={src_id!r}, "
                    f"compound_id={compound_id!r}; filter_unichem should have excluded non-current rows "
                    f"(see https://chembl.gitbook.io/unichem/definitions/what-is-an-assignment)"
                )

                # Guard against UniChem embedding the prefix inside the compound ID.
                # e.g. CHEBI source stores "CHEBI:12345" instead of bare "12345".
                if ":" in compound_id:
                    embedded_prefix, bare_id = compound_id.split(":", 1)
                    if embedded_prefix == expected_prefix:
                        # Double prefix — strip the embedded one and warn once per source.
                        if src_id not in double_prefix_warned:
                            logger.warning(
                                f"UniChem source {src_id} ({expected_prefix}): compound ID already contains "
                                f"the prefix (e.g. {compound_id!r}). Stripping embedded prefix. "
                                f"Consider reporting this to UniChem."
                            )
                            double_prefix_warned.add(src_id)
                        compound_id = bare_id
                    else:
                        raise ValueError(
                            f"UniChem source {src_id} ({expected_prefix}): compound ID {compound_id!r} "
                            f"contains an unexpected embedded prefix {embedded_prefix!r}. "
                            f"Expected either a bare ID or one prefixed with {expected_prefix!r}. "
                            f"Update unichem_data_sources in src/datahandlers/unichem.py if this source "
                            f"has changed its identifier scheme."
                        )

                curie = f"{expected_prefix}:{compound_id}"
                # Counted before any row is left out, so a source whose rows are all left out isn't reported as gone.
                row_counts[src_id] += 1
                if expected_prefix == CHEBI:
                    chebi_pairs.append((curie, inchikeys[x[0]]))
                    continue
                if curie in excluded_records:
                    excluded_counts[expected_prefix] += 1
                    continue
                outf.write(f"{curie}\toio:equivalent\t{inchikeys[x[0]]}\n")
        for num, name in unichem_data_sources.items():
            if name == CHEBI:
                for curie, inchikey in redirect_retired_unichem_rows(chebi_pairs, chebi_replacements):
                    if curie in excluded_records:
                        excluded_counts[CHEBI] += 1
                        continue
                    concfiles[num].write(f"{curie}\toio:equivalent\t{inchikey}\n")
    finally:
        for outf in concfiles.values():
            outf.close()

    empty_sources = [(num, unichem_data_sources[num]) for num, count in row_counts.items() if count == 0]
    if empty_sources:
        descriptions = ", ".join(f"{name!r} (source ID {num!r})" for num, name in empty_sources)
        raise RuntimeError(
            f"UniChem reference file produced no entries for the following sources: {descriptions}. "
            f"These sources may have been removed or renumbered in the current UniChem release. "
            f"To fix: remove them from unichem_data_sources in src/datahandlers/unichem.py and "
            f"from unichem_datasources (and chemical_labels/chemical_ids if present) in config.yaml, "
            f"then rerun this step."
        )
    logger.info(
        f"Left {sum(excluded_counts.values()):,} excluded records out of the UniChem concords: {dict(excluded_counts)}"
    )


def read_inchikeys(struct_file):
    # struct header [0'uci', 1'standardinchi', 2'standardinchikey'],
    inchikeys = {}
    with gzip.open(struct_file, "rt") as inf:
        header_line = inf.readline()
        assert header_line == UNICHEM_STRUCT_TSV_HEADER, f"Unexpected header line in {struct_file}: {header_line}"
        for sline in inf:
            line = sline.rstrip().split("\t")
            if len(line) == 0:
                continue
            uci = line[0]
            inchikeys[uci] = f"{INCHIKEY}:{line[2]}"
    return inchikeys


# UniChem sources whose record->InChIKey concords combine_unichem() passes through remove_overused_xrefs(): a key
# claimed by two or more records of one of these sources loses all of those links. Module-level so that
# src/model/glom_edges.py can reproduce the build's filtering exactly rather than keeping its own copy.
UNICHEM_OVERUSED_XREF_PREFIXES = (UNII, KEGGCOMPOUND, DRUGCENTRAL)


def combine_unichem(concordances, output):
    """Glom the structure concords (identifier -> INCHIKEY) into the partial every chemical clique grows from.

    :param concordances: the UNICHEM_* concords, plus the concords in config.yaml's
        chemical_structure_concords: sources whose own InChIKeys are used instead of UniChem's (PubChem
        #1207, GtoPdb #1206). Each file must have a single prefix in its first column.
    :param output: the JSONL partial, one list of CURIEs per line.

    INCHIKEY is a unique prefix, so one clique holds one structure, and two identifiers given the same
    key share a clique. remove_overused_xrefs() is applied only to UNICHEM_OVERUSED_XREF_PREFIXES; for
    every other source a key shared by several identifiers merges them. GtoPdb relies on that: it gives
    a radiolabelled ligand its unlabelled compound's key (GTOPDB:1247 and GTOPDB:1204, histamine), and
    filtering shared keys would strip the structure from both.
    """
    # The same key as build_untyped_compendia(), and both rules declare it as a param so an edit reruns
    # both: the UniChem grouping and the build can't disagree.
    unique_prefixes = unique_prefixes_from_config("chemical_unique_prefixes")
    dicts = {}
    for infile in concordances:
        print(infile)
        print("loading", infile)
        pairs = []

        # We will want to only remove overused xrefs for specific prefixes.
        # UniChem files should only have a single prefix in the first column,
        # but out of paranoia we'll double-check that. The prefix is parsed from the first row only,
        # and every later row is checked with a startswith() against it: PUBCHEM_INCHIKEY has
        # over 100 million rows, and splitting and hashing every subject just to confirm one fact
        # about the whole file was a measurable share of reading it.
        prefix_to_check = None
        expected_subject_start = None

        # 2-tuples, handed to glom() as they are: see read_concord_pairs() for why not sets or lists.
        for subject, obj in read_concord_pairs(infile):
            if prefix_to_check is None:
                prefix_to_check = Text.get_prefix(subject)
                expected_subject_start = prefix_to_check + ":"
            elif not subject.startswith(expected_subject_start):
                raise RuntimeError(
                    f"Multiple prefixes found in {infile}: {prefix_to_check} and {subject.split(':', 1)[0]} "
                    f"(at {subject}). All UNICHEM files should have exactly one prefix."
                )
            pairs.append((subject, obj))

        # Was there a prefix at all in the first column?
        if prefix_to_check is None:
            raise RuntimeError(
                f"No prefixes found in {infile} (file may be empty or have no valid CURIE in column 1). All UNICHEM files should have exactly one prefix."
            )

        # Only remove overused xrefs for specific prefixes
        # Reassigned rather than copied, so the unfiltered list can be freed before glom() runs.
        if prefix_to_check in UNICHEM_OVERUSED_XREF_PREFIXES:
            pairs = remove_overused_xrefs(pairs)
        glom(dicts, pairs, unique_prefixes=unique_prefixes)
    chem_sets = set([frozenset(x) for x in dicts.values()])
    with jsonlines.open(output, mode="w") as writer:
        for chemset in chem_sets:
            writer.write(list(chemset))


def read_partial_unichem(unichem_partial):
    chem_sets = {}
    with jsonlines.open(unichem_partial) as reader:
        for chemlist in reader:
            chemset = set(chemlist)
            for element in chemset:
                chem_sets[element] = chemset
    return chem_sets


def is_cas(thing):
    # The last digit in a CAS is a checksum. We could use, but are not atm.
    x = thing.split("-")
    if len(x) != 3:
        return False
    if len(x[-1]) != 1:
        return False
    for xi in x:
        if not xi.isnumeric():
            return False
    return True


def make_pubchem_cas_concord(pubchemsynonyms, outfile, metadata_yaml):
    with open(pubchemsynonyms) as inf, open(outfile, "w") as outf:
        for line in inf:
            x = line.strip().split("\t")
            if is_cas(x[1]):
                outf.write(f"{x[0]}\txref\tCAS:{x[1]}\n")

    write_concord_metadata(
        metadata_yaml,
        name="make_pubchem_cas_concord()",
        description="make_pubchem_cas_concord() creates xrefs from PUBCHEM identifiers in the PubChem synonyms file "
        + f"({pubchemsynonyms}) to Chemical Abstracts Service (CAS) identifiers.",
        concord_filename=outfile,
    )


def make_pubchem_mesh_concord(pubcheminput, meshlabels, outfile, metadata_yaml):
    mesh_label_to_id = {}
    # Meshlabels has all kinds of stuff. e.g. these are both in there:
    # MESH:D014867    Water
    # MESH:M0022883   Water
    # but we only want the ones that are MESH:D... or MESH:C....
    with open(meshlabels) as inf:
        for line in inf:
            x = line.strip().split("\t")
            if Text.curie_suffix(x[0])[0] in ["C", "D"]:
                mesh_label_to_id[x[1]] = x[0]
    # The pubchem - mesh pairs are supposed to be ordered in this file such that the
    # first mapping is the 'best' i.e. the one most frequently reported.
    # We will only use the first one
    used_pubchem = set()
    with open(pubcheminput) as inf, open(outfile, "w") as outf:
        for line in inf:
            x = line.strip().split("\t")  # x[0] = puchemid (no prefix), x[1] = mesh label
            if x[0] in used_pubchem:
                continue
            try:
                mesh_id = mesh_label_to_id[x[1]]
            except Exception:
                print(f"no mesh for label {x[1]}")
                continue
            outf.write(f"{PUBCHEMCOMPOUND}:{x[0]}\txref\t{mesh_id}\n")
            used_pubchem.add(x[0])

    write_concord_metadata(
        metadata_yaml,
        name="make_pubchem_mesh_concord()",
        description=f"make_pubchem_mesh_concord() loads MeSH labels from {meshlabels}, then creates xrefs from PubChem "
        + f"identifiers in the PubChem input file ({pubcheminput}) to those MeSH identifiers using the labels as keys.",
        concord_filename=outfile,
    )


def build_drugcentral_relations(infile, outfile, metadata_yaml, chebi_secondary_ids, chebi_compounds, *, badxrefs):
    """Write DrugCentral's xrefs as a concord, naming the current ChEBI entry where DrugCentral names one that
    ChEBI has retired (redirect_retired_chebi_ids(); `chebi_secondary_ids` and `chebi_compounds` are ChEBI's
    secondary_ids.tsv and compounds.tsv, and `badxrefs` is the file build_untyped_compendia() will be given)."""
    prefixmap = {
        "CHEBI": CHEBI,
        "ChEMBL_ID": CHEMBLCOMPOUND,
        "DRUGBANK_ID": DRUGBANK,
        "IUPHAR_LIGAND_ID": GTOPDB,
        "MESH_DESCRIPTOR_UI": MESH,
        "PUBCHEM_CID": PUBCHEMCOMPOUND,
        "UMLSCUI": UMLS,
        "UNII": UNII,
    }
    external_id_col = 1
    external_ns_col = 2
    drugcentral_id_col = 3
    pairs = []
    with open(infile) as inf:
        for line in inf:
            parts = line.strip().split("\t")
            # print(parts)
            if len(parts) < 4:
                continue
            external_ns = parts[external_ns_col]
            if external_ns not in prefixmap:
                continue
            # print('ok')
            pairs.append(
                (f"{DRUGCENTRAL}:{parts[drugcentral_id_col]}", f"{prefixmap[external_ns]}:{parts[external_id_col]}")
            )
    replacements = read_chebi_replacements(chebi_secondary_ids, chebi_compounds)
    with open(outfile, "w") as outf:
        for drugcentral_id, xref in redirect_retired_chebi_ids(pairs, replacements, bad_pairs=read_badxrefs(badxrefs)):
            outf.write(f"{drugcentral_id}\txref\t{xref}\n")

    write_concord_metadata(
        metadata_yaml,
        name="build_drugcentral_relations()",
        description=f"Build xrefs from DrugCentral ({infile}) to {DRUGCENTRAL} using the prefix map {prefixmap}.",
        concord_filename=outfile,
    )


def make_pubchem_inchikey_concord(infile, outfile):
    """Write PubChem's own CID -> InChIKey table as a structure concord.

    :param infile: PubChem's CID-InChI-Key.gz: one line per CID, tab-separated CID, InChI, InChIKey.
    :param outfile: the concord, one `PUBCHEM.COMPOUND:<cid> oio:equivalent INCHIKEY:<key>` row per CID.

    Babel read these keys from UniChem until UniChem's stopped matching PubChem's (#1207). The file
    is streamed, since it holds some 125 million rows. A line that is not three columns, or whose key
    is not the 27 characters of an InChIKey, raises: a reshaped file must not become a concord that
    quietly gives every CID the wrong structure, or none.
    """
    with gzip.open(infile, "rt") as inf, open(outfile, "w") as outf:
        for line_number, line in enumerate(inf, start=1):
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 3 or not parts[0].isdigit() or len(parts[2]) != 27:
                raise ValueError(
                    f"{infile} line {line_number}: expected a CID, an InChI and a 27-character InChIKey, got {line!r}"
                )
            outf.write(f"{PUBCHEMCOMPOUND}:{parts[0]}\toio:equivalent\t{INCHIKEY}:{parts[2]}\n")


def make_gtopdb_relations(infile, outfile, metadata_yaml):
    with open(infile) as inf, open(outfile, "w") as outf:
        h = inf.readline()
        # We might have a header/version line. If so, skip to the next line.
        if h.startswith('"# GtoPdb Version'):
            h = inf.readline()
        h = h.strip().split("\t")
        gid_index = h.index('"Ligand ID"')
        inchi_index = h.index('"InChIKey"')
        for line in inf:
            x = line.strip().split("\t")
            if x[inchi_index] == '""':
                continue
            gid = f"{GTOPDB}:{x[gid_index][1:-1]}"
            inchi = f"{INCHIKEY}:{x[inchi_index][1:-1]}"
            outf.write(f"{gid}\txref\t{inchi}\n")

    write_concord_metadata(
        metadata_yaml,
        name="make_gtopdb_relations()",
        description=f"Transform Ligand ID/InChIKey mappings from {infile} into a concord.",
        concord_filename=outfile,
    )


def split_chebi_sdf_values(value_lines):
    """
    Split the value lines of a ChEBI SDF data item into individual values.

    ChEBI packs multiple values for one tag as a semicolon-delimited list, so a tag whose value is
    "C00001;C00002" is two KEGG accessions, not one. Splitting matters for correctness, not just
    completeness: joining an unsplit value onto a prefix produces a CURIE like
    `KEGG.COMPOUND:C00001;C00002` that matches nothing downstream.

    read_sdf() always hands back a *list* of the lines under a tag, so this iterates lines as well
    as splitting each one. In the babel-1.18 SDF no tag we read spans more than one line -- only
    `DEFINITION`, which we don't read, does (5 entries) -- but the older code here concatenated
    multiple lines, so the behaviour is kept rather than assumed away.

    :param value_lines: The list of raw value lines read for one tag.
    :return: A list of individual values, stripped, with empties dropped.
    """
    values = []
    for line in value_lines:
        for value in line.split(";"):
            value = value.strip()
            if value:
                values.append(value)
    return values


def read_chebi_lookup_ids(lookup_tsv, wanted_names=None):
    """
    Map id -> name for the wanted rows of one of ChEBI's id/name lookup tables.

    database_accession.tsv refers to both its source and its curation status by number only;
    source.tsv and status.tsv are the lookup tables. Resolving by name means a ChEBI renumbering
    fails here rather than quietly changing which rows we accept, which is exactly how the SDF tag
    renames went unnoticed.

    Note that on database_accession.tsv a source_id identifies the *target* database only on
    MANUAL_X_REF rows -- on rows of other types it records where ChEBI sourced the value instead,
    which is why callers must pair the source with CHEBI_DBX_ACCESSION_TYPE rather than matching on
    the source alone.

    :param lookup_tsv: Path to a ChEBI lookup table whose first two columns are `id` and `name`
        (source.tsv, status.tsv).
    :param wanted_names: The names to look up, or None for every row (in which case there is nothing
        to be missing, so no completeness check runs -- used for labelling, not for matching).
    :return: {id -> name}, restricted to wanted_names.
    :raise ValueError: If the header is not id/name, or any wanted name is absent from the file.
    """
    ids_by_name = {}
    # Gzip-aware so the documented audit invocation, which points straight at the FTP downloads,
    # works on the .tsv.gz files as well as the pipeline's decompressed copies.
    with open_maybe_gzipped(lookup_tsv) as inf:
        header = inf.readline().rstrip("\n").split("\t")
        if header[:2] != ["id", "name"]:
            raise ValueError(
                f"Unexpected columns in ChEBI lookup file {lookup_tsv}: {header}. "
                f"Expected it to start with 'id' and 'name'."
            )
        for line in inf:
            row = line.rstrip("\n").split("\t")
            if len(row) < 2:
                continue
            if wanted_names is None or row[1] in wanted_names:
                ids_by_name[row[0]] = row[1]

    missing = set() if wanted_names is None else set(wanted_names) - set(ids_by_name.values())
    if missing:
        raise ValueError(
            f"ChEBI lookup file {lookup_tsv} does not list these expected names: {sorted(missing)}. "
            f"ChEBI has probably renamed them; update the matching constant in chemicals.py."
        )
    return ids_by_name


def check_chebi_sdf_keys(chebi_sdf_dat, sdf):
    """
    Fail if any tag make_chebi_relations() reads is absent from every entry of the ChEBI SDF.

    This is the ChEBI SDF's equivalent of checking a CSV header. read_sdf() matches tags by exact
    string and drops anything it doesn't recognize, so when ChEBI renames a tag the ingest doesn't
    error -- it just produces nothing for that field, for every compound, and the build completes
    looking healthy. babel-1.18 shipped that way: `Secondary ChEBI ID` had become `SECONDARY_ID`,
    so every ChEBI secondary identifier silently stopped normalizing.

    Checking key presence rather than merely "did we write a non-zero number of rows" means the
    error names the tag that vanished, which is the part that takes the time to work out.

    :param chebi_sdf_dat: The parsed SDF, as returned by read_sdf().
    :param sdf: The SDF filename, for the error message.
    :raise ValueError: If any key in CHEBI_SDF_KEYS appears in no entry at all.
    """
    keys_seen = set()
    for props in chebi_sdf_dat.values():
        keys_seen.update(props.keys())

    missing = CHEBI_SDF_KEYS - keys_seen
    if missing:
        raise ValueError(
            f"ChEBI SDF file {sdf} contains no entries carrying these expected tags: "
            f"{sorted(missing)}. ChEBI has probably renamed them -- re-audit the file's tags with "
            f"docs/sources/CHEBI/sdf_tags/audit_sdf_tags.py and update CHEBI_SDF_KEYS to match."
        )


def read_chebi_secondary_ids(secondary_ids_tsv):
    """
    Yield (primary CURIE, secondary CURIE) pairs from ChEBI's secondary_ids.tsv.

    Raises rather than skipping a row it can't read: the file is small (~19,000 rows) and every row in
    the 2026-12 release is two bare integers, so anything else means ChEBI changed the format, and a
    skipped row is a secondary ID that silently stops normalizing.

    :param secondary_ids_tsv: The path to secondary_ids.tsv, gzipped or not.
    :raise ValueError: If the header isn't CHEBI_SECONDARY_IDS_HEADER, or a row isn't two integers.
    """
    with open_maybe_gzipped(secondary_ids_tsv) as inf:
        header = inf.readline().rstrip("\n").split("\t")
        if header != CHEBI_SECONDARY_IDS_HEADER:
            raise ValueError(
                f"ChEBI secondary ID file {secondary_ids_tsv} has header {header}, not "
                f"{CHEBI_SECONDARY_IDS_HEADER}. ChEBI has probably changed its layout; update "
                f"read_chebi_secondary_ids() to match."
            )
        for line_number, line in enumerate(inf, start=2):
            line = line.rstrip("\n")
            if not line:
                continue
            columns = line.split("\t")
            if len(columns) != 2 or not all(column.isdigit() for column in columns):
                raise ValueError(
                    f"ChEBI secondary ID file {secondary_ids_tsv} line {line_number} is {line!r}, not "
                    f"two tab-separated ChEBI numbers."
                )
            yield f"{CHEBI}:{columns[0]}", f"{CHEBI}:{columns[1]}"


def read_chebi_compound_names(compounds_tsv):
    """
    Return {CURIE: name} for every entry in ChEBI's compounds.tsv, which lists all the entries ChEBI publishes, with
    or without a structure, and no retired ones.

    The name is the ascii_name column, which is the text UberGraph has as the label (the same for all but 19 of the
    218,531 entries in both, December 2026 against UberGraph in November). The name column has HTML markup.

    :param compounds_tsv: The path to compounds.tsv, gzipped or not.
    :raise ValueError: If the file isn't in the layout this expects, or lists nothing. read_chebi_replacements()
        would otherwise take every replacement for unpublished.
    """
    with open_maybe_gzipped(compounds_tsv) as inf:
        # csv, not split("\t"): a quoted definition can hold a line break.
        reader = csv.reader(inf, delimiter="\t")
        header = next(reader, [])
        if header[:1] != ["id"] or "ascii_name" not in header:
            raise ValueError(
                f"ChEBI compounds file {compounds_tsv} has header {header}, which doesn't start with id or has no "
                f"ascii_name."
            )
        name_column = header.index("ascii_name")
        names = {}
        for row in reader:
            if not row:
                continue
            if not row[0].isdigit():
                raise ValueError(
                    f"ChEBI compounds file {compounds_tsv} line {reader.line_num} has ID {row[0]!r}, not a ChEBI number."
                )
            names[f"{CHEBI}:{row[0]}"] = row[name_column].strip()
    if not names:
        raise ValueError(f"ChEBI compounds file {compounds_tsv} lists no compounds.")
    return names


def read_missing_chebi_labels(labels, secondary_ids_tsv, compounds_tsv):
    """
    Return {CURIE: ChEBI's name} for each entry that replaced a retired ID but has no label in `labels`.

    ChEBI's labels come from UberGraph, whose copy of ChEBI can predate a merge into a new entry. The functions that
    use read_chebi_replacements() then write an entry with no label where a labelled one was, and if nothing else in
    its clique has a label, write_compendium() gives the clique no preferred name and no synonym record: it reads the
    retired ID's label only after choosing the name. Keeping the retired ID instead is not safe, since ChEBI's own
    concord may already name the replacement, and the retired ID would be in two cliques.

    :param labels: UberGraph's ChEBI labels (babel_downloads/CHEBI/labels).
    :param secondary_ids_tsv: ChEBI's secondary_ids.tsv (read_chebi_replacements()).
    :param compounds_tsv: ChEBI's compounds.tsv (likewise).
    """
    labelled = set()
    with open(labels) as inf:
        for line in inf:
            curie, _, label = line.rstrip("\n").partition("\t")
            if label.strip():
                labelled.add(curie)
    names = read_chebi_compound_names(compounds_tsv)
    replacements = set(read_chebi_replacements(secondary_ids_tsv, compounds_tsv).values())
    missing = {curie: names[curie] for curie in sorted(replacements - labelled) if names[curie]}
    logger.info("Took %d ChEBI label(s) missing from %s from %s: %s", len(missing), labels, compounds_tsv, missing)
    return missing


def read_chebi_replacements(secondary_ids_tsv, compounds_tsv):
    """
    Return {retired ChEBI CURIE: the CURIE of the entry ChEBI merged it into}, for entries ChEBI still publishes.

    write_compendium() adds each retired ID to its replacement's clique, after glom() and without checking whether
    the ID is already in another. So nothing that feeds glom() may name a retired ID, or it ends up in two cliques
    and NodeNorm returns whichever it loaded last (#1125). Each function that writes ChEBI CURIEs from a source
    that can lag behind ChEBI uses this to replace or drop them. The build check chebi_ids_in_one_clique
    (src/reports/duckdb_checks/) fails if one gets through.

    A retired ID whose replacement is not in compounds.tsv is left out, so callers keep it as it is. ChEBI has
    withdrawn both: 288 replacements in the 2026-12 release, such as the CHEBI:16203 that CHEBI:3324 was merged
    into. Nothing gives such a replacement a label (read_missing_chebi_labels() can name only a published one), and as
    the lower-sorting CURIE it could become the leader of a clique that has a published ChEBI ID. No source in
    2026jul22 names such a replacement, so keeping the retired ID doesn't put it in two cliques;
    chebi_ids_in_one_clique fails if one does.

    :param secondary_ids_tsv: The path to secondary_ids.tsv, gzipped or not.
    :param compounds_tsv: The path to compounds.tsv, gzipped or not, from the same ChEBI release.
    :raise ValueError: If a retired ID has two replacements, or its replacement is itself retired. Neither happens
        in the 2026-12 release, and either would leave a retired ID in two cliques.
    """
    replacements = {}
    for current, retired in read_chebi_secondary_ids(secondary_ids_tsv):
        if replacements.setdefault(retired, current) != current:
            raise ValueError(
                f"ChEBI secondary ID file {secondary_ids_tsv} gives {retired} two replacements: "
                f"{replacements[retired]} and {current}."
            )
    chained = sorted(retired for retired, current in replacements.items() if current in replacements)
    if chained:
        raise ValueError(
            f"ChEBI secondary ID file {secondary_ids_tsv} replaces these IDs with one that is itself retired: "
            f"{chained[:10]}."
        )
    published = read_chebi_compound_names(compounds_tsv)
    return {retired: current for retired, current in replacements.items() if current in published}


def redirect_retired_chebi_ids(pairs, replacements, *, bad_pairs):
    """
    Return the (subject, object) `pairs`, with each retired ChEBI ID in either column changed to its replacement.

    If any pair already names the replacement, the retired ID's pair is left out instead: the source's own row for
    the current entry is the better evidence, and a second one can do harm.

    - In a concord that maps to ChEBI, remove_overused_xrefs() drops every row for an object that appears more than
      once, so the redirected row would take the correct one with it. Wikidata gives MESH:C049058 both CHEBI:92913
      and the CHEBI:180480 that replaced it; the same would happen with two different subjects.
    - In UniChem's, the redirected row could give the replacement a structure ChEBI has since corrected.

    Two subjects whose different retired IDs have the same replacement both get it, and remove_overused_xrefs() then
    drops both, as it does for any two subjects that claim one ChEBI ID.

    A pair in `bad_pairs` doesn't count as naming the replacement: build_untyped_compendia() skips it before glom(), so
    leaving out the retired ID's row because of it would lose both. It is still returned, because that function has to
    see a bad pair to record it as matched. The concord pairs that function skips for naming an identifier another
    pipeline owns (umls.skip_pairs_owned_elsewhere()) do still count, as the writers don't know the owners.

    :param pairs: A list of (subject, object) CURIE pairs. Pairs without a retired ID are returned as they are.
    :param replacements: read_chebi_replacements()'s mapping.
    :param bad_pairs: The bad xref pairs that will be skipped when `pairs` is read back, as read_badxrefs() returns
        them. As in build_untyped_compendia(), they match in either direction, and one listed under a retired ID
        matches its replacement too. Required, because a caller that left it out would lose rows without a sign; pass
        () for a concord that no bad xrefs file applies to.
    """

    def current(pair):
        return tuple(replacements.get(curie, curie) for curie in pair)

    skipped_later = {frozenset(current(pair)) for pair in bad_pairs}
    named = {curie for pair in pairs if frozenset(current(pair)) not in skipped_later for curie in pair}
    seen = set(pairs)
    redirected = []
    moved, left_out = [], []
    for pair in pairs:
        retired = [curie for curie in pair if curie in replacements]
        if not retired:
            redirected.append(pair)
            continue
        new_pair = current(pair)
        if new_pair in seen or any(replacements[curie] in named for curie in retired):
            left_out.append(pair)
            continue
        seen.add(new_pair)
        redirected.append(new_pair)
        moved.append(pair)
    logger.info(
        "Retired ChEBI IDs: redirected %d row(s) %s; left out %d %s", len(moved), moved, len(left_out), left_out
    )
    return redirected


def redirect_retired_unichem_rows(pairs, replacements):
    """
    Return UniChem's (ChEBI CURIE, InChIKey) `pairs` with retired ChEBI IDs handled by redirect_retired_chebi_ids(),
    minus any redirected rows that would give one entry several InChIKeys.

    That happens when UniChem has rows for two IDs merged into one entry, but none for the entry itself. INCHIKEY is a
    unique prefix, so glom() would keep whichever row came first, and nothing here says which structure is current.
    Without them, the entry has no link to a structure until UniChem adds its own row.

    :param pairs: A list of (ChEBI CURIE, InChIKey) pairs.
    :param replacements: read_chebi_replacements()'s mapping.
    """
    # No bad pairs: combine_unichem() reads this concord, and applies no bad xrefs file.
    redirected = redirect_retired_chebi_ids(pairs, replacements, bad_pairs=())
    unmoved = {chebi_id for chebi_id, _ in pairs}
    inchikeys = defaultdict(set)
    for chebi_id, inchikey in redirected:
        if chebi_id not in unmoved:
            inchikeys[chebi_id].add(inchikey)
    ambiguous = {chebi_id: sorted(keys) for chebi_id, keys in inchikeys.items() if len(keys) > 1}
    logger.info(
        "ChEBI entries left without a UniChem structure, because the IDs they replaced have different ones: %d %s",
        len(ambiguous),
        ambiguous,
    )
    return [pair for pair in redirected if pair[0] not in ambiguous]


def find_unit_structure_chebis(chebi_sdf_dat):
    """Find the ChEBI polymers whose InChIKey and PubChem link belong to another substance: the unit they are drawn as.

    ChEBI draws a polymer as its repeat unit inside a polymer Sgroup (sdfreader.POLYMER_SGROUP_TYPES), which InChI
    ignores, so the record's InChIKey is the bare unit's. That is wrong only where the unit is a substance of its own,
    so this returns the polymers whose InChIKey a non-polymer ChEBI record has too, and those in
    CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE, but none in CHEBI_POLYMERS_KEEPING_A_SHARED_STRUCTURE.

    Keys are compared without their last letter, the protonation, as the ChemicalParent conflation groups cliques
    (chemicalparent.split_inchikey()). ChEBI often has a polymer as both acid and anion but its unit only as the acid:
    comparing whole keys left CHEBI:58422 "chondroitin 4'-sulfate anion" its structure, so ChemicalParent grouped it
    with the disaccharide CHEBI:145591 and not with its own acid. Stereochemistry is compared, because a polymer
    whose unit differs from a molecule in that is not drawn as that molecule.

    Not every record with such an Sgroup, because for most of them the structure leads to the right records. ChEBI
    also brackets a drug's counter-ions when their number isn't specified: CHEBI:7935 "paromomycin sulfate" is
    (H2O4S)n.C23H45N5O14, and its InChIKey is what joins it to UNII, ChEMBL and PubChem's paromomycin sulfate.
    CHEBI:82570 "Styrene-butadiene copolymer" reaches MeSH's record through PubChem's CID for the copolymer. Whether a
    bond crosses the bracket (an "M  SBL" line) doesn't tell the two kinds apart: it is missing from CHEBI:3814
    "colestipol" and CHEBI:17976 "ubiquinol" as well as from the salts.

    :param chebi_sdf_dat: the SDF as read_sdf() returns it, read with CHEBI_SDF_KEYS and POLYMER_SGROUP_KEY.
    :return: a set of ChEBI CURIEs.
    """

    def parent_keys(props):
        """A record's InChIKeys without their protonation block. A key not from InChI v1 has none, and is kept whole."""
        inchikeys = props.get(CHEBI_SDF_KEY_INCHIKEY, [])
        return {(split_inchikey(f"{INCHIKEY}:{key}") or (key,))[0] for key in inchikeys}

    polymers = {cid for cid, props in chebi_sdf_dat.items() if POLYMER_SGROUP_KEY in props}
    non_polymer_parent_keys = {
        key for cid, props in chebi_sdf_dat.items() if cid not in polymers for key in parent_keys(props)
    }
    return {
        cid
        for cid in polymers - CHEBI_POLYMERS_KEEPING_A_SHARED_STRUCTURE
        if cid in CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE
        or not non_polymer_parent_keys.isdisjoint(parent_keys(chebi_sdf_dat[cid]))
    }


def make_chebi_relations(
    sdf,
    dbx,
    dbx_source,
    dbx_status,
    secondary_ids,
    outfile,
    propfile_gz,
    metadata_yaml,
    *,
    unit_structures_outfile,
):
    """CHEBI contains relations both about chemicals with and without inchikeys.  You might think that because
    everything is based on unichem, we could avoid the with structures part, but history has shown that we lose
    links in that case, so we will use both the structured and unstructured chemical entries.

    Secondary IDs come from `secondary_ids` (ChEBI's secondary_ids.tsv), not from the SDF, which lists only
    entries with a structure; see CHEBI_SECONDARY_IDS_HEADER.

    A polymer whose structure is another substance's (find_unit_structure_chebis()) gets no PubChem Compound xref:
    ChEBI's link for it is computed from the bracketed repeat unit, so CHEBI:16838 "polyphosphate" links to
    hydrogenphosphate's CID (issue #1394). Its KEGG COMPOUND links are curated and kept (C00404 is "Polyphosphate").
    The IDs of these polymers are written to ``unit_structures_outfile`` so that write_unichem_concords() can leave out
    UniChem's InChIKey for them, which has the same problem."""
    # THE SDF and XREF stuff are handled in the same function because knowing what we found in the SDF impacts
    # what we want to get out of the xrefs. But the function is quite unwieldy
    # READ SDF
    chebi_sdf_dat = read_sdf(sdf, CHEBI_SDF_KEYS | {POLYMER_SGROUP_KEY})
    check_chebi_sdf_keys(chebi_sdf_dat, sdf)
    polymer_count = sum(POLYMER_SGROUP_KEY in props for props in chebi_sdf_dat.values())
    unit_structure_chebis = find_unit_structure_chebis(chebi_sdf_dat)
    # CHEBIs in the sdf by definition have structure (the sdf is a structure file)
    structured_chebi = set(chebi_sdf_dat.keys())
    # READ xrefs
    dbx_prefixes_by_source_id = {
        source_id: CHEBI_DBX_SOURCE_NAMES[name]
        for source_id, name in read_chebi_lookup_ids(dbx_source, set(CHEBI_DBX_SOURCE_NAMES)).items()
    }
    dbx_accepted_status_ids = set(read_chebi_lookup_ids(dbx_status, CHEBI_DBX_ACCEPTED_STATUSES))
    with open(dbx) as inf:
        dbxdata = inf.read()
    kk = CHEBI_SDF_KEY_KEGG
    pk = CHEBI_SDF_KEY_PUBCHEM
    secondary_ids_key = "secondary_ids.tsv"

    # What if we don't have a propfile directory?
    ensure_parent_dir(propfile_gz)

    # Output rows counted per source key rather than in aggregate. A total-count check does not
    # protect an individual input: the SDF's ~181,000 PubChem xrefs could vanish entirely and KEGG's
    # ~16,000 would keep it quiet -- which is exactly the shape of the bug this function is being
    # fixed for. Each key is therefore checked on its own below.
    counts = Counter()
    # database_accession.tsv is checked alongside the SDF's tags. It is the input that spent a
    # release contributing nothing (issue #954) precisely because no check covered it on its own --
    # the SDF's ~197,000 xrefs kept any whole-output guard quiet.
    dbx_key = "database_accession.tsv"

    with open(outfile, "w") as outf, gzip.open(propfile_gz, "wt") as propf:
        # Secondary IDs, for every ChEBI entry with or without a structure.
        for cid, secondary_id in read_chebi_secondary_ids(secondary_ids):
            propf.write(
                Property(
                    curie=cid,
                    predicate=HAS_ALTERNATIVE_ID,
                    value=secondary_id,
                    source=f"Listed as a CHEBI secondary ID in ChEBI's secondary ID file ({secondary_ids})",
                ).to_json_line()
            )
            counts[secondary_ids_key] += 1
        # Write SDF structured things
        for cid, props in chebi_sdf_dat.items():
            if kk in props:
                for kegg_id in split_chebi_sdf_values(props[kk]):
                    outf.write(f"{cid}\txref\t{KEGGCOMPOUND}:{kegg_id}\n")
                    counts[kk] += 1
            if cid in unit_structure_chebis:
                if pk in props:
                    counts["unit_structure_pubchem_links_skipped"] += len(split_chebi_sdf_values(props[pk]))
            elif pk in props:
                # Bare compound IDs, semicolon-delimited. This used to be a single "PubChem Database
                # Links" tag holding "SID: nnn CID: nnn" pairs, which is why older code here parsed
                # on those labels; ChEBI now splits substances and compounds into separate tags.
                # The SDF's ~191,000 PubChem *substance* xrefs are deliberately left alone -- they
                # are submitter-deposited records and so a much weaker equivalence assertion than a
                # compound. See docs/sources/CHEBI/README.md if we ever want them.
                for pubchem_id in split_chebi_sdf_values(props[pk]):
                    outf.write(f"{cid}\txref\t{PUBCHEMCOMPOUND}:{pubchem_id}\n")
                    counts[pk] += 1
        # DO THE xref stuff
        # database_accession.tsv columns: id, compound_id, accession_number, type, status_id,
        # source_id. Type, source and status must all match: on a CAS row the accession belongs to
        # CAS rather than to the source that supplied it, and SUBMITTED rows are unreviewed depositor
        # claims. See CHEBI_DBX_SOURCE_NAMES above.
        lines = dbxdata.split("\n")
        for line in lines[1:]:
            x = line.strip().split("\t")
            if len(x) < 6:
                continue
            if x[3] != CHEBI_DBX_ACCESSION_TYPE:
                continue
            if x[4] not in dbx_accepted_status_ids:
                continue
            prefix = dbx_prefixes_by_source_id.get(x[5])
            if prefix is None:
                continue
            cid = f"{CHEBI}:{x[1]}"
            if cid in structured_chebi:
                continue
            outf.write(f"{cid}\txref\t{prefix}:{x[2]}\n")
            counts[dbx_key] += 1

    # Backstop to check_chebi_sdf_keys(): that catches a renamed SDF tag, this catches the failures
    # a tag name cannot show -- a changed value format, a truncated download, a parse bug. ChEBI
    # publishes all four of these in every release, so any one coming out empty means a silently
    # broken build. Counted per input rather than in aggregate: both bugs this function has shipped
    # were one input going quiet while the others kept a whole-output guard satisfied.
    #
    # The dbx count is of rows actually *written*, so it is zero either when that file is broken or,
    # in principle, when every one of its rows was skipped as already-structured. The second case is
    # not distinguished, deliberately: it needs all ~18,000 of its accessions to be for SDF entries,
    # which has never been close to true, and a build where it became true is one worth stopping for.
    #
    # Both files have already been written and closed by this point, so the empty file exists on
    # disk when we raise; Snakemake deletes a failed job's outputs, but a direct call leaves it
    # behind. Hence "wrote an empty ..." rather than "refusing to write".
    empty_keys = sorted(key for key in (secondary_ids_key, kk, pk, dbx_key) if counts[key] == 0)
    if empty_keys:
        raise ValueError(
            f"ChEBI ingest from {sdf}, {dbx} and {secondary_ids} produced no rows at all for: {empty_keys}. "
            f"The SDF tags and flat-file headers are present, so this is not a rename -- look for a "
            f"changed value format, a changed column layout, or a truncated download. Wrote empty output to "
            f"{outfile} and {propfile_gz}; delete both and re-run once the cause is fixed."
        )
    # The SDF has about a thousand polymer records in every release; none means the molfile parse has stopped finding
    # them (a V3000 molfile, say), which would silently bring back the merges issue #1394 removed. So would finding
    # none with a non-polymer's InChIKey, which over a hundred have.
    if polymer_count == 0:
        raise ValueError(
            f"Found no polymer records (molfile Sgroups of type {sorted(POLYMER_SGROUP_TYPES)}) in {sdf}. ChEBI has "
            f"about a thousand; check whether its molfiles have changed format (see src/sdfreader.py)."
        )
    if not unit_structure_chebis - CHEBI_POLYMERS_WITH_ANOTHER_SOURCES_STRUCTURE:
        raise ValueError(
            f"Found {polymer_count:,} polymer records in {sdf}, but none of them shares its InChIKey with a "
            f"non-polymer record. Over a hundred do in ChEBI; check whether its InChIKeys are still being read."
        )
    counts["polymers"] = polymer_count
    counts["unit_structure_polymers"] = len(unit_structure_chebis)
    ensure_parent_dir(unit_structures_outfile)
    with open(unit_structures_outfile, "w") as outf:
        outf.write(UNIT_STRUCTURE_CHEBIS_TSV_HEADER + "\n")
        outf.writelines(f"{cid}\n" for cid in sorted(unit_structure_chebis))
    logger.info(f"make_chebi_relations() wrote {dict(counts)}.")

    write_concord_metadata(
        metadata_yaml,
        name="make_chebi_relations()",
        description=f"make_chebi_relations() creates xrefs from the ChEBI database ({sdf}) to {PUBCHEMCOMPOUND} and {KEGGCOMPOUND}.",
        concord_filename=outfile,
    )


def get_mesh_relationships(
    mesh_id_file,
    cas_out,
    unii_out,
    cas_metadata,
    unii_metadata,
    *,
    mesh_registry,
    mesh_rdf_source,
    mesh_xml_sources,
):
    """Write MeSH-CAS and MeSH-UNII xrefs from the registry numbers of the chemical MeSH IDs in mesh_id_file.

    mesh_registry is rule get_mesh_registry's TSV; the other mesh_* arguments are the download records that
    mesh_registry_sources() reads for the metadata.
    """
    meshes = set()
    with open(mesh_id_file) as inf:
        for line in inf:
            x = line.split("\t")
            meshes.add(x[0])
    regis = mesh.read_mesh_registry(mesh_registry)
    with open(cas_out, "w") as casout, open(unii_out, "w") as uniiout:
        for meshid, reg in regis:
            if meshid not in meshes:
                continue
            if reg.startswith("EC"):
                continue
            if reg.startswith("txid"):
                # is a taxon
                continue
            if is_cas(reg):
                casout.write(f"{meshid}\txref\tCAS:{reg}\n")
            else:
                # is a unii?
                uniiout.write(f"{meshid}\txref\tUNII:{reg}\n")

    sources = mesh.mesh_registry_sources(mesh_rdf_source, mesh_xml_sources)
    write_concord_metadata(
        cas_metadata,
        name="get_mesh_relationships()",
        sources=sources,
        description=f"get_mesh_relationships() iterates through the MeSH registry, filters it to the MeSH IDs "
        f"in {mesh_id_file}, then writes out CAS mappings to {cas_out}",
        concord_filename=cas_out,
    )

    write_concord_metadata(
        unii_metadata,
        name="get_mesh_relationships()",
        sources=sources,
        description=f"get_mesh_relationships() iterates through the MeSH registry, filters it to the MeSH IDs "
        f"in {mesh_id_file}, then writes out non-CAS mappings (i.e. UNII mappings) to {unii_out}",
        concord_filename=unii_out,
    )


def get_wikipedia_relationships(outfile, config, metadata_yaml, chebi_secondary_ids, chebi_compounds, *, badxrefs):
    """Write Wikidata's MeSH-ChEBI pairs as a concord, naming the current ChEBI entry where Wikidata names one
    that ChEBI has retired (redirect_retired_chebi_ids(); `chebi_secondary_ids` and `chebi_compounds` are ChEBI's
    secondary_ids.tsv and compounds.tsv, and `badxrefs` is the file build_untyped_compendia() will be given)."""
    url = "https://query.wikidata.org/sparql?format=json&query=SELECT ?chebi ?mesh WHERE { ?compound wdt:P683 ?chebi . ?compound wdt:P486 ?mesh. }"
    results = requests.get(url, headers={"User-Agent": get_user_agent()}, timeout=HTTP_TIMEOUT_SECS).json()
    pairs = [
        (f"{MESH}:{r['mesh']['value']}", f"{CHEBI}:{r['chebi']['value']}")
        for r in results["results"]["bindings"]
        if not r["mesh"]["value"].startswith("M")
    ]
    # Wikidata is great, except when it sucks.   One thing it likes to do is to
    # have multiple CHEBIs for a concept, say ignoring stereochemistry or
    # the like.  No good.   It's easy enough to filter these out, but then
    # we wouldn't have the mesh associated with anything. A spot check makes it seem like
    # cases of this type usually also have a UNII.  So we can perhaps remove ugly pairs without
    # a problem. We leave them in at this point, and they will get filtered out on reading
    replacements = read_chebi_replacements(chebi_secondary_ids, chebi_compounds)
    with open(outfile, "w") as outf:
        # m2c = defaultdict(list)
        for m, c in redirect_retired_chebi_ids(pairs, replacements, bad_pairs=read_badxrefs(badxrefs)):
            outf.write(f"{m}\txref\t{c}\n")

    write_concord_metadata(
        metadata_yaml,
        name="get_wikipedia_relationships()",
        sources=[
            {
                "type": "Wikidata",
                "name": "Wikidata SPARQL query",
            }
        ],
        description="Wikidata SPARQL query to find Wikidata entities with both CHEBI and MESH IDs, and build a concordance between them.",
        concord_filename=outfile,
    )


def build_untyped_compendia(
    concordances,
    identifiers,
    unichem_partial,
    untyped_concord,
    type_file,
    metadata_yaml,
    input_metadata_yamls,
    mesh_ownership=None,
    badxrefs=None,
    applied_badxrefs=None,
    *,
    chebi_replacements,
):
    """:concordances: a list of files from which to read relationships
    :identifiers: a list of files from which to read identifiers and optional categories
    :mesh_ownership: the umls_mesh_ownership rule's file; concord pairs naming a CUI another pipeline owns are
        skipped (umls.read_cuis_owned_elsewhere). None skips nothing.
        The UniChem partial carries no UMLS CUIs, so it needs no such filter.
    :badxrefs: a read_badxrefs() file of concord pairs to skip, matched in either direction; defaults to
        ``CHEMICAL_BAD_XREFS``. Like owned-elsewhere pairs, they are skipped before remove_overused_xrefs() counts
        overuse, so src/model/glom_edges.py models them the same way.
    :applied_badxrefs: where to write the pairs that were skipped (:func:`write_applied_badxrefs`), so that
        babel-inchikey-audit can model this build with the pairs it applied rather than the repo's current file.
        None writes nothing.
    :chebi_replacements: read_chebi_replacements()'s mapping. The concords name the entry that replaced a retired
        ChEBI ID, so a bad xref pair listed under the retired ID is skipped under its replacement too: the record is
        no more that substance after the merge than before it. Required, because a caller that left it out would let
        those bad xrefs back in without a sign; pass {} for concords whose retired IDs have not been replaced.

    The metadata YAML counts the bad xref pairs loaded and lists those that matched no concord row. Such a pair is
    usually harmless -- the source dropped the bad xref -- but if a source renamed an identifier, the xref is back
    under the new one; the next babel-inchikey-audit run shows it as a component again. It also lists the pairs that
    name a ChEBI ID since retired, with what each became. Those still work, so nothing needs doing, but the comment
    beside such a pair describes an entry ChEBI no longer has."""
    owned_elsewhere = umls.read_cuis_owned_elsewhere(mesh_ownership, "chemicals")
    unique_prefixes = unique_prefixes_from_config("chemical_unique_prefixes")
    if badxrefs is None:
        badxrefs = CHEMICAL_BAD_XREFS
    listed_pairs = read_badxrefs(badxrefs)
    bad_pairs = {frozenset(pair) for pair in listed_pairs}
    # {a pair to skip: the listed pairs it stands for}, so that a pair seen only under its replacement ID still counts
    # as matched.
    listed_as = {pair: {pair} for pair in bad_pairs}
    redirected_pairs = {}
    for pair in listed_pairs:
        current = tuple(chebi_replacements.get(curie, curie) for curie in pair)
        if current != pair:
            redirected_pairs[pair] = current
            listed_as.setdefault(frozenset(current), set()).add(frozenset(pair))
    redirections = sorted(f"{' '.join(pair)} -> {' '.join(current)}" for pair, current in redirected_pairs.items())
    logger.info(
        "Loaded %d bad xref pair(s) from %s; also skipping, for retired ChEBI IDs: %s",
        len(bad_pairs),
        badxrefs,
        redirections,
    )
    if applied_badxrefs is not None:
        write_applied_badxrefs(applied_badxrefs, listed_pairs | set(redirected_pairs.values()), badxrefs)
    bad_pairs_seen = set()

    def skip_bad_pairs(pairs):
        """Yield the pairs not in ``listed_as`` (either direction), recording each listed pair that is seen."""
        for pair in pairs:
            unordered = frozenset(pair)
            if unordered in listed_as:
                bad_pairs_seen.update(listed_as[unordered])
            else:
                yield pair

    dicts = read_partial_unichem(unichem_partial)
    types = {}
    for ifile in identifiers:
        print(ifile)
        new_identifiers, new_types = read_identifier_file(ifile)
        glom(dicts, new_identifiers, unique_prefixes=unique_prefixes)
        types.update(new_types)
    for infile in concordances:
        print(infile)
        print("loading", infile)
        # 2-tuples, handed to glom() as they are: see read_concord_pairs() for why not sets or lists. Bad pairs are
        # matched before the owned-elsewhere skip, so a listed pair is recorded as seen even when it also names a
        # CUI another pipeline owns; otherwise it would be reported as matching no concord row while it still does.
        pairs = list(umls.skip_pairs_owned_elsewhere(skip_bad_pairs(read_concord_pairs(infile)), owned_elsewhere))
        newpairs = remove_overused_xrefs(pairs)
        del pairs  # Free the unfiltered list before glom() runs.
        one_per_clique = CONCORDS_JOINING_ONE_PER_CLIQUE.get(os.path.basename(infile))
        if one_per_clique is None:
            glom(dicts, newpairs, unique_prefixes=unique_prefixes)
        else:
            refused = glom_without_joining_two(dicts, newpairs, one_per_clique, unique_prefixes=unique_prefixes)
            logger.info(
                f"{infile}: refused {len(refused)} of {len(newpairs)} pairs joining two cliques that each hold a "
                f"{one_per_clique} CURIE"
            )
    # Not raised: a pair goes unmatched every time a source fixes the error upstream, and failing the build for that
    # would make every upstream fix a build break. It is recorded in the metadata YAML (below), which is nested in
    # every chemical compendium's metadata and so reaches the release's metadata/ for review.
    unseen = sorted(map(sorted, bad_pairs - bad_pairs_seen))
    if unseen:
        logger.warning("%d bad xref pair(s) in %s matched no concord row: %s", len(unseen), badxrefs, unseen)
    with open(type_file, "w") as outf:
        for x, y in types.items():
            outf.write(f"{x}\t{y}\n")
    untyped_sets = set([frozenset(x) for x in dicts.values()])
    write_untyped_compendium(untyped_concord, untyped_sets)

    # Build the metadata file by combining the input metadata_yamls.
    write_combined_metadata(
        filename=metadata_yaml,
        typ="untyped_compendium",
        name="chemicals.build_untyped_compendia()",
        description=f'Generate an untyped compendium from concordances {concordances}, identifiers {identifiers}, " +'
        f"unichem_partial {unichem_partial}, untyped_concord {untyped_concord}, and type file {type_file}.",
        counts={
            "bad_xref_pairs": len(bad_pairs),
            "bad_xref_pairs_unmatched": [" ".join(pair) for pair in unseen],
            "bad_xref_pairs_redirected": redirections,
        },
        combined_from_filenames=input_metadata_yamls,
    )


def build_compendia(
    type_file,
    untyped_compendia_file,
    properties_jsonl_gz_files,
    metadata_yamls,
    icrdf_filename,
    food_type_files,
    labels=None,
):
    """Type the untyped chemical cliques and write one compendium per Biolink type.

    :param labels: {CURIE: label} for identifiers whose labels file has none (read_missing_chebi_labels()). It
        overrides the labels files, so it must hold nothing else.
    """
    types = {}
    with open(type_file) as inf:
        for line in inf:
            x = line.strip().split("\t")
            types[x[0]] = x[1]
    logger.info(f"Loaded {len(types)} types from {type_file}: {get_memory_usage_summary()}")

    # Food/extract evidence (issues #828, #935): each file in food_type_files is CURIE\tbiolink:Type.
    # Today the only producer is the DRUGBANK food-and-extract retype — foods to biolink:Food, extracts
    # (pollens/danders/...) to biolink:ComplexMolecularMixture. These CURIEs enter chemical cliques via
    # the UMLS/RXNORM concords carrying no Babel type of their own, so the per-identifier vote alone
    # would leave them as ChemicalEntity; create_typed_sets adds this evidence to the vote as an extra
    # candidate.
    food_types = {}
    for food_type_file in food_type_files:
        _, file_types = read_identifier_file(food_type_file)
        food_types.update(file_types)
    logger.info(f"Loaded {len(food_types)} food/extract types from {food_type_files}: {get_memory_usage_summary()}")

    # create_typed_sets() ranks this evidence with order.index(), so a type missing from
    # chemical_type_order is a ValueError tens of millions of cliques into the build. Check it here,
    # where it costs one pass over a few hundred CURIEs and fails in the first second instead.
    unrankable = set(food_types.values()) - set(get_config()["chemical_type_order"])
    if unrankable:
        raise ValueError(
            f"Food/extract evidence in {food_type_files} uses types absent from config.yaml's "
            f"chemical_type_order, so they cannot be ranked against a clique's voted type: {sorted(unrankable)}"
        )

    untyped_sets = read_untyped_compendium(untyped_compendia_file)
    logger.info(f"Loaded {len(untyped_sets)} untyped sets from {untyped_compendia_file}: {get_memory_usage_summary()}")

    typed_sets = create_typed_sets(untyped_sets, types, food_types)
    logger.info(
        f"Created {len(typed_sets)} typed sets from {len(untyped_sets)} untyped sets: {get_memory_usage_summary()}"
    )

    # One compendium per config.yaml: chemical_outputs entry, all sharing one icRDF.tsv load. RXCUI is kept for every
    # class but Drug (the only one Biolink registers it for); see config.yaml: chemical_extra_prefixes_by_biolink_class.
    write_typed_compendia(
        metadata_yamls,
        typed_sets,
        icrdf_filename,
        extra_prefixes_for=extra_prefixes_from_config("chemical_extra_prefixes_by_biolink_class"),
        properties_jsonl_gz_files=properties_jsonl_gz_files,
        labels=labels,
    )


def create_typed_sets(eqsets, types, food_types):
    """
    Given a set of sets of equivalent identifiers, we want to type each one into
    being a subclass of ChemicalEntity.

    :param eqsets: A list of lists of identifiers (should NOT be a list of LabeledIDs, but a list of strings).
    :param types: A dictionary of known types for each identifier. (Some identifiers don't have known types.)
    :param food_types: {CURIE -> biolink_type} of food/extract evidence (issues #828, #935): a DrugBank
        material whose UNII's NCIt class says "food", or whose name says "extract". These CURIEs carry no
        Babel type of their own, so the evidence is added to the clique's type vote as an extra
        candidate -- *not* as an override. The most preferred of the voted and the food/extract types
        wins, per ``order``, which is what keeps glucose a SmallMolecule: DrugBank's structureless
        "Dextrose, unspecified form" is a food, but the clique it gloms into votes SmallMolecule, and
        SmallMolecule is preferred.
    """
    # Most preferred first; see config.yaml: chemical_type_order for the ranking's rationale. Read once
    # here rather than per clique -- this function iterates tens of millions of them.
    order = get_config()["chemical_type_order"]
    # This loop runs once per chemical clique (tens of millions), and food_types holds a few hundred
    # CURIEs, so test membership with a set intersection rather than a per-member dict lookup.
    food_curies = frozenset(food_types)
    typed_sets = defaultdict(set)

    def evidence_for(ids):
        """The food/extract evidence carried by ``ids``, if any (issues #828, #935)."""
        if food_curies.isdisjoint(ids):
            return frozenset()
        return frozenset(food_types[c] for c in ids if c in food_types)

    def assign(biolink_type, ids, food_evidence):
        """Type a clique as the most preferred of its voted type and any food/extract evidence on it."""
        typed_sets[min({biolink_type} | food_evidence, key=order.index) if food_evidence else biolink_type].add(ids)

    # logger.warning(f"create_typed_sets: eqsets={eqsets}, types=...")
    for equivalent_ids in eqsets:
        # The evidence joins the vote below rather than overriding it. Recomputed per output clique in
        # the split branch, since a split sends the evidence CURIE to only one of the two halves.
        food_evidence = evidence_for(equivalent_ids)
        # logger.warning(f"Processing equivalent_ids={equivalent_ids}.")
        # prefixes = set([ Text.get_curie(x) for x in equivalent_ids])
        prefixes = get_prefixes(equivalent_ids)
        found = False
        for prefix in [PUBCHEMCOMPOUND]:
            if prefix in prefixes and not found:
                # I only want to accept the type if all pubchems agree on it.
                pctypes = set()
                for x in prefixes[prefix]:
                    if x in types:
                        pctypes.add(types[x])
                    else:
                        # logger.warning(f"No type found for {x}, skipping.")
                        pass

                if len(pctypes) == 1:
                    assign(list(pctypes)[0], equivalent_ids, food_evidence)
                    found = True
                elif pctypes == {SMALL_MOLECULE, MOLECULAR_MIXTURE}:
                    # This is a common case (8,178 cases in 2022oct13) which occurs in cases where the InChI for
                    # e.g. water (SMILES: O) and hydron;hydroxide ([H+].[OH-]) are identical, causing them to be
                    # merged. (They may also be merged if we combine two identifiers into a single clique that is
                    # linked to two PubChem entries.)
                    #
                    # The comprehensive solution would be to use SMILES or molecular formula or per-database
                    # type information to split these cliques. Instead, as a temporary solution, we will split
                    # everything we're _sure_ is a biolink:MolecularMixture into a separate clique, and leave all
                    # the other identifiers as a biolink:SmallMolecule.
                    #
                    # First reported in https://github.com/NCATSTranslator/Babel/issues/83
                    molecular_mixture_ids = set()
                    all_other_ids = set()
                    for eq_id in equivalent_ids:
                        if eq_id in types and types[eq_id] == MOLECULAR_MIXTURE:
                            molecular_mixture_ids.add(eq_id)
                        else:
                            all_other_ids.add(eq_id)

                    # Debug, not info: this fires thousands of times per build (see the count above).
                    logger.debug(
                        "Found a clique that contains PUBCHEM types %s and %s. This clique will be split into a "
                        "%s (%s) and a %s (%s)",
                        SMALL_MOLECULE,
                        MOLECULAR_MIXTURE,
                        MOLECULAR_MIXTURE,
                        molecular_mixture_ids,
                        SMALL_MOLECULE,
                        all_other_ids,
                    )
                    # Each half votes on its own evidence: an extract CURIE that lands in the small
                    # molecule half must not retype the mixture half to ComplexMolecularMixture.
                    assign(MOLECULAR_MIXTURE, frozenset(molecular_mixture_ids), evidence_for(molecular_mixture_ids))
                    assign(SMALL_MOLECULE, frozenset(all_other_ids), evidence_for(all_other_ids))
                    found = True
                else:
                    logger.warning(
                        f"An unexpected number of PUBCHEM types found for {equivalent_ids} ({len(pctypes)}): {pctypes}"
                    )
        if not found:
            typecounts = defaultdict(int)
            for eid in equivalent_ids:
                if eid in types:
                    typecounts[types[eid]] += 1
            if len(typecounts) == 0:
                # print('how did we not get any types?')
                # print(equivalent_ids)
                # One thing that happens is that we can have PUBCHEMs that have been deleted, but are still in UNICHEM
                # then the pubchem doesn't get assigned a type, but still ends up in the compendium
                assign(CHEMICAL_ENTITY, equivalent_ids, food_evidence)
            elif len(typecounts) == 1:
                t = list(typecounts.keys())[0]
                assign(t, equivalent_ids, food_evidence)
            else:
                # First attempt is majority vote, and after that by most specific
                otypes = [(-c, order.index(t), t) for t, c in typecounts.items()]
                otypes.sort()
                t = otypes[0][2]
                assign(t, equivalent_ids, food_evidence)
    return typed_sets
