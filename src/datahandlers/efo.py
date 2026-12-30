import gzip
import logging
from pathlib import Path

import pyoxigraph

from src.babel_utils import parse_rdf_literal, pull_via_urllib
from src.datahandlers.orphanet import is_orphanet_curie
from src.metadata.provenance import write_concord_metadata
from src.predicates import OWL_DEPRECATED
from src.prefixes import EFO
from src.properties import Property
from src.util import LoggingUtil, Text, curie_format_problem

logger = LoggingUtil.init_logging(__name__, level=logging.WARNING)


def pull_efo():
    _ = pull_via_urllib("http://www.ebi.ac.uk/efo/", "efo.owl", subpath="EFO", decompress=False)


class EFOgraph:
    """Load the mesh rdf file for querying"""

    def __init__(self, efo_owl_file_path):
        """There is a problem with enzyme.rdf.  As pulled from expasy, it includes this:

        <owl:Ontology rdf:about="">
        <owl:imports rdf:resource="http://purl.uniprot.org/core/"/>
        </owl:Ontology>

        That about='' really makes pyoxigraph annoyed. So we have to give it a base_iri on load, then its ok"""
        from datetime import datetime as dt

        logger.info(f"Loading EFO from {efo_owl_file_path}.")
        start = dt.now()
        self.m = pyoxigraph.Store()
        with open(efo_owl_file_path) as inf:
            self.m.bulk_load(input=inf, format=pyoxigraph.RdfFormat.RDF_XML, base_iri="http://example.org/")
        end = dt.now()
        logger.info(f"EFO loading complete in {end - start}.")

    def pull_EFO_labels_and_synonyms(self, lname, sname):
        """Write every EFO term's labels and synonyms, except those of deprecated terms.

        A term marked ``owl:deprecated true`` supplies neither: EFO renames each one "obsolete_<old name>"
        (EFO_0003063 "obsolete_polymyositis"), and before this filter 2,378 such names shipped as clique members'
        labels in 2026jul22 (#1039). The terms arrive as members through other sources' xrefs (MONDO:0019127
        exactMatch EFO:0003063), and that membership is kept, since a retired EFO id is still a valid identifier
        for its replacement's clique (#913); only the name goes. The filter is on the flag rather than the
        "obsolete" text because the flag also covers 16 deprecated measurement terms with ordinary names, and
        text-matching would also catch real names such as NCIT's "Germ Cell Tumor by Obsolete Classification".
        EFO_0002302 "obsolete_H720" is not flagged and so keeps its label.
        """
        with open(lname, "w") as labelfile, open(sname, "w") as synfile:
            for labeltype in ["skos:prefLabel", "skos:altLabel", "rdfs:label"]:
                s = f"""   PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
                        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
                        PREFIX owl: <http://www.w3.org/2002/07/owl#>

                        SELECT DISTINCT ?x ?label
                        WHERE {{
                            ?x {labeltype} ?label .
                            FILTER NOT EXISTS {{ ?x owl:deprecated true }}
                        }}
                """
                qres = self.m.query(s)
                for row in list(qres):
                    iterm = str(row["x"])
                    label = parse_rdf_literal(str(row["label"]))
                    efoid = iterm[:-1].split("/")[-1]
                    if not efoid.startswith("EFO_"):
                        continue
                    efo_id = efoid.split("_")[-1]
                    synfile.write(f"{EFO}:{efo_id}\t{labeltype}\t{label}\n")
                    if not labeltype == "skos:altLabel":
                        labelfile.write(f"{EFO}:{efo_id}\t{label}\n")

    def write_EFO_deprecated_properties(self, outfile):
        """Write OWL_DEPRECATED properties for every deprecated EFO term.

        The value is the term's efo:reason_for_obsolescence if present, otherwise "true".
        Written as gzipped JSONL, matching the properties file ChEBI writes
        (src/createcompendia/chemicals.py, get_chebi_concord.jsonl.gz).
        """
        s = """
        PREFIX owl: <http://www.w3.org/2002/07/owl#>
        PREFIX efo: <http://www.ebi.ac.uk/efo/>
        SELECT DISTINCT ?term ?reason WHERE {
            ?term owl:deprecated true .
            OPTIONAL { ?term efo:reason_for_obsolescence ?reason }
        }
        """
        qres = self.m.query(s)
        Path(outfile).parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(outfile, "wt") as f:
            for row in list(qres):
                iterm = str(row["term"])
                efoid = iterm.rstrip(">").split("/")[-1]
                if not efoid.startswith("EFO_"):
                    continue
                curie = f"{EFO}:{efoid.split('_')[-1]}"
                reason = row["reason"]
                value = parse_rdf_literal(str(reason)) if reason is not None else "true"
                prop = Property(
                    curie=curie,
                    predicate=OWL_DEPRECATED,
                    value=value,
                    source="EFO",
                )
                f.write(prop.to_json_line() + "\n")

    def pull_EFO_ids(self, roots, idfname):
        """Write every EFO class under each ``(root CURIE, Biolink type)`` in ``roots`` to ``idfname``, with its type.

        A root may be an EFO or a MONDO CURIE: EFO files its own disease classes under its copy of MONDO_0000001
        (see diseasephenotype.write_efo_ids()), and only ``EFO_`` classes are written. A class under several roots is
        written once, with the type of the first root in ``roots`` that reaches it, as obo.write_obo_ids() does;
        read_identifier_file() would otherwise keep whichever of its rows came last.
        """
        written = set()
        with open(idfname, "w") as idfile:
            for root, rtype in roots:
                s = f""" PREFIX EFO: <http://www.ebi.ac.uk/efo/EFO_>
                       PREFIX MONDO: <http://purl.obolibrary.org/obo/MONDO_>
                       PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

                       SELECT DISTINCT ?x
                       WHERE {{ ?x rdfs:subClassOf* {root} }}
                """
                qres = self.m.query(s)
                for row in list(qres):
                    iterm = str(row["x"])
                    efoid = iterm[:-1].split("/")[-1]
                    if efoid.startswith("EFO_"):
                        curie = f"{EFO}:{efoid.split('_')[-1]}"
                        if curie in written:
                            continue
                        written.add(curie)
                        idfile.write(f"{curie}\t{rtype}\n")

    @staticmethod
    def _upper_prefixes(excluded_target_prefixes):
        """Upper-case a caller's prefix collection once, for comparison against upper-cased CURIE
        prefixes in _is_excluded_target(). Callers do this once per query rather than once per
        result row, and it lets a caller pass a lower-case constant (e.g. prefixes.UNIPROTKB, which
        is "UniProtKB") without it silently never matching."""
        return {prefix.upper() for prefix in excluded_target_prefixes}

    @staticmethod
    def _is_excluded_target(otherid, excluded_upper):
        """True if otherid should be dropped from a concord: either it's Orphanet (excluded
        unconditionally -- Orphanet xrefs/exactMatches out of EFO have proven unreliable, see the
        callers below) or its CURIE prefix is in ``excluded_upper``, the caller's already
        upper-cased excluded_target_prefixes (e.g. MP, passed by
        diseasephenotype.EFO_EXCLUDED_XREF_PREFIXES to keep MP disjoint from EFO -- see
        docs/sources/MP/disjointness.md). Orphanet is enforced here rather than via
        excluded_target_prefixes' default value so a caller that passes its own list (as
        diseasephenotype.py does) can't accidentally drop the Orphanet exclusion.

        ponytail: prefix compared with a raw split, not Text.get_prefix(), which raises on a
        colonless string -- otherid can be colonless here (see callers).
        """
        if is_orphanet_curie(otherid):
            return True
        return otherid.split(":", 1)[0].upper() in excluded_upper

    def get_exacts(self, iri, outfile, excluded_target_prefixes=()):
        query = f"""
         prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#>
         prefix UBERON: <http://purl.obolibrary.org/obo/UBERON_>
         prefix CL: <http://purl.obolibrary.org/obo/CL_>
         prefix GO: <http://purl.obolibrary.org/obo/GO_>
         prefix CHEBI: <http://purl.obolibrary.org/obo/CHEBI_>
         prefix MONDO: <http://purl.obolibrary.org/obo/MONDO_>
         prefix MONDOH: <http://purl.obolibrary.org/obo/mondo#>
         prefix HP: <http://purl.obolibrary.org/obo/HP_>
         prefix EFO: <http://www.ebi.ac.uk/efo/EFO_>
         prefix NCIT: <http://purl.obolibrary.org/obo/NCIT_>
         prefix SKOS: <http://www.w3.org/2004/02/skos/core#>
         prefix icd11.foundation: <http://id.who.int/icd/entity/>
         SELECT DISTINCT ?match
         WHERE {{
             {{ {iri} SKOS:exactMatch ?match. }}
             UNION
             {{ {iri} MONDOH:exactMatch ?match. }}
         }}
         """
        qres = self.m.query(query)
        excluded_upper = self._upper_prefixes(excluded_target_prefixes)
        nwrite = 0
        for row in list(qres):
            other = str(row["match"])
            try:
                otherid = Text.opt_to_curie(other[1:-1])
            except ValueError as verr:
                logger.error(f"Could not translate {other[1:-1]} into a CURIE, will be used as-is: {verr}")
                otherid = other[1:-1]

            if self._is_excluded_target(otherid, excluded_upper):
                logger.warning(f"Skipping excluded exactMatch '{otherid}' in EFOgraph.get_exacts({iri})")
                continue
            outfile.write(f"{iri}\tskos:exactMatch\t{otherid}\n")
            nwrite += 1
        return nwrite

    def get_xrefs(self, iri, outfile, excluded_target_prefixes=()):
        """Write ``iri``'s oboInOwl:hasDbXref targets to ``outfile`` as concord rows.

        Returns how many xrefs were skipped as malformed CURIEs (see the comment at the check).
        """
        query = f"""
         prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#>
         prefix EFO: <http://www.ebi.ac.uk/efo/EFO_>
         prefix oboInOwl: <http://www.geneontology.org/formats/oboInOwl#>
         SELECT DISTINCT ?match
         WHERE {{
             {{ {iri} oboInOwl:hasDbXref ?match. }}
         }}
         """
        qres = self.m.query(query)
        excluded_upper = self._upper_prefixes(excluded_target_prefixes)
        skipped_malformed = 0
        for row in list(qres):
            other = str(row["match"])
            # EFO's xref literals are hand-entered and some carry stray whitespace, e.g. EFO 3.95.0's
            # EFO_0011048 has `<oboInOwl:hasDbXref> MedDRA:10059516</oboInOwl:hasDbXref>`. Strip it
            # here: a padded CURIE is rejected by the shared concord parser
            # (src/model/intermediates.py), and it also slipped past _is_excluded_target().
            # parse_rdf_literal() handles a language-tagged literal too, which other[1:-1] did not.
            other_without_brackets = parse_rdf_literal(other).strip()
            try:
                other_id = Text.opt_to_curie(other_without_brackets)
            except ValueError as verr:
                logger.warning(
                    f"Could not translate '{other_without_brackets}' into a CURIE in "
                    + f"EFOgraph.get_xrefs({iri}), skipping: {verr}"
                )
                continue
            if self._is_excluded_target(other_id, excluded_upper):
                logger.warning(f"Skipping excluded xref '{other_id}' in EFOgraph.get_xrefs({iri})")
                continue
            # EFO's xrefs include free text that merely contains a colon: "KEGG COMPOUND:C20409"
            # (EFO_0803478), "PERSON: Dani Welter", "UKBiobank Data Field: 23551". No prefix
            # registered for a disease or phenotype class looks like that, so write_compendium()
            # would drop them anyway, but as concord rows they bloat the metadata's prefix_counts and
            # the source-impact report (#1117). curie_format_problem() is the check write_compendium()
            # applies, so a row skipped here is one that could never reach a compendium. The count
            # goes into the concord metadata (make_concords()) rather than a warning per row.
            if problem := curie_format_problem(other_id):
                logger.debug("Skipping malformed xref %r in EFOgraph.get_xrefs(%s): %s", other_id, iri, problem)
                skipped_malformed += 1
                continue
            outfile.write(f"{iri}\toboInOwl:hasDbXref\t{other_id}\n")
        return skipped_malformed


