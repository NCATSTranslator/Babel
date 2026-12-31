import csv
import gzip
import json
import logging
import sys
import time
from collections import defaultdict

import jsonlines
from humanfriendly import format_timespan

from src.babel_utils import get_numerical_curie_suffix, glom, unique_prefixes_from_config
from src.categories import CHEMICAL_ENTITY
from src.metadata.provenance import write_combined_metadata, write_concord_metadata
from src.model.intermediates import read_concords
from src.node import InformationContentFactory
from src.prefixes import PUBCHEMCOMPOUND, RXCUI, UMLS
from src.util import LoggingUtil, Text, get_biolink_model_toolkit, get_config, get_memory_usage_summary

logger = LoggingUtil.init_logging(__name__, level=logging.INFO)

# This module used to carry a commented-out PREFERRED_CONFLATION_TYPE_ORDER for ordering cliques
# within a conflation. That ranking now lives -- and is used -- as config.yaml: chemical_type_order,
# where create_typed_sets() reads it to break ties in the chemical clique type vote (issue #935).

# RXNORM has lots of relationships.
# RXNREL contains both directions of each relationship, just to make the file bigger
# Here's the list:
#   54 reformulated_to
#   54 reformulation_of
#  132 entry_version_of
#  132 has_entry_version
#  255 has_sort_version
#  255 sort_version_of
# 1551 has_product_monograph_title
# 1551 product_monograph_title_of
# 1667 mapped_to
# 1668 mapped_from
# 1932 has_modification
# 1932 is_modification_of
# 2886 has_permuted_term
# 2886 permuted_term_of
# 3367 form_of
# 3367 has_form
# 5372 has_member
# 5372 member_of
# 5894 contained_in
# 5894 contains
# 5937 has_quantified_form
# 5937 quantified_form_of
# 6215 included_in
# 6215 includes
# 9112 basis_of_strength_substance_of
# 9112 has_basis_of_strength_substance
# 9112 has_precise_active_ingredient
# 9112 precise_active_ingredient_of
# 10389 has_part
# 10389 part_of
# 11323 has_precise_ingredient
# 11323 precise_ingredient_of
# 11562 has_ingredients
# 11562 ingredients_of
# 29427 has_print_name
# 29427 print_name_of
# 35466 doseformgroup_of
# 35466 has_doseformgroup
# 101449 has_tradename
# 101449 tradename_of
# 111137 consists_of
# 111137 constitutes
# 128330 dose_form_of
# 128330 has_dose_form
# 251454 inverse_isa
# 251454 isa
# 335789 has_ingredient
# 335789 ingredient_of
# 352829 active_moiety_of
# 352829 has_active_moiety
# 374599 active_ingredient_of
# 374599 has_active_ingredient
# 561937
# 1640618 has_inactive_ingredient
# 1640618 inactive_ingredient_of

# Note that there are a bunch that are blank
# There's a reasonable picture explaining a lot of these here:
# https://www.nlm.nih.gov/research/umls/rxnorm/RxNorm_Drug_Relationships.png

# We're going to choose one of the two directions for each relationship from that picture.
# We're going to ignore the others because they seem freaky - for instance reformulation seems to have
# a bunch (all?) where the subject is not in RXNCONSO anywhere...

useful_relationships = [
    "has_form",
    "has_precise_active_ingredient",
    "has_precise_ingredient",
    "tradename_of",
    "consists_of",
    "has_ingredient",
    "has_active_ingredient",
]


def get_aui_to_cui(consofile):
    """Get a mapping from AUI to CUI"""
    aui_to_cui = {}
    sdui_to_cui = defaultdict(set)
    # consofile = os.path.join('input_data', 'private', "RXNCONSO.RRF")
    with open(consofile) as inf:
        for line in inf:
            x = line.strip().split("|")
            aui = x[7]
            cui = x[0]
            sdui = (x[11], x[7])
            if aui in aui_to_cui:
                print("What the all time fuck?")
                print(aui, cui)
                print(aui_to_cui[aui])
                raise RuntimeError("Something has gone very wrong")
            aui_to_cui[aui] = cui
            if sdui[1] == "":
                continue
            sdui_to_cui[sdui].add(cui)
    return aui_to_cui, sdui_to_cui


def get_cui(x, indicator_column, cui_column, aui_column, aui_to_cui, sdui_to_cui):
    relation_column = 7
    source_column = 10
    if x[relation_column] in useful_relationships:
        if x[indicator_column] == "CUI":
            return x[cui_column]
        elif x[indicator_column] == "AUI":
            try:
                return aui_to_cui[x[aui_column]]
            except Exception:
                # this really shouldn't happen.  But it seems to occur for the UMLS files?
                return None
        elif x[indicator_column] == "SDUI":
            cuis = sdui_to_cui[(x[source_column], x[aui_column])]
            if len(cuis) == 1:
                return list(cuis)[0]
            print("sdui garbage hell")
            print(x)
            print(cuis)
            raise RuntimeError("Something has gone very wrong with SDUI")
        elif x[indicator_column] == "SCUI":
            # SCUI is source cui, i.e. what the source calls it.  We might be able to pull this out of CONSO if we have to.
            return None
        print("cmon man")
        print(x)
        raise RuntimeError("Something has gone very wrong with CUI")


