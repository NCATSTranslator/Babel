#!/usr/bin/env python
"""Count how many LOINC codes have a UMLS CUI, and where a finished build put those CUIs.

UMLS includes LOINC as ``SAB=LNC``, with the LOINC code in MRCONSO.RRF's CODE column, so MRCONSO.RRF maps codes to
CUIs. A LOINC code ingested without that mapping repeats a concept Babel already ships as a UMLS CUI. For each LOINC
CLASSTYPE, this reports:

  1. its codes, how many have a CUI and how many have exactly one, how many are named "Deprecated ...", and how many
     carry a third party's copyright notice (LOINC's license has extra conditions for those);
  2. the compendium and Biolink type of those CUIs in the build, and how many are in no compendium;
  3. the largest classes (LOINC's CLASS column) of the Clinical codes, the ones ``src/datahandlers/loinc.py`` ingests.

Run from the repo root. ``loinc.csv`` is the file ``uv run snakemake -c1 babel_downloads/LOINC/loinc.csv`` downloads,
in either format loinc.py reads; ``<build>/duckdb`` is a build's DuckDB export directory, of which only
``parquet/*/Edge.parquet`` is read::

    uv run python docs/sources/LOINC/umls-overlap/scripts/count_umls_overlap.py \\
        babel_downloads/LOINC/loinc.csv babel_downloads/UMLS/MRCONSO.RRF <build>/duckdb \\
        > docs/sources/LOINC/umls-overlap/umls_overlap.txt
"""

import argparse
import csv
import re
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

from src.datahandlers.loinc import (
    _CLINICAL_CLASSTYPE,
    _TUVA_CLASSTYPE_INDEX,
    _TUVA_LOINC_NUM_INDEX,
    _TUVA_LONG_NAME_INDEX,
    _loinc_has_header,
)

CLASSTYPE_NAMES = {"1": "Laboratory", "2": "Clinical", "3": "Claims attachments", "4": "Surveys"}

# Columns of the headerless mirror that loinc.py has no use for.
TUVA_CLASS_INDEX = 9
TUVA_EXTERNAL_COPYRIGHT_INDEX = 16

# A LOINC code proper. LNC also covers LOINC's parts (LP...), answers (LA...) and answer lists (LL...).
LOINC_CODE = re.compile(r"\d+-\d")

TOP_CLASSES = 10  # How many of the Clinical codes' classes to list.


def read_loinc(loinc_csv):
    """Return ``{code: (classtype, class, long common name, external copyright notice)}``."""
    with open(loinc_csv, newline="", encoding="utf-8-sig") as inf:
        if _loinc_has_header(loinc_csv):
            return {
                r["LOINC_NUM"]: (r["CLASSTYPE"], r["CLASS"], r["LONG_COMMON_NAME"], r["EXTERNAL_COPYRIGHT_NOTICE"])
                for r in csv.DictReader(inf)
            }
        columns = (_TUVA_CLASSTYPE_INDEX, TUVA_CLASS_INDEX, _TUVA_LONG_NAME_INDEX, TUVA_EXTERNAL_COPYRIGHT_INDEX)
        return {r[_TUVA_LOINC_NUM_INDEX]: tuple(r[i] for i in columns) for r in csv.reader(inf)}


def read_cuis(mrconso):
    """Return ``{LOINC code: {UMLS CURIE, ...}}`` from MRCONSO.RRF's SAB=LNC rows."""
    cuis = defaultdict(set)
    with open(mrconso, encoding="utf-8") as inf:
        for line in inf:
            fields = line.split("|")
            if fields[11] == "LNC" and LOINC_CODE.fullmatch(fields[13]):
                cuis[fields[13]].add(f"UMLS:{fields[0]}")
    return cuis


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("loinc_csv")
    parser.add_argument("mrconso")
    parser.add_argument("duckdb_dir", help="a build's duckdb/ directory")
    args = parser.parse_args()

    loinc = read_loinc(args.loinc_csv)
    cuis = read_cuis(args.mrconso)

    print("# 1. LOINC codes with a UMLS CUI (MRCONSO SAB=LNC), by CLASSTYPE")
    print("classtype\tcodes\twith a CUI\twith exactly one\tnamed Deprecated\tthird-party copyright")
    rows = []
    for classtype in sorted({fields[0] for fields in loinc.values()}):
        codes = [code for code, fields in loinc.items() if fields[0] == classtype]
        name = CLASSTYPE_NAMES.get(classtype, classtype)
        print(
            name,
            len(codes),
            sum(code in cuis for code in codes),
            sum(len(cuis.get(code, ())) == 1 for code in codes),
            sum(loinc[code][2].startswith("Deprecated") for code in codes),
            sum(bool(loinc[code][3].strip()) for code in codes),
            sep="\t",
        )
        rows += [(name, cui) for cui in sorted({cui for code in codes for cui in cuis.get(code, ())})]

    with duckdb.connect() as db:
        db.execute("CREATE TABLE loinc_cuis (classtype VARCHAR, curie VARCHAR)")
        columns = list(zip(*rows, strict=True))
        db.execute("INSERT INTO loinc_cuis SELECT unnest(?), unnest(?)", [list(columns[0]), list(columns[1])])
        edges = Path(args.duckdb_dir) / "parquet" / "*" / "Edge.parquet"
        placed = db.execute(
            """SELECT classtype, coalesce(regexp_extract(e.path, 'filename=([^/]+)', 1), '(none)') AS compendium,
                      coalesce(biolink_type, '') AS biolink_type, count(DISTINCT l.curie) AS n
               FROM loinc_cuis l LEFT JOIN
                    (SELECT * FROM read_parquet(?, hive_partitioning=false, union_by_name=true, filename='path')
                     WHERE curie_prefix = 'UMLS') e USING (curie)
               GROUP BY ALL ORDER BY classtype, n DESC, compendium""",
            [str(edges)],
        ).fetchall()
    print("\n# 2. Where the build put those CUIs")
    print("classtype\tcompendium\tBiolink type\tCUIs")
    for row in placed:
        print(*row, sep="\t")

    print(f"\n# 3. The {TOP_CLASSES} largest classes of the Clinical codes")
    print("class\tcodes")
    clinical = Counter(fields[1] for fields in loinc.values() if fields[0] == _CLINICAL_CLASSTYPE)
    for loinc_class, count in sorted(clinical.items(), key=lambda item: (-item[1], item[0]))[:TOP_CLASSES]:
        print(loinc_class, count, sep="\t")


if __name__ == "__main__":
    main()
