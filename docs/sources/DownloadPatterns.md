# Source Download Patterns

This file documents recurring patterns and trade-offs that appear across multiple data handlers in
`src/datahandlers/`. Prefer adding source-specific notes to that source's own directory; put
guidance here only when the same pattern applies to several sources.

## FTP and HTTPS

Several upstream sources (EBI, NCBI, UniProt) serve the same files over FTP and over HTTPS, at URLs
like `https://ftp.example.org/pub/databases/source/current/`. Babel uses both, and neither is to be
avoided. FTP works on the HPC cluster that runs the builds: ChEBI, ChEMBL and NCBI Taxonomy
are downloaded over FTP with no fallback. Don't move a working FTP download to HTTPS, or
the other way round, without a problem to fix.

- **FTP is the easier way to find out which files exist.** `NLST` or `MLSD` returns a listing meant
  for programs, where over HTTPS the only listing is an HTML index page to parse.
  `get_latest_chembl_name()` in `src/datahandlers/chembl.py` is the example. `pull_via_ftp()`
  downloads a file whose name is known. Anything else that opens an FTP connection should do it with
  `connect_ftp()` in `src/utils/download.py`, which sets a timeout: `ftplib.FTP()` alone waits for
  ever for a server that has stopped responding.
- **HTTPS is the more reliable for large files.** FTP can be slower, and its connections can stall
  or time out on a transfer of hundreds of megabytes. `download_url()` in
  `src/utils/http_download.py` retries, and checks the file against a published checksum if given
  one.
- **Where a source offers both, a handler can use both**: list over FTP and download over HTTPS, or
  fall back from one to the other.
- **Every HTTP request sets a timeout.** Neither `requests` nor `urllib` sets one of its own, so a
  server that stops responding partway through a file hangs the rule, and its `retries:` never run
  ([#1478](https://github.com/NCATSTranslator/Babel/issues/1478)). Pass `timeout=HTTP_TIMEOUT_SECS`
  from `src/utils/download.py`. It limits each wait for the server, not the whole download, so a
  large file needs no longer one. Ruff's `S113` rule fails a `requests.get()` or `requests.post()`
  without it, but doesn't check a `requests.Session` call or `urllib`. `pull_via_urllib()`,
  `pull_via_wget()` and `src/utils/http_download.py` already set one; for a source that needs
  longer, pass `timeout=` to `pull_via_urllib()` (or `pull_via_ftp()`, whose default is
  `FTP_TIMEOUT_SECS`) rather than changing the shared constant.

If one host's FTP stops answering, check that host before concluding that FTP is blocked where you
are: `curl --list-only ftp://ftp.ebi.ac.uk/pub/databases/` tells the two apart. PANTHER is the
example ([`PANTHER/README.md`](./PANTHER/README.md#download)).

**Listing over HTTPS** — ComplexPortal (`src/datahandlers/complexportal.py`) lists its directory
this way, through the retries below that ride out EBI's refused connections.
`list_http_directory()` in `src/utils/http_download.py` scrapes the `<a href>` tags of the
Apache autoindex page. EBI's format has been stable for years, but a host could switch to one the
parser can't read (a JSON autoindex, a JavaScript page), and it would then return an empty list. So
a caller must raise when it finds no files, as `fetch_complexportal_tsv_filenames()` does. If that
happens, or a host has no autoindex page, list over FTP instead. EBI's FTP path for ComplexPortal is
`ftp.ebi.ac.uk/pub/databases/intact/complex/current/complextab/`.

**Retry EBI's refused connections** — `ftp.ebi.ac.uk` refuses connections in bursts that can last
minutes, so every request `src/utils/http_download.py` makes is retried with doubling waits, up to
about seven and a half minutes; its module comments give the numbers. A new handler that downloads
from EBI over HTTPS should go through it rather than through `pull_via_urllib`, whose few-second
retries don't outlast a burst. Nothing in it is EBI-specific: `pantherfamily.py` also uses
`download_url()` for PANTHER's families.

## Files named for a version under `current_release/`

Some sources publish the newest release under a fixed path such as `current_release/`, with the
version in the file name. A URL built from the two works until the next release, when the file
disappears and the build stops with a 404. That happened to PANTHER's families when 20.0 replaced
19.0 in 2026 ([#1457](https://github.com/NCATSTranslator/Babel/pull/1457)).

Where the source also keeps each release in a directory of its own, download from there, with the
version in `config.yaml` beside the other values rechecked every release. A build on a superseded
release then succeeds without saying so, so add a network test that compares the pin with the newest
release. [`PANTHER/README.md`](./PANTHER/README.md) is the worked example.

## Sources behind a Cloudflare bot challenge

Some sources (HMDB is the first) front their download URLs with a Cloudflare challenge page: the
request comes back as a 403 whose body is an interactive JS/Turnstile challenge rather than the file
you asked for. Cloudflare marks these responses with a
[`cf-mitigated: challenge` header](https://developers.cloudflare.com/cloudflare-challenges/challenge-types/challenge-pages/detect-response/).

**Retrying does not help, and neither does the User-Agent.** The challenge is served identically to
a real browser; only a browser that can execute the challenge gets through. Left alone, a download
would burn its whole retry budget (and, under Snakemake `retries`, the whole rule's) on a URL that
cannot succeed unattended.

**What Babel does** — `pull_via_urllib()` calls `raise_if_cloudflare_challenge()`
(`src/babel_utils.py`) before its retry/backoff path. On a challenge response it raises immediately
with a `RuntimeError` naming both the URL and the local path the file is expected at, so the
operator can download it in a browser, drop it in place, and re-run the rule. Two signals are
checked: the `cf-mitigated: challenge` header, and — as a fallback should Cloudflare rename that
header — a `content-security-policy` allowing `challenges.cloudflare.com`, which a challenge page
needs in order to load the widget at all.

**Placing the file by hand has to actually work.** `pull_via_urllib()` deletes its target before
every attempt, so a handler whose error message says "put it here and re-run" must skip the
download when the file is already present, or the manual copy is wiped and the rule fails
identically forever. `pull_hmdb()` (`src/datahandlers/hmdb.py`) is the worked example; copy that
shape rather than relying on `pull_via_urllib()` alone.

The instructions also have to create *every* output the rule declares. If one is missing, Snakemake
reruns the rule, and first deletes the file that was placed by hand. A command should make the
directory too, since Snakemake removes an empty one when the rule fails, and should rename the file
into place, since a failed `wget -O` leaves an empty file that Snakemake would accept.
`pull_pantherfamily()` (`src/datahandlers/pantherfamily.py`) prints such a command, and its unit
test runs it.

**A challenge still burns the rule's Snakemake `retries`.** Snakemake has no way to mark a failure
as non-retryable from inside the rule, so `get_HMDB` re-runs its three times. Each one fails in
well under a second, without backoff, and the last error the operator sees is the actionable one —
not worth machinery to suppress.

**When a new source starts doing this** — the detection is generic, so no code change is needed; the
rule will simply fail fast with instructions. Record the manual download in `config.yaml` under
`build.workarounds` for that release, the same way the DrugBank login restriction is recorded, so
the next person running a build knows a file needs placing by hand.