def build_rxnorm_relationships(conso, relfile, outfile, metadata_yaml):
    """RXNREL is a lousy file.
    The subject and object can sometimes be a CUI and sometimes an AUI and you have to use
    CONSO to figure out how to go back and forth.
    Some of them are using SDUIs are you joking?

    Another issue: there are things like this:
    RXCUI:214199	has_active_ingredient	RXCUI:435
    RXCUI:214199	has_active_ingredient	RXCUI:7213
    In this case, what we have is a single drug that has two active ingredients.
    We don't want to glom in this case, because it unifies the two ingredients at the conflation level,
    which leads to everything is everything.
    So we're going to need to collect has_active_ingredients as we go and only export ones that are singular

    What's more, the same thing happens with has_precise_active_ingredient, and maybe has_ingredient.
    Also, the same subject and object will have the more general term as well.  so both a has_precise_active_ingredient
    and a has_ingredient will be between the same set of subject and object.  Also there's consists of, which will hav
    similar issues. So, we're going to do a lot of catching here

    has_tradename is even worse - it needs to be 1:1 to be useable

    Also, the same (cui) subject/object/predicate triple can be on multiple lines, obscured
    by the fact that auis and sduis are used in the file.  This happens when the effective triple comes from multiple
    sources. That's why the collections below need to be sets rather than lists
    """
    # This is maybe relying on convention a bit too much.
    if outfile == "UMLS":
        prefix = UMLS
        sources = [
            {"type": "UMLS", "name": "MRCONSO", "filename": conso},
            {"type": "UMLS", "name": "MRREL", "filename": relfile},
        ]
    else:
        prefix = RXCUI
        sources = [
            {"type": "RXNORM", "name": "RXNCONSO", "filename": conso},
            {"type": "RXNOM", "name": "RXNREL", "filename": relfile},
        ]
    aui_to_cui, sdui_to_cui = get_aui_to_cui(conso)
    # relfile = os.path.join('input_data', 'private', "RXNREL.RRF")
    single_use_relations = {
        "has_active_ingredient": defaultdict(set),
        "has_precise_active_ingredient": defaultdict(set),
        "has_precise_ingredient": defaultdict(set),
        "has_ingredient": defaultdict(set),
        "tradename_of": defaultdict(set),
        "consists_of": defaultdict(set),
    }
    one_to_one_relations = {}
    # one_to_one_relations = {"has_tradename": {"subject": defaultdict(set),
    #                                          "object": defaultdict(set)}}
    with open(relfile) as inf, open(outfile, "w") as outf:
        for line in inf:
            x = line.strip().split("|")
            # UMLS always has the CUI in it, while RXNORM does not.
            if outfile == "UMLS":
                object_cui = x[0]
                subject_cui = x[4]
            else:
                object_cui = get_cui(x, 2, 0, 1, aui_to_cui, sdui_to_cui)
                subject_cui = get_cui(x, 6, 4, 5, aui_to_cui, sdui_to_cui)
            if (subject_cui is not None) and (object_cui is not None):
                if subject_cui == object_cui:
                    continue
                predicate = x[7]
                if predicate in single_use_relations:
                    single_use_relations[predicate][subject_cui].add(object_cui)
                elif predicate in one_to_one_relations:
                    one_to_one_relations[predicate]["subject"][subject_cui].add(object_cui)
                    one_to_one_relations[predicate]["object"][object_cui].add(subject_cui)
                else:
                    outf.write(f"{prefix}:{subject_cui}\t{predicate}\t{prefix}:{object_cui}\n")
        for predicate in single_use_relations:
            for subject_cui, objects in single_use_relations[predicate].items():
                if len(objects) > 1:
                    continue
                outf.write(f"{prefix}:{subject_cui}\t{predicate}\t{prefix}:{next(iter(objects))}\n")
        for predicate in one_to_one_relations:
            for subject_cui, objects in one_to_one_relations[predicate]["subject"].items():
                if len(objects) > 1:
                    continue
                if len(one_to_one_relations[predicate]["object"][next(iter(objects))]) > 1:
                    continue
                outf.write(f"{prefix}:{subject_cui}\t{predicate}\t{prefix}:{next(iter(objects))}\n")

    write_concord_metadata(
        metadata_yaml,
        name="build_rxnorm_relationships()",
        description=f"Builds relationships between RxCUI and other identifiers from a CONSO ({conso}) and a REL ({relfile}).",
        sources=sources,
        concord_filename=outfile,
    )


def load_cliques_containing_rxcui(compendium):
    rx_to_clique = {}
    with open(compendium) as infile:
        for line in infile:
            if RXCUI not in line:
                continue
            j = json.loads(line)
            clique = j["identifiers"][0]["i"]
            for terms in j["identifiers"]:
                if terms["i"].startswith(RXCUI):
                    rx_to_clique[terms["i"]] = clique
    return rx_to_clique


