#!/usr/bin/env python
"""Show which EFO classes Babel types biolink:ClinicalFinding, and replay that typing over a finished build.

``diseasephenotype.EFO_ID_ROOTS`` types the EFO classes under EFO:0001444 "measurement" ClinicalFinding. This
writes two files:

``measurement_branches.csv``
    For each class directly under "measurement" (a *branch*), how many ClinicalFinding classes are under it, and
    up to five of them with their EFO labels and definitions, spread evenly across the branch in CURIE order. A
    class under several branches is counted in each. Needs only ``efo.owl``. This is the file to read to judge
    whether these classes are clinical findings at all.

``kept_phenotypic_feature.tsv`` (only with ``--duckdb-dir``)
    Every clique in the build's Disease or PhenotypicFeature compendium that holds a ClinicalFinding class but
    that ``classify_disease_clique()`` doesn't type ClinicalFinding, with the reason and every member. The script
    also prints how many cliques change type.

The replay takes clique membership from the build's ``compendium.duckdb`` files and each member's declared type
from its ``Identifier.parquet`` (the build's ids files), except for EFO, whose types come from running
``write_efo_ids()`` on the given ``efo.owl``. Typing doesn't change which identifiers glom() puts together, so
the cliques are the build's own; but a build made before EFO_ID_ROOTS walked the disease roots has none of
EFO's disease classes, and only identifiers the build wrote are seen (write_compendium() had already dropped any
it couldn't write as PhenotypicFeature).

Usage:
    uv run python docs/sources/EFO/measurement/scripts/replay_clinical_finding.py babel_downloads/EFO/efo.owl \\
        [--duckdb-dir <build>/duckdb]

``<build>/duckdb`` holds ``Identifier.parquet`` and ``duckdbs/filename=<Type>/compendium.duckdb``.
"""

import argparse
import csv
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[5]))

from src.babel_utils import get_prefixes, read_identifier_file  # noqa: E402
from src.categories import CLINICAL_FINDING, DISEASE, PHENOTYPIC_FEATURE  # noqa: E402
from src.createcompendia import diseasephenotype  # noqa: E402

OUTPUT_DIR = Path(__file__).resolve().parents[1]
OWL = "{http://www.w3.org/2002/07/owl#}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RDFS = "{http://www.w3.org/2000/01/rdf-schema#}"
DEFINITION = "{http://purl.obolibrary.org/obo/}IAO_0000115"
MEASUREMENT_IRI = "http://www.ebi.ac.uk/efo/EFO_0001444"
EXAMPLES_PER_BRANCH = 5
COMPENDIA = ["Disease", "PhenotypicFeature"]
TRUSTED_PREFIXES = ["MONDO", "HP", "MP"]


def curie_of(iri):
    """``http://www.ebi.ac.uk/efo/EFO_0001444`` -> ``EFO:0001444``; likewise for OBO PURLs."""
    return iri.rsplit("/", 1)[-1].replace("_", ":", 1)


def read_owl(owl_path):
    """Return ({class IRI: named superclass IRIs}, {IRI: label}, {IRI: definition}) from efo.owl (RDF/XML)."""
    parents, labels, definitions = defaultdict(set), {}, {}
    for _, element in ET.iterparse(owl_path):
        if element.tag != OWL + "Class":
            continue
        iri = element.get(RDF + "about")
        if iri:
            parents[iri].update(s.get(RDF + "resource") for s in element.findall(RDFS + "subClassOf"))
            parents[iri].discard(None)
            if (label := element.find(RDFS + "label")) is not None:
                labels[iri] = label.text
            if (definition := element.find(DEFINITION)) is not None:
                definitions[iri] = " ".join((definition.text or "").split())
        element.clear()
    return parents, labels, definitions


def descendants(root, children):
    """Every class under ``root``, the root included."""
    found, stack = {root}, [root]
    while stack:
        for child in children[stack.pop()]:
            if child not in found:
                found.add(child)
                stack.append(child)
    return found


def efo_types(owl_path):
    """{EFO CURIE: Biolink type}, as write_efo_ids() writes ids/EFO."""
    with tempfile.TemporaryDirectory() as tmp:
        ids = Path(tmp) / "EFO"
        diseasephenotype.write_efo_ids(str(owl_path), str(ids))
        return read_identifier_file(ids)[1]


def spread(items, n):
    """Up to ``n`` of ``items``, evenly spaced from first to last."""
    if len(items) <= n:
        return list(items)
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)]


