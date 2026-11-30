"""Count the shapes of the HMDB metabolite fields that src/datahandlers/hmdb.py writes to TSV.

Streams hmdb_metabolites.xml the same way the handler does (xmltodict, item_depth=2) and counts,
for <name>, each <synonym> and <smiles>: how often the value is missing or empty, and how often it
contains a tab, newline or carriage return, or has leading/trailing whitespace. It also counts the
element names directly under <hmdb>, since the handler assumes they are all <metabolite>.

    uv run python docs/sources/HMDB/analyze_metabolite_fields.py \
        babel_downloads/HMDB/hmdb_metabolites.xml > docs/sources/HMDB/metabolite_field_counts.json
"""

import json
import sys
from collections import Counter, defaultdict

import xmltodict

root_children = Counter()
counts = defaultdict(Counter)
examples = defaultdict(list)


def check(field, accession, value):
    c = counts[field]
    c["values"] += 1
    if value is None or value == "":
        c["empty"] += 1
        return
    for name, test in [
        ("tab", "\t" in value),
        ("newline", "\n" in value),
        ("carriage_return", "\r" in value),
        ("leading_or_trailing_whitespace", value != value.strip()),
    ]:
        if test:
            c[name] += 1
            if len(examples[f"{field}.{name}"]) < 5:
                examples[f"{field}.{name}"].append([accession, value])


def visit(path, item):
    root_children[path[-1][0]] += 1
    if path[-1][0] != "metabolite":
        return True
    accession = item["accession"]
    check("name", accession, item.get("name"))
    syns = item.get("synonyms")
    if syns is not None and "synonym" in syns:
        syn_list = syns["synonym"] if isinstance(syns["synonym"], list) else [syns["synonym"]]
        for s in syn_list:
            check("synonym", accession, s)
    if "smiles" in item:
        check("smiles", accession, item["smiles"])
    else:
        counts["smiles"]["missing_element"] += 1
    return True


with open(sys.argv[1], "rb") as f:
    xmltodict.parse(f, item_depth=2, item_callback=visit)

json.dump(
    {"root_children": root_children, "counts": counts, "examples": examples},
    sys.stdout,
    indent=2,
    sort_keys=True,
)
print()