def build_pubchem_relationships(infile, outfile, metadata_yaml):
    with open(infile) as inf:
        document = json.load(inf)
    with open(outfile, "w") as outf:
        for annotation in document["Annotations"]["Annotation"]:
            rxnid = annotation["SourceID"]
            cids = annotation.get("LinkedRecords", {}).get("CID", [])
            for cid in cids:
                outf.write(f"{RXCUI}:{rxnid}\tlinked\t{PUBCHEMCOMPOUND}:{cid}\n")

    write_concord_metadata(
        metadata_yaml,
        name="build_pubchem_relationships()",
        description=f"Builds relationships between RxCUI and PubChem Compound identifiers from a PubChem annotations file ({infile}.",
        sources=[
            {
                "type": "PubChem",
                "name": "PubChem RxNorm annotations",
                "description": "PubChem RxNorm mappings generated by pubchem.pull_rxnorm_annotations()",
                "filename": infile,
            }
        ],
        concord_filename=outfile,
    )


class ConflationExclusionRecorder:
    """Records every subject/object pair that ``build_conflation()`` drops, and why, to a gzipped TSV.

    Each reason ``build_conflation()`` drops a pair is also a ``logger.warning`` on STDERR, which
    Snakemake discards once a rule succeeds, so a regression like Babel #754 (the Carbidopa clique
    fragmenting between runs) left no trace of why. This recorder writes those reasons to a
    declared, published Snakemake output instead, so a past run can answer "why didn't these
    conflate?" with one ``zgrep`` (see docs/conflation/drugchemical-exclusions/README.md).

    One row is written per dropped pair, streamed straight to the gzip file rather than buffered,
    because the RXN/UMLS concords are large and many pairs are dropped. ``subject`` and ``object``
    are written in whatever form they had at the drop site: a raw RxCUI for a resolution failure,
    a clique leader for a type or self-pair failure. Where they are raw RxCUIs, ``subject_clique``
    and ``object_clique`` give the clique leader each one resolved to (empty if it resolved to
    none), so a search for a clique's leader finds the rows that dropped its RxCUIs.

    With ``outfilename=None`` nothing is written and only ``counts`` is kept, for callers (such as
    docs/conflation/manual-rows/scripts/replay_manual_rows.py) that don't want the report. Use as a
    context manager, or call ``close()``.
    """

    COLUMNS = [
        "source",
        "reason",
        "subject",
        "object",
        "subject_clique",
        "object_clique",
        "subject_type",
        "object_type",
        "detail",
    ]

    def __init__(self, outfilename=None):
        self.outfilename = outfilename
        self._outf = None
        self._writer = None
        if outfilename is not None:
            self._outf = gzip.open(outfilename, "wt", newline="")
            self._writer = csv.writer(self._outf, dialect=csv.excel_tab)
            self._writer.writerow(self.COLUMNS)
        # (source, reason) -> count, for a summary log line and the metadata YAML.
        self.counts = defaultdict(int)

    def record(
        self,
        source,
        reason,
        subject,
        obj,
        subject_clique="",
        object_clique="",
        subject_type="",
        object_type="",
        detail="",
    ):
        """Record one dropped pair. ``obj`` (not ``object``) avoids shadowing the builtin."""
        if self._writer is not None:
            self._writer.writerow(
                [
                    source,
                    reason,
                    subject,
                    obj,
                    subject_clique or "",
                    object_clique or "",
                    subject_type or "",
                    object_type or "",
                    detail,
                ]
            )
        self.counts[(source, reason)] += 1

    def total(self):
        return sum(self.counts.values())

    def close(self):
        if self._outf is not None:
            self._outf.close()
            self._outf = None
            self._writer = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False


