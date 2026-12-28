"""List the PubChem deposits that carry a CAS number, to tell whose mistake a wrong join is (../README.md).

For each CAS number, prints every deposit (substance) with it: its SID, its depositor, the CIDs PubChem files it under,
and its first names. Registries come first: what ChemIDplus and EPA's DSSTox call the number says which substance it
belongs to. A registry can also file its own deposit under the wrong CID, often as a stand-in for a polymer or mixture.

Usage: uv run python docs/sources/PUBCHEM.COMPOUND/cas-joins/scripts/look_up_cas_deposits.py 9006-04-6 11096-82-5

It makes four requests per CAS number, at most four a second (PubChem's limit is five).
"""

import argparse
import json
import time
import urllib.error
import urllib.request

PUG_REST = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/substance"
REGISTRIES = ("ChemIDplus", "EPA DSSTox")  # Printed first, in this order.
MAX_DEPOSITS = 100  # Keeps the URL listing the SIDs short enough. Common chemicals have more.
ATTEMPTS = 4  # PubChem answers 503 when it is busy.


def fetch(path):
    """Fetch a PUG REST path as JSON, or {} if PubChem has nothing for it."""
    for attempt in range(1, ATTEMPTS + 1):
        time.sleep(0.25)
        try:
            with urllib.request.urlopen(f"{PUG_REST}/{path}/JSON", timeout=40) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return {}
            if attempt == ATTEMPTS:
                raise
            time.sleep(2 * attempt)


def fetch_by_sid(sids, path, field):
    """Fetch one field for each SID, as {sid: [value, ...]}."""
    information = fetch(f"sid/{sids}/{path}").get("InformationList", {}).get("Information", [])
    return {row["SID"]: row.get(field, []) for row in information}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cas", nargs="+", help="a CAS number, with or without the CAS: prefix")
    for cas in (value.removeprefix("CAS:") for value in parser.parse_args().cas):
        found = fetch(f"xref/RN/{cas}/sids").get("IdentifierList", {}).get("SID", [])
        print(f"\nCAS:{cas}: {len(found)} deposits" + (f", first {MAX_DEPOSITS}" if len(found) > MAX_DEPOSITS else ""))
        if not found:
            continue
        sids = ",".join(map(str, found[:MAX_DEPOSITS]))
        sources = fetch_by_sid(sids, "xrefs/SourceName", "SourceName")
        cids = fetch_by_sid(sids, "cids", "CID")
        names = fetch_by_sid(sids, "synonyms", "Synonym")
        rows = [("".join(sources.get(sid, [])[:1]), sid) for sid in found[:MAX_DEPOSITS]]
        rows.sort(key=lambda row: (REGISTRIES.index(row[0]) if row[0] in REGISTRIES else len(REGISTRIES), row))
        for source, sid in rows:
            filed = ", ".join(f"CID {cid}" for cid in cids.get(sid, [])) or "no CID"
            print(f"  SID {sid}  {source}  [{filed}]  {'; '.join(names.get(sid, [])[:3])}")


if __name__ == "__main__":
    main()
