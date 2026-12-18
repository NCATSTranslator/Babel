#!/usr/bin/env python
"""Measure the EFO_label concord: what it links, and how often EFO's own xrefs agree.

build_efo_label_concord() links each EFO disease class that no other concord places to the one identifier with the
same label in the first vocabulary of ``config.yaml: disease_efo_label_match_prefixes`` that has exactly one. Only
27 EFO disease classes are placed by another concord, too few for the held-out precision check the GARD report uses
(docs/sources/GARD/label-matches/). EFO's hasDbXref annotations are the check instead. Babel doesn't concord them
for disease classes, because some name a broader or related concept, but most name the same disease. So for each
row, this asks whether the clique the label match joins holds one of the class's xref targets:

- ``agrees``: it does.
- ``disagrees``: the class has xrefs in the build, but all of them are in other cliques.
- ``no xref in the build``: none of the class's xrefs is in a Disease or PhenotypicFeature clique.
- ``target in no compendium``: the target itself isn't written to either compendium, so its clique can't be read
  from them. These are DOID terms in HP-led cliques: Biolink doesn't register DOID for PhenotypicFeature.

``agrees`` can't show that the clique itself is right: where another source has already merged two concepts, the
target and the xref are both in the merged clique. So for each row whose clique has a different name from the class,
``link`` gives the shortest chain of concord rows from the target to the clique's preferred identifier. One step is a
source's own mapping between the two. Several steps are where a wrong merge can hide, so those rows are counted, to be
read through. A match that the review found wrong goes in ``input_data/efo_label_badxrefs.txt``, which keeps it out of
the concord. Those are still listed, as ``held back``, and one that no longer matches anything is printed.

Every EFO class here is typed Disease, so joining one adds a Disease vote to a clique that has no MONDO, HP or MP term
to decide its type, and can move it from PhenotypicFeature to Disease. The script replays the clique building without
EFO_label, types each joined clique with and without its EFO classes (``type_before`` and ``type_after``), and lists
the ones that change.

It also counts the joined cliques that EFO leads, so whose preferred identifier the join changed, and the rows whose
label is still the preferred name of more than one clique.

It runs the production build_efo_label_concord() over a finished build's ``intermediate/disease``, so the rows are the
ones the build would write, and writes ``label-matches.csv`` (one row per link) beside the README.

Usage:
    uv run python docs/sources/EFO/label-matches/scripts/efo_label_match_report.py \\
        --intermediate-dir babel_outputs/intermediate --download-dir babel_downloads \\
        --compendia-dir babel_outputs/compendia > docs/sources/EFO/label-matches/efo_label_match_report.txt
"""

import argparse
import csv
import json
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict, deque
from pathlib import Path

from src.babel_utils import read_badxrefs
from src.createcompendia import diseasephenotype
from src.datahandlers.gard import normalize_gard_curie
from src.datahandlers.orphanet import normalize_orphanet_curie
from src.model.intermediates import read_concords
from src.util import get_config, get_repo_root

BAD_MATCHES = get_repo_root() / "input_data" / "efo_label_badxrefs.txt"
OUTPUT_DIR = Path(__file__).resolve().parents[1]
OWL = "{http://www.w3.org/2002/07/owl#}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
XREF = "{http://www.geneontology.org/formats/oboInOwl#}hasDbXref"
EFO_IRI = "http://www.ebi.ac.uk/efo/EFO_"

# EFO's spellings of the prefixes Babel's disease compendia use, upper-cased, to Babel's.
XREF_PREFIXES = {
    "MONDO": "MONDO",
    "DOID": "DOID",
    "ORPHANET": "ORDO",
    "MESH": "MESH",
    "MSH": "MESH",
    "NCIT": "NCIT",
    "UMLS": "UMLS",
    "UMLS_CUI": "UMLS",
    "OMIM": "OMIM",
    "GARD": "GARD",
    "HP": "HP",
    "SCTID": "SNOMEDCT",
    "SNOMEDCT": "SNOMEDCT",
    "MEDDRA": "MEDDRA",
}