def _validate_and_apply_manual_concords(
    manual_concords: list[tuple[str, str]],
    preferred_curie_for_curie: dict[str, str],
    pairs: list[tuple[str, str]],
    manual_concord_filename: str,
    exclusion_recorder: "ConflationExclusionRecorder | None" = None,
) -> int:
    """Validate each manual concord pair against the chemical compendia and append passing pairs to *pairs*.

    Both CURIEs in a pair must appear in *preferred_curie_for_curie*; if either is absent a warning is
    emitted for that CURIE, the whole pair is skipped, and the skip count returned by this function is
    incremented. When both are absent, a warning is emitted for each before the pair is skipped.
    Passing CURIEs are normalised to their preferred form before being appended. If both CURIEs normalise
    to the same preferred CURIE, a warning is emitted and the self-pair is skipped.

    Returns (skipped, applied_curies) where skipped is the number of skipped pairs and applied_curies
    is the set of preferred CURIEs that were actually added to pairs.
    """
    skipped = 0
    applied_curies: set[str] = set()
    for subject_curie, object_curie in manual_concords:
        subject_ok = subject_curie in preferred_curie_for_curie
        object_ok = object_curie in preferred_curie_for_curie
        if not subject_ok:
            logger.warning(
                f"Manual concord subject {subject_curie} (paired with {object_curie}) is not in any chemical compendium — "
                f"it may have been reclassified (e.g. as a protein). "
                f"If so, remove it from {manual_concord_filename}."
            )
        if not object_ok:
            logger.warning(
                f"Manual concord object {object_curie} (paired with {subject_curie}) is not in any chemical compendium — "
                f"it may have been reclassified (e.g. as a protein). "
                f"If so, remove it from {manual_concord_filename}."
            )
        if not subject_ok or not object_ok:
            if exclusion_recorder is not None:
                missing = []
                if not subject_ok:
                    missing.append(f"subject {subject_curie}")
                if not object_ok:
                    missing.append(f"object {object_curie}")
                exclusion_recorder.record(
                    source="Manual",
                    reason="manual_concord_not_in_compendium",
                    subject=subject_curie,
                    obj=object_curie,
                    detail=f"{' and '.join(missing)} not in any chemical compendium",
                )
            skipped += 1
            continue
        norm_subject = preferred_curie_for_curie[subject_curie]
        norm_object = preferred_curie_for_curie[object_curie]
        if norm_subject == norm_object:
            logger.warning(
                f"Manual concord pair ({subject_curie}, {object_curie}) normalizes to the same preferred CURIE "
                f"({norm_subject}); skipping self-pair."
            )
            if exclusion_recorder is not None:
                exclusion_recorder.record(
                    source="Manual",
                    reason="manual_concord_self_pair",
                    subject=subject_curie,
                    obj=object_curie,
                    detail=f"both normalize to {norm_subject}",
                )
            skipped += 1
            continue
        pairs.append((norm_subject, norm_object))
        applied_curies.add(norm_subject)
        applied_curies.add(norm_object)
    return skipped, applied_curies


def _get_conflation_prefix_sort_order(biolink_model_toolkit) -> dict[str, int]:
    """
    The order in which a conflation's cliques are sorted by the prefix of their preferred identifier.

    This is the order of biolink:ChemicalEntity's id_prefixes in the Biolink Model, with RXCUI, which
    the model doesn't list for that class, at the bottom.

    :param biolink_model_toolkit: The Toolkit from get_biolink_model_toolkit(). It is left unchanged.
    :return: A dictionary of each prefix to its position, 0 being the most preferred.
    :raises RuntimeError: If the Biolink Model lists no prefixes for biolink:ChemicalEntity.
    """
    biolink_chemical_entity = biolink_model_toolkit.get_element(CHEMICAL_ENTITY)
    # A copy, because the Toolkit is cached and shared by the whole process: appending to its own list would
    # register RXCUI for biolink:ChemicalEntity in every later caller.
    conflation_prefix_order = list(biolink_chemical_entity["id_prefixes"])
    if not conflation_prefix_order:
        raise RuntimeError(f"The Biolink Model doesn't have a ChemicalEntity prefix order: {biolink_chemical_entity}")

    # Add RXCUI at the bottom.
    conflation_prefix_order.append("RXCUI")

    return {prefix: i for i, prefix in enumerate(conflation_prefix_order)}