def make_labels(owlfile, labelfile, synfile):
    m = EFOgraph(owlfile)
    m.pull_EFO_labels_and_synonyms(labelfile, synfile)


def make_ids(roots, owlfile, idfname):
    m = EFOgraph(owlfile)
    m.pull_EFO_ids(roots, idfname)


def make_deprecated_properties(owlfile, outfile):
    m = EFOgraph(owlfile)
    m.write_EFO_deprecated_properties(outfile)


def make_concords(
    owlfile,
    idfilename,
    outfilename,
    provenance_metadata=None,
    excluded_target_prefixes=(),
    exact_match_only_types=(),
):
    """Given a list of identifiers, find out all of the equivalent identifiers from the owl.

    Each EFO id is concorded through its exactMatches, or, if it has none, through its oboInOwl:hasDbXref xrefs.

    :param excluded_target_prefixes: xref/exactMatch targets whose CURIE prefix is in this
        collection are dropped. The disease/phenotype build passes
        diseasephenotype.EFO_EXCLUDED_XREF_PREFIXES here, so that EFO's (untrusted) direct xrefs to
        Mammalian Phenotype terms and its citations of the papers a term was curated from never enter
        the concord — see docs/sources/MP/disjointness.md and docs/sources/EFO/pmid-xrefs/README.md.
    :param exact_match_only_types: Biolink types (the ids file's second column) whose EFO ids are concorded
        through exactMatches only, never falling back to xrefs. See diseasephenotype.EFO_EXACT_MATCH_ONLY_TYPES.
    """
    m = EFOgraph(owlfile)
    skipped_malformed_xrefs = 0
    with open(idfilename) as inf, open(outfilename, "w") as concfile:
        for line in inf:
            efo_id, _, efo_type = line.rstrip("\n").partition("\t")
            nexacts = m.get_exacts(efo_id, concfile, excluded_target_prefixes=excluded_target_prefixes)
            if nexacts == 0 and efo_type not in exact_match_only_types:
                skipped_malformed_xrefs += m.get_xrefs(
                    efo_id, concfile, excluded_target_prefixes=excluded_target_prefixes
                )

    if provenance_metadata is not None:
        excluded_note = (
            f" Xref targets with these prefixes were excluded: {sorted(excluded_target_prefixes)}."
            if excluded_target_prefixes
            else ""
        )
        write_concord_metadata(
            provenance_metadata,
            name="Experimental Factor Ontology (EFO) cross-references",
            description=f"Cross-references from the Experimental Factor Ontology (EFO) for the EFO IDs in {idfilename}.{excluded_note}",
            sources=[
                {
                    "name": "Experimental Factor Ontology",
                    "url": "http://www.ebi.ac.uk/efo/efo.owl",
                }
            ],
            counts={"skipped_malformed_xrefs": skipped_malformed_xrefs},
            concord_filename=outfilename,
        )
