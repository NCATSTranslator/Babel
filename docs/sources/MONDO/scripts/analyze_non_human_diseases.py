"""Regenerate the counts in ``docs/sources/MONDO/README.md`` ("Non-human animal diseases") from mondo.json.

The README's claim is that MONDO's non-human animal disease terms are safe to ingest as they are: none
of them also sits under "human disease", almost none has an exactMatch, the exactMatch targets they do
have are claimed by no other MONDO term (so they can't glom a human clique), and their other mappings
are hasDbXrefs to namespaces Babel doesn't read. This counts each of those, plus the names they share
with a human disease term (label or any synonym, compared case-insensitively), which is where they
could compete with a human term in NameRes.

"Under" a term means its ``is_a`` descendants, not counting the term itself. Deprecated terms are
skipped. Usage::

    curl -sL -o data/mondo-json/mondo.json http://purl.obolibrary.org/obo/mondo.json
    uv run python docs/sources/MONDO/scripts/analyze_non_human_diseases.py \\
        --mondo-json data/mondo-json/mondo.json --out docs/sources/MONDO/non-human-diseases.json
"""

import argparse
import collections
import json

MONDO_IRI_PREFIX = "http://purl.obolibrary.org/obo/MONDO_"
NON_HUMAN_ANIMAL_DISEASE = MONDO_IRI_PREFIX + "0005583"
HUMAN_DISEASE = MONDO_IRI_PREFIX + "0700096"
EXACT_MATCH = "http://www.w3.org/2004/02/skos/core#exactMatch"


def iri_namespace(iri):
    """The part of an exactMatch IRI before its local id: ``.../obo/NCIT_C1`` -> ``.../obo/NCIT_``."""
    head, sep, _ = iri.rpartition("_" if "/obo/" in iri else "/")
    return head + sep


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mondo-json", default="data/mondo-json/mondo.json")
    parser.add_argument("--out", default="docs/sources/MONDO/non-human-diseases.json")
    args = parser.parse_args()

    with open(args.mondo_json, encoding="utf8") as inf:
        graph = json.load(inf)["graphs"][0]
    nodes = {
        node["id"]: node
        for node in graph["nodes"]
        if node["id"].startswith(MONDO_IRI_PREFIX)
        and node.get("type") == "CLASS"
        and not (node.get("meta") or {}).get("deprecated")
    }
    children = collections.defaultdict(set)
    for edge in graph["edges"]:
        if edge["pred"] == "is_a" and edge["sub"] in nodes and edge["obj"] in nodes:
            children[edge["obj"]].add(edge["sub"])

    def descendants(root):
        found, todo = set(), [root]
        while todo:
            for child in children[todo.pop()] - found:
                found.add(child)
                todo.append(child)
        return found

    def meta(iri):
        return nodes[iri].get("meta") or {}

    def exact_matches(iri):
        return {bpv["val"] for bpv in meta(iri).get("basicPropertyValues", []) if bpv["pred"] == EXACT_MATCH}

    def names(iri):
        return {
            name.lower() for name in [nodes[iri].get("lbl"), *(s["val"] for s in meta(iri).get("synonyms", []))] if name
        }

    non_human, human = descendants(NON_HUMAN_ANIMAL_DISEASE), descendants(HUMAN_DISEASE)
    with_exact = {iri for iri in non_human if exact_matches(iri)}
    targets = set().union(*(exact_matches(iri) for iri in with_exact))
    other_targets = set().union(*(exact_matches(iri) for iri in nodes.keys() - non_human))
    human_names = set().union(*(names(iri) for iri in human))
    shared = sorted((iri, name) for iri in non_human for name in names(iri) & human_names)

    counts = {
        "mondo_release": (graph.get("meta") or {}).get("version"),
        "non_human_animal_disease_terms": len(non_human),
        "also_under_human_disease": len(non_human & human),
        "without_exact_match": len(non_human - with_exact),
        "with_exact_match": len(with_exact),
        "exact_match_targets_by_namespace": dict(collections.Counter(map(iri_namespace, targets)).most_common()),
        "exact_match_targets_also_claimed_by_another_mondo_term": len(targets & other_targets),
        "xrefs_by_namespace": dict(
            collections.Counter(
                xref["val"].split(":", 1)[0] for iri in non_human for xref in meta(iri).get("xrefs", [])
            ).most_common()
        ),
        "names_shared_with_a_human_disease_term": len(shared),
        "terms_sharing_a_name": len({iri for iri, _ in shared}),
        "shared_names": [f"MONDO:{iri.removeprefix(MONDO_IRI_PREFIX)}\t{name}" for iri, name in shared],
    }
    with open(args.out, "w", encoding="utf8") as outf:
        json.dump(counts, outf, indent=2)
        outf.write("\n")
    print(json.dumps({k: v for k, v in counts.items() if k != "shared_names"}, indent=2))


if __name__ == "__main__":
    main()