def build_conflation(
    manual_concord_filename,
    rxn_concord,
    umls_concord,
    pubchem_rxn_concord,
    drug_compendium,
    chemical_compendia,
    icrdf_filename,
    outfilename,
    input_metadata_yamls,
    output_metadata_yaml,
    exclusions_outfilename=None,
):
    """RXN_concord contains relationshps between rxcuis that can be used to conflate
    Now we don't want all of them.  We want the ones that are between drugs and chemicals,
    and the ones between drugs and drugs.
    To determine which those are, we're going to have to dig around in all the compendia.
    We also want to get all the clique leaders as well.  For those, we only need to worry if there are RXCUIs
    in the clique.

    Every pair dropped along the way is recorded by a ConflationExclusionRecorder, written to
    ``exclusions_outfilename`` (a gzipped TSV) when one is given; with ``None`` only the counts are
    kept, in the log and the metadata YAML."""

    config = get_config()

    # Records every subject/object pair we drop, and why, to a declared (and published) output so a
    # missing cross-reference (e.g. Babel #754) can be diagnosed from a past run. See
    # docs/conflation/drugchemical-exclusions/README.md.
    exclusion_recorder = ConflationExclusionRecorder(exclusions_outfilename)

    logger.info("Loading information content values...")
    ic_factory = InformationContentFactory(icrdf_filename)

    # How to write a row of this file, and what one really joins: input_data/manual_concords/README.md.
    logger.info("Loading manual concords ...")
    manual_concords = []
    manual_concords_curies = set()
    manual_concords_predicate_counts = defaultdict(int)
    manual_concords_curie_prefix_counts = defaultdict(int)
    with open(manual_concord_filename) as manualf:
        csv_reader = csv.DictReader(manualf, dialect=csv.excel_tab)
        for row in csv_reader:
            # We're only interested in two fields, so you can add additional files ('comment', 'notes', etc.) as needed.
            if "subject" not in row or "object" not in row:
                raise RuntimeError(f"Missing subject or object fields in {manual_concord_filename}: {row}")
            subject_curie = row["subject"].strip()
            object_curie = row["object"].strip()
            if subject_curie == "" or object_curie == "":
                raise RuntimeError(f"Empty subject or object fields in {manual_concord_filename}: {row}")
            manual_concords.append((subject_curie, object_curie))
            manual_concords_predicate_counts[row["predicate"]] += 1
            manual_concords_curies.add(subject_curie)
            manual_concords_curies.add(object_curie)

            sorted_curies = sorted([subject_curie, object_curie])
            prefix_count_label = row["predicate"] + "(" + (" ,".join(sorted_curies)) + ")"
            manual_concords_curie_prefix_counts[prefix_count_label] += 1
    logger.info(f"{len(manual_concords)} manual concords loaded.")

    logger.info("load all chemical compendia so we can normalize identifiers")
    preferred_curie_for_curie = {}
    type_for_preferred_curie = {}
    clique_for_preferred_curie = {}
    for chemical_compendium in chemical_compendia:
        with open(chemical_compendium) as compendiumf:
            logger.info(f"Loading {chemical_compendium}: {get_memory_usage_summary()}")
            for line in compendiumf:
                clique = json.loads(line)
                preferred_id = clique["identifiers"][0]["i"]
                clique_for_preferred_curie[preferred_id] = list(map(lambda ident: ident["i"], clique["identifiers"]))
                type_for_preferred_curie[preferred_id] = clique["type"]
                for ident in clique["identifiers"]:
                    id = ident["i"]
                    preferred_curie_for_curie[id] = preferred_id

    logger.info(
        f"Loaded preferred CURIEs for {len(preferred_curie_for_curie)} CURIEs from the chemical compendia: {get_memory_usage_summary()}"
    )

    logger.info("load drugs")
    drug_rxcui_to_clique = load_cliques_containing_rxcui(drug_compendium)
    chemical_rxcui_to_clique = {}
    for chemical_compendium in chemical_compendia:
        if chemical_compendium == drug_compendium:
            continue
        logger.info(f"load {chemical_compendium}: {get_memory_usage_summary()}")
        chemical_rxcui_to_clique.update(load_cliques_containing_rxcui(chemical_compendium))

    def rxcui_clique(curie):
        """The clique leader an RxCUI belongs to, or "" if it is in no Drug or chemical clique."""
        return drug_rxcui_to_clique.get(curie) or chemical_rxcui_to_clique.get(curie, "")

    pairs = []
    for concfile, source_label in [(rxn_concord, "RXNORM"), (umls_concord, "UMLS")]:
        for subject_curie, _predicate, object_curie in read_concords(concfile):
            # While we do this, we will also normalize all chemicals to their preferred clique IDs.
            if subject_curie in drug_rxcui_to_clique and object_curie in chemical_rxcui_to_clique:
                subject_curie = drug_rxcui_to_clique[subject_curie]
                object_curie = chemical_rxcui_to_clique[object_curie]
                pairs.append((subject_curie, object_curie))
            elif subject_curie in chemical_rxcui_to_clique and object_curie in drug_rxcui_to_clique:
                subject_curie = chemical_rxcui_to_clique[subject_curie]
                object_curie = drug_rxcui_to_clique[object_curie]
                pairs.append((subject_curie, object_curie))
            # OK, this is possible, and it's OK, as long as we get real clique leaders
            elif subject_curie in drug_rxcui_to_clique and object_curie in drug_rxcui_to_clique:
                subject_curie = drug_rxcui_to_clique[subject_curie]
                object_curie = drug_rxcui_to_clique[object_curie]
                pairs.append((subject_curie, object_curie))
            elif subject_curie in chemical_rxcui_to_clique and object_curie in chemical_rxcui_to_clique:
                subject_curie = chemical_rxcui_to_clique[subject_curie]
                object_curie = chemical_rxcui_to_clique[object_curie]
                pairs.append((subject_curie, object_curie))
            else:
                # At least one endpoint is not a RxCUI that belongs to a Drug or chemical clique, so this
                # relationship cannot bridge two cliques and is dropped. This silent drop is the most
                # likely place for a cross-reference (e.g. Babel #754) to vanish when an RxCUI stops
                # being a member of the expected clique upstream, which is why we record it.
                subject_in_drug = subject_curie in drug_rxcui_to_clique
                subject_in_chem = subject_curie in chemical_rxcui_to_clique
                object_in_drug = object_curie in drug_rxcui_to_clique
                object_in_chem = object_curie in chemical_rxcui_to_clique
                exclusion_recorder.record(
                    source=source_label,
                    reason="rxcui_not_in_any_clique",
                    subject=subject_curie,
                    obj=object_curie,
                    subject_clique=rxcui_clique(subject_curie),
                    object_clique=rxcui_clique(object_curie),
                    detail=(
                        f"subject in_drug={subject_in_drug} in_chem={subject_in_chem}; "
                        f"object in_drug={object_in_drug} in_chem={object_in_chem}"
                    ),
                )

    # Add the manual concords, normalizing CURIEs to their preferred form.
    manual_concords_skipped, manual_concords_applied_curies = _validate_and_apply_manual_concords(
        manual_concords, preferred_curie_for_curie, pairs, manual_concord_filename, exclusion_recorder
    )

    # We've had some issues with non-chemical types getting conflated, so we filter those out here.
    biolink_model_toolkit = get_biolink_model_toolkit(config["biolink_version"])
    biolink_chemical_types = set(
        biolink_model_toolkit.get_descendants(
            CHEMICAL_ENTITY,
            reflexive=True,
            formatted=True,
            mixin=True,
        )
    )
    logger.info(f"Filtering RxCUI pairs to those in these Biolink chemical types: {sorted(biolink_chemical_types)}")
    for subject_curie, _predicate, object_curie in read_concords(pubchem_rxn_concord):
        # Hold on to the raw (pre-normalization) CURIEs so the exclusion report shows what was
        # actually in the PubChem concord, not a half-normalized value.
        raw_subject_curie = subject_curie
        raw_object_curie = object_curie

        if subject_curie in drug_rxcui_to_clique:
            subject_curie = drug_rxcui_to_clique[subject_curie]
        elif subject_curie in chemical_rxcui_to_clique:
            subject_curie = chemical_rxcui_to_clique[subject_curie]
        else:
            logger.warning(
                f"Subject in subject-object pair ({subject_curie}, {object_curie}) isn't mapped to a RxCUI, skipping."
            )
            exclusion_recorder.record(
                source="PUBCHEM_RXNORM",
                reason="rxcui_not_in_any_clique",
                subject=raw_subject_curie,
                obj=raw_object_curie,
                object_clique=rxcui_clique(raw_object_curie),
                detail="subject RxCUI not in any Drug or chemical clique",
            )
            continue
            # raise RuntimeError(f"Unknown identifier in drugchemical conflation as subject: {subject_curie}")

        if object_curie in drug_rxcui_to_clique:
            object_curie = drug_rxcui_to_clique[object_curie]
        elif object_curie in chemical_rxcui_to_clique:
            object_curie = chemical_rxcui_to_clique[object_curie]
        else:
            logger.warning(
                f"Object in subject-object pair ({subject_curie}, {object_curie}) isn't mapped to a RxCUI, skipping."
            )
            exclusion_recorder.record(
                source="PUBCHEM_RXNORM",
                reason="rxcui_not_in_any_clique",
                subject=raw_subject_curie,
                obj=raw_object_curie,
                subject_clique=subject_curie,
                detail="object not in any Drug or chemical clique",
            )
            # raise RuntimeError(f"Unknown identifier in drugchemical conflation as object: {object_curie}")
            # Every PUBCHEM_RXNORM row ends here: its object is a PUBCHEM.COMPOUND, never an RxCUI, so
            # this concord adds no pairs and the checks below are never reached (#1533).
            continue

        # Normalize both the subject and object, otherwise skip them.
        if subject_curie not in preferred_curie_for_curie:
            logger.warning(
                f"Subject in subject-object pair ({subject_curie}, {object_curie}) has no preferred CURIE, skipping."
            )
            exclusion_recorder.record(
                source="PUBCHEM_RXNORM",
                reason="no_preferred_curie",
                subject=subject_curie,
                obj=object_curie,
                detail="subject clique leader not in preferred_curie_for_curie",
            )
            continue
        subject_curie = preferred_curie_for_curie[subject_curie]

        if object_curie not in preferred_curie_for_curie:
            logger.warning(
                f"Object in subject-object pair ({subject_curie}, {object_curie}) has no preferred CURIE, skipping."
            )
            exclusion_recorder.record(
                source="PUBCHEM_RXNORM",
                reason="no_preferred_curie",
                subject=subject_curie,
                obj=object_curie,
                detail="object clique leader not in preferred_curie_for_curie",
            )
            continue
        object_curie = preferred_curie_for_curie[object_curie]

        if subject_curie == object_curie:
            logger.warning(
                f"Subject and object in subject-object pair ({subject_curie}, {object_curie}) normalize to the same identifier ({subject_curie}), skipping."
            )
            exclusion_recorder.record(
                source="PUBCHEM_RXNORM",
                reason="self_pair",
                subject=raw_subject_curie,
                obj=raw_object_curie,
                subject_clique=subject_curie,
                object_clique=object_curie,
                detail=f"both normalize to {subject_curie}",
            )
            continue

        # Either the subject or the object might not be a chemical -- for example, MESH:C415772 shows up here,
        # but it's a gene, not a chemical.
        subject_type = type_for_preferred_curie[subject_curie]
        if subject_type not in biolink_chemical_types:
            logger.warning(
                f"Subject in subject-object pair ({subject_curie}, {object_curie}) has type {subject_type}, which is is not a chemical type, skipping."
            )
            exclusion_recorder.record(
                source="PUBCHEM_RXNORM",
                reason="non_chemical_type",
                subject=subject_curie,
                obj=object_curie,
                subject_type=subject_type,
                object_type=type_for_preferred_curie.get(object_curie, ""),
                detail="subject type is not a biolink:ChemicalEntity descendant",
            )
            continue

        object_type = type_for_preferred_curie[object_curie]
        if object_type not in biolink_chemical_types:
            logger.warning(
                f"Object in subject-object pair ({subject_curie}, {object_curie}) has type {object_type}, which is is not a chemical type, skipping."
            )
            exclusion_recorder.record(
                source="PUBCHEM_RXNORM",
                reason="non_chemical_type",
                subject=subject_curie,
                obj=object_curie,
                subject_type=subject_type,
                object_type=object_type,
                detail="object type is not a biolink:ChemicalEntity descendant",
            )
            continue

        pairs.append((subject_curie, object_curie))

    # Glommin' time
    logger.info(f"glom: {get_memory_usage_summary()}")
    gloms = {}
    glom(gloms, pairs, unique_prefixes=unique_prefixes_from_config("drugchemical_unique_prefixes"))

    # Set up the preferred conflation type order.
    # preferred_conflation_type_order = PREFERRED_CONFLATION_TYPE_ORDER
    # logger.info(f"Using preferred_conflation_type_order: {json.dumps(preferred_conflation_type_order, indent=2)}")

    # Grouping conflation IDs by type is a great idea, and almost works! Unfortunately, we're currently
    # identifying too many things as ChemicalEntity for this to work properly -- non-ideal concepts like
    # CHEBI:5931 "insulin human" get placed further down in the conflation list than lots of other identifiers,
    # including UNII:AVT680JB39 "Insulin pork", which is NOT good.
    #
    # So, instead, I'm going to group them by prefix and then to sort it using the ChemicalEntity
    # prefix sort order.
    conflation_prefix_sort_order = _get_conflation_prefix_sort_order(biolink_model_toolkit)
    logger.info(f"Using prefix sort order: {json.dumps(conflation_prefix_sort_order, indent=2)}")

    # Write out all the resulting cliques.
    written = set()
    with jsonlines.open(outfilename, "w") as outf:
        cliques = list(gloms.values())
        total_clique_count = len(gloms)
        clique_count = 0
        start_time = time.time_ns()
        for clique in cliques:
            # 0. Provide ongoing tracking of this task. There are only ~10K conflations, but
            # it's useful to know how quickly they are being processed.
            clique_count += 1
            if (clique_count == 1) or (clique_count % 1000 == 0):
                time_elapsed_seconds = (time.time_ns() - start_time) / 1e9
                if time_elapsed_seconds < 0.001:
                    # We don't want to divide by zero.
                    time_elapsed_seconds = 0.001
                remaining_cliques = total_clique_count - clique_count
                logger.info(
                    f"Generating DrugChemical conflations currently at {clique_count:,} out of {total_clique_count:,} ({clique_count / total_clique_count * 100:.2f}%) in {format_timespan(time_elapsed_seconds)}: {get_memory_usage_summary()}"
                )
                logger.info(
                    f" - Current rate: {clique_count / time_elapsed_seconds:.2f} cliques/second or {time_elapsed_seconds / clique_count:.6f} seconds/clique."
                )

                time_remaining_seconds = time_elapsed_seconds / clique_count * remaining_cliques
                logger.info(f" - Estimated time remaining: {format_timespan(time_remaining_seconds)}")

            # 1. Prepare a list of identifiers so we can iterate over them.
            fs = frozenset(clique)
            if fs in written:
                continue
            conflation_id_list = list(clique)

            # 2. Normalize every member to its clique leader, dropping duplicates and keeping first-seen order.
            normalized_conflation_id_list = list()
            for iid in conflation_id_list:
                # Normalization shouldn't be needed here, because they're all clique leaders, but just in case.
                if iid not in preferred_curie_for_curie:
                    raise RuntimeError(
                        f"Conflation clique member {iid} (in clique {conflation_id_list}) is not in any chemical "
                        f"compendium. This is an internal logic error: all CURIEs entering glom() should have been "
                        f"validated against the compendia beforehand. Check the RXN/UMLS concord processing paths "
                        f"above, as manual concord entries from {manual_concord_filename} are already validated by "
                        f"_validate_and_apply_manual_concords."
                    )
                preferred_curie = preferred_curie_for_curie[iid]
                if preferred_curie != iid:
                    logger.warning(
                        f"Conflation leader {iid} should have been normalized to {preferred_curie}, normalizing now."
                    )
                if preferred_curie not in normalized_conflation_id_list:
                    normalized_conflation_id_list.append(preferred_curie)

            # After all the normalization, it's possible that we'll end up with a conflation that only has a
            # single identifier in it. If so, we don't need to add it to the conflation list, because it won't
            # do anything there.
            if len(normalized_conflation_id_list) == 1:
                logger.debug(
                    f"Found a DrugChemical conflation with a single identifier, skipping: {normalized_conflation_id_list}."
                )
                exclusion_recorder.record(
                    source="glom",
                    reason="single_identifier_conflation",
                    subject=normalized_conflation_id_list[0],
                    obj="",
                    detail="clique collapsed to a single identifier after normalization",
                )
                continue

            # 3. Order the members (see conflation_member_sort_key()). If we want to put a Biolink type order back,
            # group by type_for_preferred_curie first -- and remember to sort each group in that type's prefix
            # order, which the previous implementation forgot to do.
            clique_ics = []
            sort_keys = {}
            for curie in normalized_conflation_id_list:
                clique_for_id = clique_for_preferred_curie[curie]
                clique_ic = ic_factory.get_ic({"identifiers": list(map(lambda c: {"identifier": c}, clique_for_id))})
                clique_ics.append(clique_ic)
                sort_keys[curie] = conflation_member_sort_key(
                    curie, conflation_prefix_sort_order, clique_ic, len(clique_for_id)
                )
            final_conflation_id_list = sorted(normalized_conflation_id_list, key=sort_keys.get)

            # Write out all the identifiers.
            logger.info(f"Ordered DrugChemical conflation {final_conflation_id_list} with IC values {clique_ics}.")
            outf.write(final_conflation_id_list)
            written.add(fs)

    # Finalize the exclusion report and log a summary of why pairs were dropped.
    exclusion_recorder.close()
    if exclusions_outfilename is None:
        logger.info(f"Dropped {exclusion_recorder.total():,} DrugChemical pairs (no exclusion report requested).")
    else:
        logger.info(f"Wrote {exclusion_recorder.total():,} excluded DrugChemical pairs to {exclusions_outfilename}.")
    exclusion_counts_by_reason = {}
    for (source, reason), count in sorted(exclusion_recorder.counts.items()):
        logger.info(f" - {source} / {reason}: {count:,}")
        exclusion_counts_by_reason[f"{source}/{reason}"] = count

    # Write out metadata.yaml
    write_combined_metadata(
        output_metadata_yaml,
        typ="conflation",
        name="drugchemical.build_conflation()",
        description="Build DrugChemical conflation.",
        combined_from_filenames=input_metadata_yamls,
        also_combined_from={
            "Manual": {
                "name": "DrugChemical Manual",
                "filename": manual_concord_filename,
                "counts": {
                    "count_concords": len(manual_concords),
                    "count_concords_skipped": manual_concords_skipped,
                    "count_concords_applied": len(manual_concords) - manual_concords_skipped,
                    "count_distinct_curies": len(manual_concords_curies),
                    "count_distinct_curies_applied": len(manual_concords_applied_curies),
                    "predicates": dict(manual_concords_predicate_counts),
                    "prefix_counts": dict(manual_concords_curie_prefix_counts),
                },
            },
            "Exclusions": {
                "name": "DrugChemical excluded pairs",
                "filename": exclusions_outfilename,
                "counts": {
                    "count_excluded_pairs": exclusion_recorder.total(),
                    "count_by_source_and_reason": exclusion_counts_by_reason,
                },
            },
        },
    )