def write_branches(parents, labels, definitions, clinical_findings, outfile):
    """Write measurement_branches.csv; return its branches as (count, branch IRI), largest first."""
    children = defaultdict(set)
    for child, supers in parents.items():
        for superclass in supers:
            children[superclass].add(child)
    branches = []
    for branch in children[MEASUREMENT_IRI]:
        members = sorted(
            (curie_of(iri) for iri in descendants(branch, children) if curie_of(iri) in clinical_findings),
            key=lambda curie: (len(curie), curie),
        )
        if members:
            branches.append((len(members), branch, members))
    branches.sort(key=lambda b: (-b[0], curie_of(b[1])))
    iri_of = {curie_of(iri): iri for iri in labels}
    with open(outfile, "w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["branch", "branch_label", "branch_classes", "example", "example_label", "example_definition"])
        for count, branch, members in branches:
            for example in spread(members, EXAMPLES_PER_BRANCH):
                iri = iri_of.get(example)
                writer.writerow(
                    [curie_of(branch), labels.get(branch, ""), count, example, labels.get(iri, ""),
                     definitions.get(iri, "")]
                )  # fmt: skip
    return branches


def read_cliques(duckdb_dir, clinical_findings):
    """{clique leader: (compendium, preferred name, {member: label})} for every clique holding a ClinicalFinding."""
    cliques = {}
    for compendium in COMPENDIA:
        path = Path(duckdb_dir) / "duckdbs" / f"filename={compendium}" / "compendium.duckdb"
        with duckdb.connect(str(path), read_only=True) as db:
            db.execute("CREATE TEMP TABLE cf (curie VARCHAR)")
            db.executemany("INSERT INTO cf VALUES (?)", [[c] for c in clinical_findings])
            rows = db.sql(
                """SELECT e.clique_leader, c.preferred_name, e.curie, n.label
                   FROM Edge e JOIN Clique c USING (clique_leader) LEFT JOIN Node n USING (curie)
                   WHERE e.clique_leader IN (SELECT clique_leader FROM Edge JOIN cf USING (curie))"""
            ).fetchall()
        for leader, preferred_name, curie, label in rows:
            cliques.setdefault(leader, (compendium, preferred_name, {}))[2][curie] = label or ""
    return cliques


def read_types(duckdb_dir, curies, efo):
    """{CURIE: declared type} for ``curies``: EFO's from ``efo``, the rest from the build's disease ids files."""
    with duckdb.connect() as db:
        db.execute("CREATE TEMP TABLE wanted (curie VARCHAR)")
        db.executemany("INSERT INTO wanted VALUES (?)", [[c] for c in curies if not c.startswith("EFO:")])
        rows = db.sql(
            f"""SELECT curie, biolink_type FROM '{Path(duckdb_dir) / "Identifier.parquet"}' JOIN wanted USING (curie)
                WHERE filename LIKE '%/intermediate/disease/ids/%' AND biolink_type IS NOT NULL"""
        ).fetchall()
    types = dict(rows)
    types.update({c: t for c, t in efo.items() if c in curies})
    return types


def reason(members, types, after, registered):
    """Why classify_disease_clique() didn't type this clique ClinicalFinding."""
    prefixes = get_prefixes(members)
    trusted = next((p for p in TRUSTED_PREFIXES if p in prefixes and prefixes[p][0] in types), None)
    if trusted:
        return f"{trusted}-led"
    if after == DISEASE:
        return "Disease vote"
    counts = Counter(types[m] for m in members if m in types)
    if counts[CLINICAL_FINDING] < counts[PHENOTYPIC_FEATURE]:
        return "outvoted by PhenotypicFeature members"
    return "unregistered for ClinicalFinding: " + ", ".join(sorted(set(prefixes) - registered))


def replay(duckdb_dir, efo, clinical_findings, outfile):
    registered = diseasephenotype.clinical_finding_prefixes()
    cliques = read_cliques(duckdb_dir, clinical_findings)
    types = read_types(duckdb_dir, {m for _, _, members in cliques.values() for m in members}, efo)
    before_types = {c: PHENOTYPIC_FEATURE if t == CLINICAL_FINDING else t for c, t in types.items()}
    transitions, reasons, rows = Counter(), Counter(), []
    blocking, shared_prefixes = Counter(), Counter()
    for leader, (compendium, preferred_name, members) in sorted(cliques.items()):
        ids = frozenset(members)
        before = diseasephenotype.classify_disease_clique(ids, before_types)
        after = diseasephenotype.classify_disease_clique(ids, types)
        transitions[(compendium, before, after)] += 1
        if after == CLINICAL_FINDING:
            if len(ids) > 1:
                shared_prefixes.update(p for p in get_prefixes(ids) if p != "EFO")
            continue
        why = reason(ids, types, after, registered)
        reasons[why.split(":")[0]] += 1
        if why.startswith("unregistered"):
            blocking.update(m.split(":")[0] for m in ids if m.split(":")[0] not in registered)
        cf_members = sorted(m for m in ids if types.get(m) == CLINICAL_FINDING)
        others = sorted(ids - set(cf_members))
        rows.append(
            [leader, preferred_name, before, after, why,
             "; ".join(f'{m} "{members[m]}"' for m in cf_members),
             "; ".join(f'{m} "{members[m]}" [{types.get(m, "untyped")}]' for m in others)]
        )  # fmt: skip
    # Written by hand rather than with csv.writer, which would quote every field holding a label's double quotes.
    header = ["clique_leader", "preferred_name", "type_before", "type_after", "reason", "clinical_finding_members",
              "other_members"]  # fmt: skip
    with open(outfile, "w") as out:
        for row in [header, *rows]:
            out.write("\t".join(" ".join(str(field).split()) for field in row) + "\n")
    print(f"Cliques holding a ClinicalFinding class: {len(cliques):,}")
    print(f"  of them single-identifier: {sum(1 for _, _, m in cliques.values() if len(m) == 1):,}")
    for (compendium, before, after), count in sorted(transitions.items()):
        print(f"  {compendium}: {before} -> {after}: {count:,}")
    print(
        f"  ClinicalFinding cliques holding more than one identifier, by the other prefixes in them: {dict(shared_prefixes)}"
    )
    print(f"Kept off ClinicalFinding: {len(rows):,} cliques, listed in {outfile.name}. By reason:")
    for why, count in reasons.most_common():
        print(f"  {why}: {count:,}")
    print(f"  their members Biolink doesn't register for ClinicalFinding, by prefix: {dict(blocking.most_common())}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("owl", type=Path, help="efo.owl")
    parser.add_argument("--duckdb-dir", type=Path, help="a build's duckdb/ directory, to replay the typing over")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR, help=f"default {OUTPUT_DIR}")
    args = parser.parse_args()

    efo = efo_types(args.owl)
    clinical_findings = {c for c, t in efo.items() if t == CLINICAL_FINDING}
    print(f"EFO classes typed ClinicalFinding: {len(clinical_findings):,}")
    parents, labels, definitions = read_owl(args.owl)
    branches = write_branches(
        parents, labels, definitions, clinical_findings, args.output_dir / "measurement_branches.csv"
    )
    print(f"Branches under measurement holding them: {len(branches):,}; largest:")
    for count, branch, _ in branches[:10]:
        print(f"  {curie_of(branch)} {labels.get(branch, '')!r}: {count:,}")
    if args.duckdb_dir:
        replay(args.duckdb_dir, efo, clinical_findings, args.output_dir / "kept_phenotypic_feature.tsv")


if __name__ == "__main__":
    main()
