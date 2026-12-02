"""Estimate whether the VO classes that would become singletons are clique misses or novel concepts.

A VO class "would be a singleton" when none of its RxNorm / UMLS / MeSH ids normalizes to an existing
clique (characterize_vo.py measures that and writes the two TSVs this reads). For those classes this
asks the other question: does Babel already know the concept under another identifier, just without
a mapping VO could join through?

It groups the would-be singletons (by subset, and for the "vaccine" subset by which external id the
class carries), takes a random sample of up to SAMPLE_PER_GROUP classes per group, and looks up each
sampled class's names in Name Resolution (the last released build): rdfs:label, IAO "alternative
label", CVX full/short names and trade names. RxNorm-supplied names are skipped, and so is any name
over MAX_NAME_LENGTH characters: they are long formulation strings that NameRes answers slowly or
times out on, and the classes carrying them are formulations either way.

A class counts as a match when one of its names equals, after lower-casing and collapsing punctuation
and whitespace, the label or a synonym of one of the top NameRes hits. That is a deliberately strict
test, and it is still only a screen: the hand review in docs/sources/VO/README.md found that the
"protein" group's matches are mostly bare gene-symbol homonyms in the wrong species, so read the
output, not just the percentages.

Run from the repo root after characterize_vo.py:

    uv run python docs/sources/VO/scripts/match_singletons.py data/vo-investigation/download/vo.owl \
        data/vo-investigation/nameres_cache.json

The cache (a JSON file mapping each looked-up string to its NameRes results) is created if missing
and reused if present, so a rerun does not repeat lookups; it is large (~150 MB) and is scratch, not
something to commit. Failed lookups are not cached, so a rerun retries them.

Writes docs/sources/VO/vo-singleton-matches.tsv and prints per-group rates. Its `matched` column is
True, False, or "unchecked" for a class that did not match but had a name NameRes never answered;
unchecked classes are left out of the rates, and the script prints how many there were.
"""

import collections
import csv
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyoxigraph as ox

from src.util import get_logger

logger = get_logger(__name__)

OUT_DIR = Path("docs/sources/VO")
NAMERES_URL = "https://name-resolution-sri.renci.org/bulk-lookup"
SAMPLE_PER_GROUP = 150  # enough to estimate a group's match rate and to hand-review its matches
RANDOM_SEED = 1  # fixed so the sample, and the README's numbers, are reproducible
MAX_NAME_LENGTH = 150  # longer names are RxNorm-style formulation strings that time NameRes out
LOOKUP_BATCH = 20  # strings per bulk-lookup request; larger batches timed out
LOOKUP_THREADS = 3
LOOKUP_LIMIT = 10  # NameRes hits compared per string

# (annotation property, kind) pairs whose values are looked up.
NAME_PROPERTIES = {
    "http://www.w3.org/2000/01/rdf-schema#label": "label",
    "http://purl.obolibrary.org/obo/IAO_0000118": "alt",
    "http://purl.obolibrary.org/obo/VO_1000000": "cvx_full",
    "http://purl.obolibrary.org/obo/VO_1000001": "cvx_short",
    "http://purl.obolibrary.org/obo/VO_0003099": "trade",
}

SUBSET_GROUPS = ["protein", "gene", "vaccine adjuvant", "vaccine component"]


def normalize(name):
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def group_of(row):
    """Analysis group for a vo-classes.tsv row whose ids do not normalize."""
    subsets = set(row["subsets"].split("|")) if row["subsets"] else set()
    if "cancer vaccine" in subsets:
        return "cancer vaccine"
    if "vaccine" in subsets:
        if row["rxnorm"] == "true":
            return "vaccine: RxNorm (not in Babel)"
        if row["umls_mesh"] == "true":
            return "vaccine: UMLS/MeSH (not in Babel)"
        if row["cvx"] == "true":
            return "vaccine: CVX"
        if row["omop"] == "true":
            return "vaccine: OMOP / RxNorm Extension"
        if row["violin"] == "true":
            return "vaccine: VIOLIN"
        return "vaccine: no id"
    return next((s for s in SUBSET_GROUPS if s in subsets), "other")


def load_names(owl_path):
    """{VO CURIE: [(kind, name), ...]} for the annotation properties in NAME_PROPERTIES."""
    store = ox.Store()
    store.bulk_load(path=owl_path, format=ox.RdfFormat.RDF_XML)
    names = collections.defaultdict(list)
    for quad in store.quads_for_pattern(None, None, None):
        s, p, o = quad.subject, quad.predicate, quad.object
        if p.value in NAME_PROPERTIES and isinstance(s, ox.NamedNode) and isinstance(o, ox.Literal):
            if s.value.startswith("http://purl.obolibrary.org/obo/VO_"):
                names[s.value.rsplit("/", 1)[1].replace("_", ":", 1)].append((NAME_PROPERTIES[p.value], o.value))
    return names


