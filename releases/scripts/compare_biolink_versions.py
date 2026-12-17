#!/usr/bin/env python3
"""Show what moving ``config.yaml: biolink_version`` from one Biolink Model release to another changes for Babel.

``write_compendium()`` keeps only the prefixes a clique's Biolink class registers in ``id_prefixes``, and the order of
that list decides each clique's preferred identifier. So before a bump, check every class for a prefix that was
removed (Babel would silently drop those CURIEs: v4.4.5 renamed ``orphanet`` to ``ORDO``), for a reordering (preferred
identifiers would change), and for the prefix map's expansions of the prefixes in ``src/prefixes.py``::

    uv run python releases/scripts/compare_biolink_versions.py v4.5.0 v4.6.0

A prefix added to a class changes nothing unless Babel writes that prefix, so additions are listed without comment.

``--icrdf`` also replays the one place a build reads the prefix map, ``InformationContentFactory``: it turns each IRI
in ``icRDF.tsv`` into a CURIE with each version's map and then ``config.yaml: ubergraph_iri_stem_to_prefix_map``, and
reports the IRIs whose CURIE differs. It then counts the IRIs that NEW still can't turn into a CURIE, by IRI stem (an
OBO PURL's stem includes its ontology, ``.../obo/COB_``); those terms get no information content. For that count
alone, pass the same version twice.

Both sides read ``project/prefixmap/biolink-model-prefix-map.json``, the file ``get_biolink_prefix_map()`` reads; pass
``--old-prefix-map-file biolink_model_prefix_map.json`` to compare against the underscored copy that Babel read on
v4.4.3 and earlier; v4.5.0 deleted it.
"""

import argparse
import collections
import json
import urllib.request

import curies
import yaml

import src.prefixes
from src.util import get_biolink_model_toolkit

PREFIX_MAP_URL = "https://raw.githubusercontent.com/biolink/biolink-model/{version}/project/prefixmap/{filename}"
PREFIX_MAP_FILE = "biolink-model-prefix-map.json"


def babel_prefixes() -> set[str]:
    return {v for k, v in vars(src.prefixes).items() if k.isupper() and isinstance(v, str)}


def id_prefixes_by_class(version: str) -> dict[str, list[str]]:
    toolkit = get_biolink_model_toolkit(version)
    return {c: list(toolkit.get_element(c).id_prefixes or []) for c in toolkit.get_all_classes()}


def fetch_prefix_map(version: str, filename: str) -> dict[str, str]:
    with urllib.request.urlopen(PREFIX_MAP_URL.format(version=version, filename=filename)) as response:
        return json.load(response)


def compare_classes(old: str, new: str, babel: set[str]) -> None:
    before, after = id_prefixes_by_class(old), id_prefixes_by_class(new)
    print(f"## id_prefixes, {old} -> {new}\n")
    print(f"Classes removed: {sorted(set(before) - set(after))}")
    print(f"Classes added: {sorted(set(after) - set(before))}\n")
    for cls in sorted(set(before) & set(after)):
        a, b = before[cls], after[cls]
        if a == b:
            continue
        removed = [p for p in a if p not in b]
        added = [p for p in b if p not in a]
        reordered = [p for p in a if p in b] != [p for p in b if p in a]
        print(f"- {cls}: removed {removed}, added {added}{', REORDERED' if reordered else ''}")
        if babel_removed := [p for p in removed if p in babel]:
            print(f"    REMOVES PREFIXES BABEL WRITES: {babel_removed}")
        if reordered:
            print(f"    before: {a}\n    after:  {b}")


def compare_prefix_maps(old_map: dict, new_map: dict, babel: set[str]) -> None:
    print("\n## Prefix map, for the prefixes in src/prefixes.py\n")
    for prefix in sorted(babel):
        if old_map.get(prefix) != new_map.get(prefix):
            print(f"- {prefix}: {old_map.get(prefix)} -> {new_map.get(prefix)}")
    print(f"\nPrefixes removed: {sorted(set(old_map) - set(new_map))}")
    print(f"Prefixes added: {sorted(set(new_map) - set(old_map))}")


def compare_icrdf(icrdf: str, old_map: dict, new_map: dict, new_label: str) -> None:
    fallback = curies.Converter.from_reverse_prefix_map(
        yaml.safe_load(open("config.yaml"))["ubergraph_iri_stem_to_prefix_map"]
    )
    old = curies.Converter.from_prefix_map(old_map, strict=False)
    new = curies.Converter.from_prefix_map(new_map, strict=False)
    changes, examples, unmapped = collections.Counter(), {}, collections.Counter()
    with open(icrdf) as rows:
        for row in rows:
            iri = row.split("\t", 1)[0]
            a = old.compress(iri) or fallback.compress(iri)
            b = new.compress(iri) or fallback.compress(iri)
            if b is None:
                unmapped[iri_stem(iri)] += 1
            if a != b:
                key = (a.split(":")[0] if a else None, b.split(":")[0] if b else None)
                changes[key] += 1
                examples.setdefault(key, (iri, a, b))
    print(f"\n## icRDF IRIs whose CURIE changes: {sum(changes.values())}\n")
    for (a, b), count in changes.most_common():
        print(f"- {count}: {a} -> {b}, e.g. {examples[(a, b)]}")
    print(f"\n## icRDF IRIs {new_label} turns into no CURIE: {sum(unmapped.values())}\n")
    for stem, count in unmapped.most_common(25):
        print(f"- {count}: {stem}")


def iri_stem(iri: str) -> str:
    """The part of an IRI before its local id: through the first ``#``, else the last ``/`` or ``=``, but for an OBO
    PURL without a ``#`` through its ``_`` (``http://purl.obolibrary.org/obo/COB_``)."""
    if "#" in iri:
        return iri[: iri.index("#") + 1]
    last = iri.rsplit("/", 1)[1]
    if "/obo/" in iri and "_" in last:
        return iri[: len(iri) - len(last) + last.index("_") + 1]
    return iri[: max(iri.rfind("/"), iri.rfind("=")) + 1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("old", help="the Biolink release tag (v4.5.0) or commit SHA Babel uses now")
    parser.add_argument("new", help="the one to move to (v4.6.0)")
    parser.add_argument("--icrdf", help="path to icRDF.tsv (babel_downloads/icRDF.tsv) to replay")
    parser.add_argument("--old-prefix-map-file", default=PREFIX_MAP_FILE, help="prefix map file name for OLD")
    args = parser.parse_args()

    babel = babel_prefixes()
    compare_classes(args.old, args.new, babel)
    old_map = fetch_prefix_map(args.old, args.old_prefix_map_file)
    new_map = fetch_prefix_map(args.new, PREFIX_MAP_FILE)
    compare_prefix_maps(old_map, new_map, babel)
    if args.icrdf:
        compare_icrdf(args.icrdf, old_map, new_map, args.new)


if __name__ == "__main__":
    main()
