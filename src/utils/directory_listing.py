"""Reading the HTML directory listings that Apache and nginx serve for a directory without an index page.

Babel reads them in three places: EBI's FTP server over HTTPS (``src/utils/http_download.py``), and a published build on
``stars.renci.org``, whose concords ``babel-check-concords`` scans and whose Parquet tables ``babel-duckdb-checks``
queries. HTTP has no directory globbing, so a listing is the only way to find out which files a directory holds.
"""

import urllib.parse
import urllib.request
from html.parser import HTMLParser

# Seconds before a stalled listing request gives up. A listing on stars.renci.org can be slow to start.
LISTING_TIMEOUT_SECONDS = 300


class _DirectoryListingParser(HTMLParser):
    """Collect the href of every anchor tag in an HTML page."""

    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        for name, value in attrs:
            if name == "href" and value is not None:
                self.hrefs.append(value)


def parse_directory_listing(html: str) -> list[str]:
    """Return the entries of an Apache or nginx autoindex page, sorted: file names, and directory names ending in "/".

    The column-sorting links (`?C=N;O=D`), the absolute link to the parent directory, and any link
    with a scheme (`https:`, `mailto:`) are left out: none of them names an entry. EBI appends some
    directories' README to the listing page, and those links are left out by the same rules.

    Entries are returned as the page spells them, which may be percent-encoded: nginx lists a directory
    ``filename=Cell/`` as ``filename%3DCell/``.
    """
    parser = _DirectoryListingParser()
    parser.feed(html)
    entries = {
        href for href in parser.hrefs if href and not href.startswith(("?", "/", "#", "../")) and ":" not in href
    }
    return sorted(entries)


def fetch_directory_listing(url: str, timeout: float = LISTING_TIMEOUT_SECONDS) -> list[str]:
    """Return the entries of the one listing page at ``url``, as parse_directory_listing() does, without descending."""
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return parse_directory_listing(resp.read().decode("utf-8"))


def crawl_directory_listing(url: str, timeout: float = LISTING_TIMEOUT_SECONDS) -> list[str]:
    """Return the URL of every file in the directory listing at ``url`` and in its subdirectories, sorted.

    ``url`` must end in "/". The crawl only descends: a link that resolves outside the listing it appears in
    (``x/../../``) is ignored, and one that resolves to a listing already read (``./``, ``x/../``) is not read again,
    so no listing can make it loop. URLs keep the listing's percent-encoding.
    """
    if not url.endswith("/"):
        raise ValueError(f"A directory listing URL must end in '/': {url}")
    found = []
    pending = [url]
    seen = {url}
    while pending:
        listing_url = pending.pop()
        for entry in fetch_directory_listing(listing_url, timeout):
            child = urllib.parse.urljoin(listing_url, entry)
            if not child.startswith(listing_url):
                continue
            if not entry.endswith("/"):
                found.append(child)
            elif child not in seen:
                seen.add(child)
                pending.append(child)
    return sorted(found)