def efo_xrefs(owl_path, classes):
    """{EFO CURIE: xref CURIEs in Babel's spelling} for ``classes``, read from efo.owl's hasDbXref annotations."""
    xrefs = defaultdict(set)
    for _, element in ET.iterparse(owl_path):
        if element.tag != OWL + "Class":
            continue
        iri = element.get(RDF + "about") or ""
        curie = "EFO:" + iri.removeprefix(EFO_IRI) if iri.startswith(EFO_IRI) else None
        if curie in classes:
            for xref in element.findall(XREF):
                prefix, _, local = (xref.text or "").strip().partition(":")
                if local and prefix.upper() in XREF_PREFIXES:
                    babel = f"{XREF_PREFIXES[prefix.upper()]}:{local.strip()}"
                    # Babel respells these two vocabularies' local ids as well; each leaves other CURIEs alone.
                    xrefs[curie].add(normalize_orphanet_curie(normalize_gard_curie(babel)))
        element.clear()
    return xrefs


def clique_index(compendia_dir):
    """Read the build's Disease and PhenotypicFeature compendia.

    Returns ({CURIE: (clique leader, preferred name)}, {lower-cased preferred name: number of cliques}).
    """
    index, cliques_by_name = {}, Counter()
    for name in ("Disease.txt", "PhenotypicFeature.txt"):
        with open(Path(compendia_dir) / name) as inf:
            for line in inf:
                clique = json.loads(line)
                leader = clique["identifiers"][0]["i"]
                cliques_by_name[clique.get("preferred_name", "").lower()] += 1
                for identifier in clique["identifiers"]:
                    index[identifier["i"]] = (leader, clique.get("preferred_name", ""))
    return index, cliques_by_name


def clique_types(intermediate_dir, rows):
    """{target CURIE: (type of its clique without EFO_label, type once the EFO classes matched into it are added)}."""
    config = get_config()
    disease = intermediate_dir / "disease"
    dicts, types = diseasephenotype.compute_cliques_for_impact_report(
        [str(disease / "concords" / name) for name in config["disease_concords"] if name != "EFO_label"],
        [str(disease / "ids" / name) for name in config["disease_ids"]],
        mondoclose=str(disease / "concords" / diseasephenotype.MONDO_CLOSE_BASENAME),
        mesh_ownership=str(intermediate_dir / "umls" / "mesh_ownership.tsv"),
    )
    # Two targets can share a clique, so gather the EFO classes by clique (the set object glom() shares) first.
    joined = defaultdict(set)
    for efo, _, target in rows:
        joined[id(dicts[target])].add(efo)
    return {
        target: (
            diseasephenotype.classify_disease_clique(dicts[target], types),
            diseasephenotype.classify_disease_clique(dicts[target] | joined[id(dicts[target])], types),
        )
        for _, _, target in rows
    }


def concord_graph(concord_dir):
    """{CURIE: {neighbour: concord}} over every disease concord's rows, without the bad xrefs the build drops."""
    graph = defaultdict(dict)
    for name in get_config()["disease_concords"]:
        bad_xrefs = diseasephenotype.DEFAULT_BAD_XREFS.get(name)
        bad_pairs = read_badxrefs(bad_xrefs) if bad_xrefs else set()
        for subject, _, obj in read_concords(concord_dir / name):
            if (subject, obj) not in bad_pairs:
                graph[subject].setdefault(obj, name)
                graph[obj].setdefault(subject, name)
    return graph


