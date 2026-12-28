"""Network checks that the UMLS and RxNorm releases pinned in config.yaml have not fallen behind NLM's.

NLM keeps serving old releases, so a build on a stale pin succeeds and quietly ships old data. These tests are the
reminder to move the pins. They read NLM's release list, which needs no API key
(https://documentation.uts.nlm.nih.gov/automating-downloads.html).

Run with:
    uv run pytest tests/datahandlers/test_umls_releases.py --network --no-cov -v
"""

import re

import pytest
import requests

from src.datahandlers.mesh import MeshFileMissing, _check_mesh_url, mesh_rdf_location
from src.util import get_config

# How many newer monthly RxNorm releases the pin may be behind. RxNorm comes out every month and Babel is built less
# often, so requiring the newest would leave the weekly network run failing most of the time.
RXNORM_MAX_RELEASES_BEHIND = 3


def fetch_releases(release_type):
    """Return NLM's releases of ``release_type``, newest first."""
    response = requests.get("https://uts-ws.nlm.nih.gov/releases", {"releaseType": release_type}, timeout=60)
    response.raise_for_status()
    return sorted(response.json(), key=lambda release: release["releaseDate"], reverse=True)


def fetch_mesh_year(umls_version):
    """Return the MeSH year that a UMLS release such as "2026AB" was built from.

    It is read rather than worked out from the release name, because a release late in the year can carry the next
    year's MeSH (2026AB has MeSH 2027, #1162) and NLM schedules releases as needed. UTS's source list, which needs no
    API key, names it in the MSH record as "Medical Subject Headings, 2027_2026_09_18": the MeSH year, then the date
    of the MeSH data. Every release from 2021AB to 2026AB uses that form.
    """
    response = requests.get(f"https://uts-ws.nlm.nih.gov/rest/metadata/{umls_version}/sources", timeout=60)
    response.raise_for_status()
    [msh] = [source for source in response.json()["result"] if source["abbreviation"] == "MSH"]
    match = re.fullmatch(r"Medical Subject Headings, (\d{4})_[\d_]+", msh["expandedForm"])
    if not match:
        raise ValueError(f"Can't read the MeSH year of UMLS {umls_version} from {msh['expandedForm']!r}.")
    return int(match.group(1))


def mesh_rdf_is_published_for(umls_version):
    """Return whether NLM has published the RDF of the MeSH year that a UMLS release such as "2026AB" carries."""
    rdf_dir, rdf_file = mesh_rdf_location(fetch_mesh_year(umls_version))
    try:
        _check_mesh_url(f"{rdf_dir}{rdf_file}")
    except MeshFileMissing:
        return False
    return True


@pytest.mark.network
def test_umls_version_is_the_newest_babel_can_build_on():
    """config.yaml's umls_version should be the newest UMLS release whose MeSH year NLM has published as RDF.

    A release that carries the next year's MeSH can come out before NLM publishes that year's MeSH RDF. Until it
    does, building on that release would fail rule check_umls_mesh_skew, so staying on the previous release is right
    and this test should pass. If it fails, move umls_version and mesh_year together
    (docs/sources/MeSH/Ingestion.md, "Source data").
    """
    versions = [release["releaseVersion"] for release in fetch_releases("umls-metathesaurus-full-subset")]
    newest = next(version for version in versions if mesh_rdf_is_published_for(version))
    pinned = get_config()["umls_version"]
    assert pinned == newest, (
        f"config.yaml pins UMLS {pinned}, but the newest release whose MeSH year NLM has published as RDF is {newest}."
    )


@pytest.mark.network
def test_rxnorm_version_is_recent():
    """config.yaml's rxnorm_version should be a release NLM lists, at most RXNORM_MAX_RELEASES_BEHIND behind the newest.

    If this fails, move rxnorm_version to the newest release, which the message names.
    """
    files = [release["fileName"] for release in fetch_releases("rxnorm-full-monthly-release")]
    pinned = f"RxNorm_full_{get_config()['rxnorm_version']}.zip"
    assert pinned in files, f"NLM does not list {pinned}; its newest RxNorm release is {files[0]}."
    behind = files.index(pinned)
    assert behind <= RXNORM_MAX_RELEASES_BEHIND, (
        f"config.yaml pins {pinned}, which is {behind} releases behind {files[0]}."
    )