def chemical_conflation_prefix_sort_order(biolink_version):
    """Map each prefix to its rank for ordering chemical conflation members, for a Biolink Model version.

    The order is the Biolink ChemicalEntity ``id_prefixes`` list with RXCUI appended at the bottom (see
    _get_conflation_prefix_sort_order()); a prefix in neither ranks after all of them (see
    conflation_member_sort_key()).
    """
    return _get_conflation_prefix_sort_order(get_biolink_model_toolkit(biolink_version))


# Rank given to a prefix missing from the chemical conflation prefix order, and the IC assumed for a clique that
# has none: both sort such members after every ranked/scored one.
UNRANKED_PREFIX_ORDER = 100
MISSING_CLIQUE_IC = 100.0


def conflation_member_sort_key(curie, prefix_sort_order, clique_ic, clique_size):
    """Sort key for one clique leader in a chemical conflation; the smallest key leads the conflation.

    Members sort by:
      1. prefix, in ``prefix_sort_order`` (from chemical_conflation_prefix_sort_order()); unranked prefixes come
         last, alphabetically among themselves;
      2. the clique's information content, lowest first, so more general concepts lead;
      3. the clique's size, largest first;
      4. the CURIE's numerical suffix, smallest first (CURIEs without one last), then the CURIE itself.

    This does NOT order by Biolink type: we identify too many things as ChemicalEntity for a type order to work
    (see the note in build_conflation()).
    """
    prefix = Text.get_prefix(curie)
    numerical_suffix = get_numerical_curie_suffix(curie)
    return (
        prefix_sort_order.get(prefix, UNRANKED_PREFIX_ORDER),
        prefix,
        MISSING_CLIQUE_IC if clique_ic is None else float(clique_ic),
        -clique_size,
        sys.maxsize if numerical_suffix is None else numerical_suffix,
        curie,
    )


def sort_by_curie_suffix(curie):
    """
    Sort function to sort by curie suffix. We can't just use get_numerical_curie_suffix() because it returns None
    for CURIEs without a numerical suffix. However, we can return a tuple with either a True or False as the first
    value to sort Nones after non-None values. As suggested by https://stackoverflow.com/a/72138073/27310

    :param curie: The CURIE to sort.
    :return: A tuple of either (False, None) if the CURIE doesn't have a numerical suffix or (True, suffix) if it does.
    """
    suffix = get_numerical_curie_suffix(curie)
    return suffix is None, suffix