def shortest_link(graph, start, end):
    """The shortest chain of concord rows from ``start`` to ``end``, as [CURIE, concord, CURIE, ...]; [] if none."""
    previous, queue = {start: None}, deque([start])
    while queue and end not in previous:
        curie = queue.popleft()
        for neighbour in graph[curie]:
            if neighbour not in previous:
                previous[neighbour] = curie
                queue.append(neighbour)
    if end not in previous:
        return []
    chain = [end]
    while (curie := previous[chain[0]]) is not None:
        chain[:0] = [curie, graph[curie][chain[0]]]
    return chain


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--intermediate-dir", type=Path, required=True, help="a build's intermediate/")
    parser.add_argument("--download-dir", type=Path, required=True, help="babel_downloads/")
    parser.add_argument("--compendia-dir", type=Path, required=True, help="the same build's compendia/")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR, help=f"default {OUTPUT_DIR}")
    args = parser.parse_args()

    config = get_config()
    disease = args.intermediate_dir / "disease"
    pool = config["disease_efo_label_match_prefixes"]
    others = [c for c in config["disease_concords"] if c not in ("EFO_label", "GARD_label")]
    bad_pairs = read_badxrefs(BAD_MATCHES)
    with tempfile.TemporaryDirectory() as tmp:
        # Run without the bad matches' file, so the ones it holds back are reported too.
        outfile, no_bad_matches = Path(tmp) / "EFO_label", Path(tmp) / "no_bad_matches"
        no_bad_matches.touch()
        diseasephenotype.build_efo_label_concord(
            str(disease / "ids" / "EFO"),
            str(args.download_dir / "EFO" / "labels"),
            [str(disease / "ids" / prefix) for prefix in pool],
            [str(args.download_dir / prefix / "labels") for prefix in pool],
            [str(disease / "concords" / concord) for concord in others],
            str(no_bad_matches),
            str(outfile),
            str(Path(tmp) / "metadata.yaml"),
        )
        matches = sorted(line.rstrip("\n").split("\t") for line in open(outfile))
    rows = [row for row in matches if (row[0], row[2]) not in bad_pairs]
    stale = bad_pairs - {(efo, target) for efo, _, target in matches}

    with open(disease / "ids" / "EFO") as inf:
        disease_classes = {
            f[0] for f in (line.rstrip("\n").split("\t") for line in inf) if f[1:2] == ["biolink:Disease"]
        }
    claimed = diseasephenotype.curies_named_in_concords([disease / "concords" / c for c in others], "EFO")
    with open(args.download_dir / "EFO" / "labels") as inf:
        labels = dict(line.rstrip("\n").partition("\t")[::2] for line in inf)
    xrefs = efo_xrefs(args.download_dir / "EFO" / "efo.owl", disease_classes)
    index, cliques_by_name = clique_index(args.compendia_dir)

    types = clique_types(args.intermediate_dir, rows)
    graph = concord_graph(disease / "concords")

    verdicts, by_vocabulary = Counter(), Counter()
    efo_led = still_shared = renamed = indirect = 0
    retyped = []
    with open(args.output_dir / "label-matches.csv", "w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(
            ["efo", "efo_label", "target", "target_clique", "target_clique_name", "verdict", "link"]
            + ["type_before", "type_after", "efo_xrefs"]
        )
        for efo, _, target in matches:
            leader, name = index.get(target, ("", ""))
            xref_leaders = {index[x][0] for x in xrefs[efo] if x in index}
            if not leader:
                verdict = "target in no compendium"
            elif leader in xref_leaders:
                verdict = "agrees"
            else:
                verdict = "disagrees" if xref_leaders else "no xref in the build"
            label = labels.get(efo, "")
            link = shortest_link(graph, target, leader) if leader and name.lower() != label.lower() else []
            before = after = ""
            if (efo, target) in bad_pairs:
                verdict = "held back"
            else:
                verdicts[verdict] += 1
                by_vocabulary[target.split(":")[0]] += 1
                efo_led += leader.startswith("EFO:")
                still_shared += bool(leader) and cliques_by_name[label.lower()] > 1
                renamed += bool(link)
                indirect += len(link) > 3
                before, after = types[target]
                if before != after:
                    retyped.append(f'{efo} "{label}" with {target}: {before} -> {after}')
            writer.writerow(
                [efo, label, target, leader, name, verdict, " ".join(link), before, after]
                + ["; ".join(sorted(xrefs[efo]))]
            )

    print(
        f"EFO disease classes: {len(disease_classes):,}; placed by another concord: {len(disease_classes & claimed):,}"
    )
    print(f"EFO_label rows: {len(rows):,}")
    print(f"  by target vocabulary: {dict(by_vocabulary.most_common())}")
    print(f"  checked against EFO's own xrefs: {dict(verdicts.most_common())}")
    print(
        f"  rows whose clique has a different name from the class: {renamed:,}, of them linked indirectly: {indirect:,}"
    )
    print(f"  joined cliques whose preferred identifier is the EFO class: {efo_led:,}")
    print(f"  rows whose label is still the preferred name of more than one clique: {still_shared:,}")
    print(f"  rows that change the type of the clique they join: {len(retyped):,}")
    for line in retyped:
        print(f"    {line}")
    print(f"Matches held back by {BAD_MATCHES.name}: {len(matches) - len(rows):,}")
    for efo, target in sorted(stale):
        print(f"  no longer a match, so remove it: {efo} {target}")
    print("Rows are in label-matches.csv.")


if __name__ == "__main__":
    main()
