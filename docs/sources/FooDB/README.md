# FooDB foods

FooDB ([foodb.ca](https://foodb.ca)) is one of the food pipeline's three sources; the pipeline as a
whole is described in [`FOODON/README.md`](../FOODON/README.md). This page covers only how FooDB
is read (`src/datahandlers/foodb.py`).

## What is read

FooDB publishes its data as one CSV archive, `foodb_2020_04_07_csv.tar.gz`, which despite its name
is an uncompressed tar of about 30 CSVs. The pipeline reads one, `Food.csv`: 992 foods, each
written as `foodb.food:<public_id>` (`foodb.food:FOOD00001`), the prefix the Biolink Model registers
for `biolink:Food`, and labelled with its `name` column.

`name_scientific` is not written as a synonym. It names the source organism
("*Angelica keiskei*" for FOOD00001 "Angelica"), which is the taxon pipeline's to resolve, and as a
food synonym it would make Name Resolver answer a species name with a food.

FooDB's compounds (`foodb.compound`) are not ingested here; a food is not a compound.

## Why it is mirrored

FooDB's download server refuses scripted requests, so the build downloads `Food.csv` from a copy in
the public download directory on stars.renci.org (`config.yaml: food.foodb_food_csv_url`). FooDB has
not released since 2020, so the copy cannot go stale; if FooDB ever does release again, download the
new archive in a browser, upload its `Food.csv` beside the old one, and point the URL at it.

## Mappings

FooDB foods map to nothing Babel ingests: their only identifiers are NCBI Taxon, ITIS and
Wikipedia. Their edges into the other food sources are the curated FooDB → FoodOn exact matches in
ArtisanalConcords (`FOODB_FOODON`, 1,121 pairs), which joined 685 of the 992 foods to a FoodOn
class; the other 307 are singletons. The source-impact report is
[`impact-report.md`](impact-report.md).
