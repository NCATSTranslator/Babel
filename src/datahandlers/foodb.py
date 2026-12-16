"""FooDB foods: the food pipeline's ``foodb.food`` ids and labels.

FooDB (https://foodb.ca) publishes its data as one CSV archive, ``foodb_2020_04_07_csv.tar.gz`` (despite its
name an uncompressed tar of ~30 CSVs). Its download server refuses scripted requests, so the one file the food
pipeline reads, ``Food.csv``, is mirrored on stars.renci.org and downloaded from there
(config.yaml: food.foodb_food_csv_url). FooDB has not released since 2020, so the mirror does not go stale.

Each row of Food.csv is one food, identified by its ``public_id`` (``FOOD00001``); Babel writes it as
``foodb.food:FOOD00001``, the prefix the Biolink Model registers for biolink:Food. Its label is the ``name``
column. ``name_scientific`` is not written as a synonym: it names the source organism ("Angelica keiskei"),
which is the taxon pipeline's to resolve, not the food's.
"""

import csv
import os

from src.babel_utils import pull_via_urllib
from src.categories import FOOD
from src.metadata.provenance import write_download_metadata
from src.prefixes import FOODB_FOOD
from src.util import get_logger

logger = get_logger(__name__)

# The Food.csv columns this module reads.
PUBLIC_ID_COLUMN = "public_id"
NAME_COLUMN = "name"


def pull_foodb_food_csv(url, outfile, metadata_yaml):
    """Download FooDB's Food.csv from its mirror (config.yaml: food.foodb_food_csv_url) to ``outfile``, which must
    be ``Food.csv`` in ``babel_downloads/foodb.food/``, where pull_via_urllib() puts it."""
    base, filename = url.rsplit("/", 1)
    downloaded = pull_via_urllib(base + "/", filename, decompress=False, subpath=FOODB_FOOD)
    if not os.path.samefile(downloaded, outfile):
        raise ValueError(f"pull_via_urllib wrote {downloaded}, but the rule expects {outfile}")
    write_download_metadata(
        metadata_yaml,
        name="FooDB foods",
        url=url,
        description="Food.csv from FooDB's 2020-04-07 CSV archive (https://foodb.ca/downloads), mirrored because "
        "FooDB refuses scripted downloads.",
    )


def read_foodb_foods(food_csv):
    """Return {``foodb.food`` CURIE -> name} from FooDB's Food.csv.

    Raises ValueError if a column this module reads is missing, or a row has no public_id or name: either means
    the file is not the Food.csv this was written against.
    """
    foods = {}
    with open(food_csv, encoding="utf-8", newline="") as inf:
        reader = csv.DictReader(inf)
        missing = [c for c in (PUBLIC_ID_COLUMN, NAME_COLUMN) if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{food_csv} lacks column(s) {missing}")
        for line_number, row in enumerate(reader, start=2):
            public_id = (row[PUBLIC_ID_COLUMN] or "").strip()
            name = (row[NAME_COLUMN] or "").strip()
            if not public_id or not name:
                raise ValueError(f"{food_csv} line {line_number} has no {PUBLIC_ID_COLUMN} or {NAME_COLUMN}: {row}")
            curie = f"{FOODB_FOOD}:{public_id}"
            if curie in foods:
                raise ValueError(f"{food_csv} line {line_number} repeats {curie}")
            foods[curie] = name
    return foods


def write_foodb_files(food_csv, ids_file, labels_file):
    """Write the food pipeline's ``ids/foodb.food`` (every food typed biolink:Food) and FooDB's food labels."""
    foods = read_foodb_foods(food_csv)
    with open(ids_file, "w") as ids, open(labels_file, "w") as labels:
        for curie in sorted(foods):
            ids.write(f"{curie}\t{FOOD}\n")
            labels.write(f"{curie}\t{foods[curie]}\n")
    logger.info("FooDB: %d foods", len(foods))