def fetch_lookups(batch):
    """Bulk-look-up a batch of strings in NameRes.

    Retries timeouts, dropped connections and 5xx responses (a slow batch comes back from the proxy
    as a 502 or 504, not as a client-side timeout). NameRes's front end answers some strings with
    403, which is not worth retrying as is. A batch that still fails is split and retried string by
    string, and a single string that still fails is returned as None and logged.

    Returns {string: hits}, with None for a string whose lookup failed. main() keeps those out of
    the cache, so a rerun tries them again rather than reading a failure as "no hits".
    """
    body = json.dumps({"strings": batch, "limit": LOOKUP_LIMIT, "autocomplete": False}).encode()
    for attempt in range(3):
        try:
            request = urllib.request.Request(NAMERES_URL, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=300) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            # HTTPError subclasses URLError, so it must be handled here, before the retry branch.
            if e.code == 403:
                break
            if e.code < 500:
                raise
            logger.info("NameRes attempt %s failed: HTTP %s", attempt + 1, e.code)
            time.sleep(5 * (attempt + 1))
        except (TimeoutError, urllib.error.URLError, ConnectionError) as e:
            logger.info("NameRes attempt %s failed: %s", attempt + 1, e)
            time.sleep(5 * (attempt + 1))
    if len(batch) == 1:
        logger.warning("NameRes lookup failed for %r", batch[0])
        return {batch[0]: None}
    results = {}
    for s in batch:
        results.update(fetch_lookups([s]))
    return results


def main(owl_path, cache_path):
    resolved = set()
    with open(OUT_DIR / "vo-xref-normalization.tsv") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if row["clique_type"]:
                resolved.add(row["vo"])
    by_group = collections.defaultdict(list)
    with open(OUT_DIR / "vo-classes.tsv") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            if row["vo"] not in resolved:
                by_group[group_of(row)].append(row["vo"])

    rng = random.Random(RANDOM_SEED)
    sample = {}
    for group in sorted(by_group):
        members = sorted(by_group[group])
        chosen = rng.sample(members, SAMPLE_PER_GROUP) if len(members) > SAMPLE_PER_GROUP else members
        sample.update((vo, group) for vo in chosen)

    all_names = load_names(owl_path)
    names = {vo: [(k, n) for k, n in all_names[vo] if len(n) <= MAX_NAME_LENGTH] for vo in sample}

    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            # A null entry is a failed lookup from an older run of this script; drop it so it is retried.
            cache = {k: v for k, v in json.load(f).items() if v is not None}
    todo = sorted({n for ns in names.values() for _, n in ns} - cache.keys())
    batches = [todo[i : i + LOOKUP_BATCH] for i in range(0, len(todo), LOOKUP_BATCH)]
    logger.info("%s sampled classes, %s names to look up in %s batches", len(sample), len(todo), len(batches))
    try:
        with ThreadPoolExecutor(LOOKUP_THREADS) as pool:
            for i, results in enumerate(pool.map(fetch_lookups, batches), 1):
                cache.update((k, v) for k, v in results.items() if v is not None)
                if i % 50 == 0:
                    logger.info("%s / %s batches", i, len(batches))
                    with open(cache_path, "w") as f:
                        json.dump(cache, f)
    finally:
        # Saved even when a lookup raises, so a rerun resumes rather than repeating finished batches.
        with open(cache_path, "w") as f:
            json.dump(cache, f)
    unchecked = sorted({n for ns in names.values() for _, n in ns if n not in cache})

    # A class that matched is a match whatever else failed. One that did not match, but had a name
    # whose lookup failed, is "unchecked": it is left out of its group's denominator rather than
    # counted as a non-match, which would pull the group's rate down.
    totals, matched, unknown = collections.Counter(), collections.Counter(), collections.Counter()
    with open(OUT_DIR / "vo-singleton-matches.tsv", "w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(
            [
                "vo",
                "group",
                "vo_label",
                "matched",
                "matched_vo_name",
                "match_curie",
                "match_label",
                "match_type",
                "match_clique_size",
                "top_curie",
                "top_label",
                "top_type",
            ]
        )
        for vo, group in sorted(sample.items()):
            label = next((n for k, n in names[vo] if k == "label"), "")
            best = top = None
            for kind, name in names[vo]:
                hits = cache.get(name) or []
                if kind == "label" and hits and top is None:
                    top = hits[0]
                if best is None:
                    best = next(
                        (
                            (name, h)
                            for h in hits
                            if normalize(name)
                            and normalize(name) in {normalize(x) for x in [h["label"], *h["synonyms"]]}
                        ),
                        None,
                    )
            if best is None and any(name not in cache for _, name in names[vo]):
                status = "unchecked"
                unknown[group] += 1
            else:
                status = best is not None
                totals[group] += 1
                matched[group] += best is not None
            row = [vo, group, label, status]
            row += (
                [best[0], best[1]["curie"], best[1]["label"], best[1]["types"][0], best[1]["clique_identifier_count"]]
                if best
                else [""] * 5
            )
            row += [top["curie"], top["label"], top["types"][0]] if top else [""] * 3
            w.writerow(row)

    print(f"{'group':36s}{'classes':>9s}{'sampled':>9s}{'matched':>9s}{'unchkd':>9s}{'rate':>7s}{'est.':>7s}")
    for group in sorted(totals.keys() | unknown.keys()):
        n = len(by_group[group])
        rate = matched[group] / totals[group] if totals[group] else 0.0
        print(
            f"{group:36s}{n:9d}{totals[group]:9d}{matched[group]:9d}{unknown[group]:9d}{rate:7.1%}{round(n * rate):7d}"
        )
    print(
        f"\nwould-be singletons: {sum(len(v) for v in by_group.values())}; "
        f"names left unchecked: {len(unchecked)}; sampled classes left unchecked: {sum(unknown.values())}"
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
