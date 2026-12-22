"""Characterize the trailing "(...)" tags the Plant Ontology writes inside its synonym strings.

PO's synonym *values* carry their own scope and language, e.g. ``"wood (exact)"``,
``"planta entera (Spanish, exact)"``, ``"macrostrobili (related, plural)"``. Babel reads synonyms
from UberGraph as plain strings, so without cleaning every PO synonym would reach Name Resolver
with that tag attached. A few carry two tags, e.g. ``"cono (Spanish, exact) (related)"``. Before
deciding how to clean them, this script tabulates every trailing parenthetical on every PO synonym,
over the whole ontology rather than a sample.

It queries UberGraph for all four oboInOwl synonym predicates on every ``PO_`` class and writes
``tag_counts.json`` next to this file:

- ``synonyms``: total synonym strings.
- ``no_tag``: strings with no trailing tag that ``split_po_synonym_tags()`` recognizes.
- ``more_than_one_tag``: strings ending in two or more tags.
- ``dropped_by_clean_po_synonym``: translations, which Babel leaves out.
- ``by_shape``: how many strings end in each *shape* of tag, where a shape is every tag in order,
  with any language name replaced by ``<Language>`` (so "(Spanish, exact)" and "(Japanese, exact)"
  count together).
- ``languages``: how many strings carry each language name.
- ``parentheticals_kept``: every name Babel keeps that still ends in a "(...)" once its tags are
  off. These should be genuine parts of a name; a scope or language word here is a tag the cleaner
  missed.

Run from the repository root::

    uv run python docs/sources/PO/synonyms/analyze_synonym_tags.py
"""

import json
import re
from collections import Counter
from pathlib import Path

from src.datahandlers.obo import PO_SYNONYM_LANGUAGES, clean_po_synonym, split_po_synonym_tags
from src.triplestore import TripleStore

QUERY = """
prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#>
prefix owl: <http://www.w3.org/2002/07/owl#>
prefix oboInOwl: <http://www.geneontology.org/formats/oboInOwl#>
SELECT ?cls ?pred ?val
from <http://reasoner.renci.org/ontology>
WHERE {
  VALUES ?pred { oboInOwl:hasRelatedSynonym oboInOwl:hasNarrowSynonym oboInOwl:hasBroadSynonym oboInOwl:hasExactSynonym }
  ?cls ?pred ?val .
  FILTER(STRSTARTS(STR(?cls), "http://purl.obolibrary.org/obo/PO_"))
}
"""

TRAILING_PARENTHETICAL = re.compile(r"\([^()]*\)\s*$")


def main():
    rows = TripleStore("https://ubergraph.apps.renci.org/sparql").query_template(
        inputs={}, outputs=["cls", "pred", "val"], template_text=QUERY
    )
    tag_counts = Counter()
    by_shape = Counter()
    languages = Counter()
    dropped = 0
    parentheticals_kept = set()
    for row in rows:
        _, tags = split_po_synonym_tags(row["val"])
        tag_counts[len(tags)] += 1
        if tags:
            by_shape[
                " ".join(
                    "(" + ", ".join("<Language>" if w in PO_SYNONYM_LANGUAGES else w for w in tag) + ")" for tag in tags
                )
            ] += 1
        languages.update(PO_SYNONYM_LANGUAGES.intersection(word for tag in tags for word in tag))
        name = clean_po_synonym(row["val"])
        if name is None:
            dropped += 1
        elif TRAILING_PARENTHETICAL.search(name):
            parentheticals_kept.add(name)

    result = {
        "synonyms": len(rows),
        "no_tag": tag_counts[0],
        "more_than_one_tag": sum(count for tags, count in tag_counts.items() if tags > 1),
        "dropped_by_clean_po_synonym": dropped,
        "by_shape": dict(by_shape.most_common()),
        "languages": dict(languages.most_common()),
        "parentheticals_kept": sorted(parentheticals_kept),
    }
    out = Path(__file__).parent / "tag_counts.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(
        f"wrote {out}: {len(rows)} synonyms, {len(by_shape)} tag shapes, {len(parentheticals_kept)} parentheticals kept"
    )


if __name__ == "__main__":
    main()
