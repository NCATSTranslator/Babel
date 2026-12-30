# GO coverage

How many of GO's terms a build ingested, and why the rest were left out.
[`go_coverage.json`](go_coverage.json) is the output of
[`scripts/labels_minus_ids.py`](scripts/labels_minus_ids.py) for the 2026jul22 intermediates,
against `babel_downloads/GO/labels` downloaded on 2026-11-18 and
`babel_downloads/common/ubergraph/deprecated` downloaded on 2026-12-22. The command is in the
script's docstring.

The finding: 38,263 GO terms are in an ids file (process 34,188, anatomy 4,075, none in both) and
the same number are in the compendia. Of the 13,723 left out, 13,704 are deprecated in UberGraph.
The other 19 are probably newer than the build, since the labels were downloaded four months after
it. For the same reason, 190 of the terms in an ids file are ones GO has deprecated since.

The deprecated terms come from their own file because `babel_downloads/GO/labels` leaves them out
([`docs/sources/UberGraph/README.md`](../../UberGraph/README.md)). They include the alternate IDs of
terms merged into another term, which never had a label: 3,646 of GO's 13,894 on 2026-12-22,
counted at UberGraph's SPARQL endpoint with

```sparql
prefix owl: <http://www.w3.org/2002/07/owl#>
prefix obo: <http://purl.obolibrary.org/obo/>
select (count(distinct ?term) as ?count) from <http://reasoner.renci.org/ontology> where {
  ?term owl:deprecated ?value ; obo:IAO_0000231 obo:IAO_0000227 .  # obsolescence reason: terms merged
  filter(lcase(str(?value)) = "true" && strstarts(str(?term), "http://purl.obolibrary.org/obo/GO_"))
}
```

[`docs/IngestCoverage.md`](../../../IngestCoverage.md) puts this in context. The script takes the
prefix of any ontology Babel reads from UberGraph.
