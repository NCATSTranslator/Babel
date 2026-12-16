"""Ensembl gene and translation stable IDs, from the new Ensembl platform's FTP site.

Babel uses Ensembl for one thing: the list of every gene and translation stable ID in the genomes it
covers, which become ``gene/ids/ENSEMBL`` and ``protein/ids/ENSEMBL``. Joins between those IDs and
other vocabularies come from NCBI's ``gene2ensembl`` and UniProt, not from Ensembl.

Where the IDs come from
-----------------------
Ensembl's legacy platform ended with release 116, and BioMart, which Babel used before, is frozen
there (``www.ensembl.org/biomart`` permanently redirects to ``jun2026.archive.ensembl.org``). New
genebuilds appear only on the new platform, whose FTP site (``config.yaml: ensembl_organisms_url``)
is organised by assembly accession, annotation provider and genebuild date, and indexed by a single
``species.json``. Each genebuild has a ``geneset/genes.gff3.gz`` naming every gene and translation
of that annotation, and an ``md5sum.txt`` for its files. The GFF3, not the genebuild's
``xref.tsv.gz``, is the ID list: the xref table omits genes with no cross-references at all (23 of
24,565 in the *Acanthochromis polyacanthus* 2020_03 genebuild).

Which genomes
-------------
``species.json`` covers ~17,000 species and ~25,000 assembly annotations, most from other providers
(Prokka, BRAKER, RefSeq imports). Babel takes the genomes legacy Ensembl covered, which
release 116's frozen ``species_EnsemblVertebrates.txt`` lists (``config.yaml:
ensembl_legacy_species_list_url``; despite its name it includes yeast, worm and fly):
:func:`select_genebuilds` matches each by assembly accession. See that function for the rule and
docs/sources/ENSEMBL/Download.md for what it misses.
"""

import csv
import gzip
import json
import os
import time
import urllib.parse
import urllib.request
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from functools import partial

from src.babel_utils import get_user_agent
from src.util import ensure_parent_dir, get_logger
from src.utils.download import atomic_hashed_write

logger = get_logger(__name__)

# The file of a genebuild that lists its genes and translations, and the checksum file beside it.
GENESET_GFF3 = "genes.gff3.gz"
GENESET_MD5SUM = "md5sum.txt"

# The annotation provider Ensembl uses for its own genebuilds in species.json. Some genomes legacy
# Ensembl served carry only an imported annotation instead -- S. cerevisiae ("community", from SGD),
# C. elegans ("wormbase"), D. melanogaster ("flybase") -- which is what legacy Ensembl served for them
# too, so select_genebuilds() falls back to an assembly's only provider when this one is absent.
ENSEMBL_PROVIDER = "ensembl"

# Genomes whose absence means the selection itself is broken, not that one genome has gone missing:
# the vertebrate model organisms plus the three invertebrate ones that legacy Ensembl served (by
# their production names in the legacy species list). pull_ensembl() raises if any is unselected.
# Any other unselected genome is only listed in the selection report, since some (old low-coverage
# assemblies the new platform never imported) are expected to be missing, unless so many are that
# fewer than config.yaml's ensembl_min_genebuilds are left.
REQUIRED_SPECIES = (
    "homo_sapiens",
    "mus_musculus",
    "rattus_norvegicus",
    "danio_rerio",
    "saccharomyces_cerevisiae",
    "caenorhabditis_elegans",
    "drosophila_melanogaster",
)

# Every fetch pull_ensembl() makes (species.json, the legacy species list, each genebuild) that fails
# (network error, checksum mismatch) is tried this many times, waiting DOWNLOAD_RETRY_DELAY_SECS and
# then twice as long before each further attempt (30 s, 60 s, 120 s, 240 s). A failed genebuild is set
# aside until the rest are downloaded, and the run then fails: a run downloads hundreds of files, so
# aborting at the first transient error would waste the rest. ftp.ebi.ac.uk refuses connections
# ("Connection refused", Errno 61/111) in bursts that can outlast two minutes: in December 2026 a run
# that retried every 30 seconds lost 7 of 342 genebuilds to them. The doubling rides out a burst of
# up to about seven and a half minutes; snakemake's `retries:` on rule get_ensembl reruns the whole
# download after that, keeping the files already verified.
DOWNLOAD_MAX_ATTEMPTS = 5
DOWNLOAD_RETRY_DELAY_SECS = 30

# GFF3s whose md5sum.txt is out of date upstream: path (relative to ensembl_organisms_url) -> the MD5
# of the file actually served, which download_genebuild() accepts in place of md5sum.txt's. Pinning the
# served MD5 keeps the check: if the file changes again, it fails again. Add an entry only after
# confirming the file is the regenerated annotation rather than a corrupt one (it decompresses, and
# matches the genes.gff3.bgz beside it), and remove it once md5sum.txt is fixed. Each entry names the
# issue reporting it upstream; the network test test_live_known_stale_md5sums_are_still_needed fails
# once an entry is no longer needed, as the cue to remove it and close that issue.
#   - Sus scrofa (Wuzhishan) GCA_000325925.2, 2019_06 (#1392): genes.gff3.gz and genes.gff3.bgz were
#     rewritten on 2026-10-22, but md5sum.txt is dated 2026-09-11 and gives d4aecc84868533b502b81c3f6e2d0d56.
KNOWN_STALE_MD5SUMS = {
    "GCA/000/325/925/2/ensembl/2019_06/geneset/genes.gff3.gz": "fd6c7ba4894b7efa2931cf510ac9f19d",
}

# Columns of the manifest pull_ensembl() writes, one row per selected genebuild. `path` is the
# GFF3's path relative to the manifest's directory (and to ensembl_organisms_url).
MANIFEST_COLUMNS = ["species", "legacy_assembly", "assembly", "provider", "genebuild", "path"]


@dataclass(frozen=True)
class Genebuild:
    """One genebuild chosen for a species in the legacy list (a row of the manifest)."""

    species: str  # production name in the legacy species list, e.g. "homo_sapiens"
    legacy_assembly: str  # assembly accession the legacy list gives, e.g. "GCA_000001405.29"
    assembly: str  # assembly accession of the chosen genebuild (a newer version, at most)
    provider: str  # annotation provider, e.g. "ensembl", "community", "wormbase"
    genebuild: str  # genebuild date, YYYY_MM
    path: str  # the genebuild's genes.gff3.gz, relative to ensembl_organisms_url


def _fetch(url) -> bytes:
    """Return the body at ``url``, requested with Babel's User-Agent."""
    request = urllib.request.Request(url, headers={"User-Agent": get_user_agent()})
    with urllib.request.urlopen(request, timeout=600) as response:
        return response.read()


def fetch_species_json(url) -> dict:
    """Fetch and parse the new Ensembl platform's species.json index (~60 MB)."""
    logger.info(f"Downloading {url}")
    return json.loads(_fetch(url))


def parse_legacy_species_list(text) -> list[dict]:
    """Parse legacy Ensembl's species_EnsemblVertebrates.txt into one dict per species row.

    The file is tab-separated with a header line starting ``#name``; the columns read are ``species``
    (the production name), ``taxonomy_id`` and ``assembly_accession``, which is empty for a few old
    genomes. Raises ValueError if the header no longer has those columns.
    """
    lines = text.splitlines()
    if not lines or not lines[0].startswith("#name"):
        raise ValueError(f"Legacy species list should start with a '#name' header, not {lines[:1]!r}")
    reader = csv.DictReader([lines[0].removeprefix("#")] + lines[1:], delimiter="\t")
    missing = {"species", "taxonomy_id", "assembly_accession"} - set(reader.fieldnames)
    if missing:
        raise ValueError(f"Legacy species list header lacks {sorted(missing)}: {reader.fieldnames}")
    return list(reader)


def fetch_legacy_species_list(url) -> list[dict]:
    """Fetch and parse legacy Ensembl's species list (see parse_legacy_species_list())."""
    logger.info(f"Downloading {url}")
    return parse_legacy_species_list(_fetch(url).decode("utf-8"))


def _split_accession(accession):
    """Split an assembly accession into (base, version): "GCA_003047355.1" -> ("GCA_003047355", 1)."""
    base, _, version = accession.rpartition(".")
    if not base or not version.isdigit():
        raise ValueError(f"Not a versioned assembly accession: {accession!r}")
    return base, int(version)


def _genebuild_gff3(genebuild):
    """Return a species.json genebuild entry's genes.gff3.gz path, or None if it lists none."""
    files = genebuild.get("paths", {}).get("genebuild", {}).get("files", {}).get("annotations", {})
    return files.get(GENESET_GFF3)


def select_genebuilds(species_json, legacy_species) -> tuple[list[Genebuild], list[dict]]:
    """Choose one genebuild on the new platform for each species in the legacy list.

    For each legacy species row, in order:

    1. **Assembly.** The species.json assembly with the legacy row's accession, or failing that the
       highest *newer* version of the same accession (``GCA_003047355.1`` -> ``.2``): a new version
       of one assembly is a revision of it, not a different genome. A different accession for the
       same species is not taken, nor is anything for a legacy row with no accession.
    2. **Provider.** ``ensembl`` if the assembly has it; otherwise the assembly's only provider, which
       for legacy Ensembl's imported annotations (yeast, worm, fly) is the annotation it served. An
       assembly with several providers and none of them ``ensembl`` is not guessed at.
    3. **Genebuild.** The provider's latest genebuild date that has a genes.gff3.gz.

    Returns ``(selected, unselected)``: Genebuilds in legacy-list order, and for every other legacy
    row a dict of its species, accession and the reason it was not selected.

    This reproduces the coverage of the frozen legacy list rather than choosing from species.json on
    its own terms; https://github.com/NCATSTranslator/Babel/issues/1381 asks whether species.json can
    be filtered to roughly the same set instead.
    """
    # Every assembly in species.json, by accession base: {base: {version: (accession, assembly entry)}}.
    assemblies = {}
    for entry in species_json["species"].values():
        for accession, assembly in entry.get("assemblies", {}).items():
            base, version = _split_accession(accession)
            assemblies.setdefault(base, {})[version] = (accession, assembly)

    selected, unselected = [], []
    for row in legacy_species:
        choice = _choose_genebuild(row["species"], row["assembly_accession"].strip(), assemblies)
        if isinstance(choice, Genebuild):
            selected.append(choice)
        else:
            unselected.append(
                {"species": row["species"], "legacy_assembly": row["assembly_accession"].strip(), "reason": choice}
            )
    return selected, unselected


def _choose_genebuild(species, legacy_accession, assemblies) -> Genebuild | str:
    """Apply select_genebuilds()' rule to one legacy species: return its Genebuild, or why there is none."""
    if not legacy_accession:
        return "no assembly accession in the legacy species list"
    base, version = _split_accession(legacy_accession)
    candidates = {v: a for v, a in assemblies.get(base, {}).items() if v >= version}
    if not candidates:
        return "assembly (or a newer version of it) not in species.json"
    accession, assembly = candidates[version] if version in candidates else candidates[max(candidates)]

    providers = assembly.get("genebuild_providers", {})
    if ENSEMBL_PROVIDER in providers:
        provider = ENSEMBL_PROVIDER
    elif len(providers) == 1:
        (provider,) = providers
    else:
        return f"{accession} has no {ENSEMBL_PROVIDER} genebuild and {len(providers)} other providers"

    with_gff3 = sorted(date for date, build in providers[provider].items() if _genebuild_gff3(build))
    if not with_gff3:
        return f"{accession} has no {provider} genebuild with a {GENESET_GFF3}"
    date = with_gff3[-1]
    return Genebuild(species, legacy_accession, accession, provider, date, _genebuild_gff3(providers[provider][date]))


def parse_md5sum(text, filename) -> str:
    """Return ``filename``'s lowercase MD5 from the contents of an md5sum.txt ("<hash>  <filename>" lines).

    Raises ValueError if the file has no line for ``filename``.
    """
    for line in text.splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1] == filename:
            return fields[0].lower()
    raise ValueError(f"md5sum.txt has no entry for {filename}")


def download_genebuild(base_url, genebuild, ensembl_dir) -> str:
    """Download a genebuild's genes.gff3.gz to ``ensembl_dir/<genebuild.path>`` and return that path.

    The file is checked against the MD5 in the md5sum.txt beside it (or its KNOWN_STALE_MD5SUMS entry)
    and written through atomic_hashed_write(), so a truncated or corrupt download never sits under the
    final name. A file already at that path was verified when it was written and is kept, as Babel's
    local runs reuse their downloads; a new genebuild has a new path, since the path names its date,
    but Ensembl can also rewrite the files of an existing one, which only a fresh download picks up.
    """
    out_path = os.path.join(ensembl_dir, genebuild.path)
    if os.path.exists(out_path):
        return out_path
    url = urllib.parse.urljoin(base_url, genebuild.path)
    expected_md5 = parse_md5sum(
        _fetch(urllib.parse.urljoin(url, GENESET_MD5SUM)).decode("utf-8"), os.path.basename(genebuild.path)
    )
    ensure_parent_dir(out_path)
    request = urllib.request.Request(url, headers={"User-Agent": get_user_agent()})
    with (
        urllib.request.urlopen(request, timeout=600) as response,
        atomic_hashed_write(out_path, "md5") as (write, md5),
    ):
        for chunk in iter(lambda: response.read(1 << 20), b""):
            write(chunk)
        actual_md5 = md5.hexdigest()
        if actual_md5 != expected_md5:
            if KNOWN_STALE_MD5SUMS.get(genebuild.path) != actual_md5:
                raise RuntimeError(f"{url} has MD5 {actual_md5}, but md5sum.txt says {expected_md5}")
            logger.info(f"{url} matches its KNOWN_STALE_MD5SUMS entry, not md5sum.txt's {expected_md5}")
    return out_path


def write_manifest(manifest_file, genebuilds):
    """Write the manifest of selected genebuilds (MANIFEST_COLUMNS), which the ids writers read."""
    ensure_parent_dir(manifest_file)
    with open(manifest_file, "w", newline="") as outf:
        writer = csv.DictWriter(outf, fieldnames=MANIFEST_COLUMNS, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for genebuild in genebuilds:
            writer.writerow(asdict(genebuild))


def read_manifest(manifest_file) -> list[tuple[str, str]]:
    """Return ``(species, local GFF3 path)`` for each genebuild in a manifest, in manifest order."""
    base = os.path.dirname(manifest_file)
    with open(manifest_file, newline="") as inf:
        reader = csv.DictReader(inf, delimiter="\t")
        if reader.fieldnames != MANIFEST_COLUMNS:
            raise ValueError(f"{manifest_file} should have columns {MANIFEST_COLUMNS}, not {reader.fieldnames}")
        return [(row["species"], os.path.join(base, row["path"])) for row in reader]


def _retry(description, func):
    """Return func(), trying it up to DOWNLOAD_MAX_ATTEMPTS times with doubling waits; re-raise the last error."""
    for attempt in range(1, DOWNLOAD_MAX_ATTEMPTS + 1):
        try:
            return func()
        except Exception as exc:
            logger.warning(f"Fetching {description} failed (attempt {attempt}/{DOWNLOAD_MAX_ATTEMPTS}): {exc}")
            if attempt == DOWNLOAD_MAX_ATTEMPTS:
                raise
            time.sleep(DOWNLOAD_RETRY_DELAY_SECS * 2 ** (attempt - 1))


def check_selection(selected, unselected, min_genebuilds):
    """Raise RuntimeError if a REQUIRED_SPECIES is unselected, or fewer than min_genebuilds are selected.

    Either means the selection is broken (species.json half-published, or its layout changed), and building
    from it would drop genomes' IDs without failing. The error gives the reason for each species it names
    rather than pointing to selection.json, which Snakemake deletes, as a declared output, when the rule fails.
    """
    reasons = {u["species"]: f"{u['legacy_assembly'] or 'no accession'}: {u['reason']}" for u in unselected}
    missing_required = sorted(set(REQUIRED_SPECIES) - {g.species for g in selected})
    if missing_required:
        details = "".join(
            f"\n  {s} {reasons.get(s, '(no row): not in the legacy species list')}" for s in missing_required
        )
        raise RuntimeError(f"No genebuild selected for species every Ensembl download must include:{details}")
    if len(selected) < min_genebuilds:
        details = "".join(f"\n  {species} {reason}" for species, reason in reasons.items())
        raise RuntimeError(
            f"Only {len(selected)} genebuilds were selected, but config.yaml's ensembl_min_genebuilds requires "
            f"at least {min_genebuilds}. Unselected:{details}"
        )


def pull_ensembl(ensembl_dir, manifest_file, selection_file, organisms_url, legacy_species_list_url, min_genebuilds):
    """Select a genebuild for every legacy Ensembl species, download its GFF3, and write the manifest.

    Writes ``selection_file`` (JSON: species.json's last_updated, and every selected and unselected
    legacy species with the reason) and then ``manifest_file`` (one row per downloaded genebuild; the
    file the ids writers read). Downloads land under ``ensembl_dir`` at their FTP paths, so a failed
    run resumes where it stopped. Raises RuntimeError before downloading anything if the selection fails
    check_selection(), or once every download has been tried if any failed after DOWNLOAD_MAX_ATTEMPTS.
    """
    species_json = _retry(
        "species.json", partial(fetch_species_json, urllib.parse.urljoin(organisms_url, "species.json"))
    )
    legacy_species = _retry(legacy_species_list_url, partial(fetch_legacy_species_list, legacy_species_list_url))
    selected, unselected = select_genebuilds(species_json, legacy_species)
    ensure_parent_dir(selection_file)
    with open(selection_file, "w") as outf:
        json.dump(
            {
                "species_json_last_updated": species_json.get("last_updated"),
                "legacy_species_list": legacy_species_list_url,
                "selected": [asdict(g) for g in selected],
                "unselected": unselected,
            },
            outf,
            indent=2,
        )
    logger.info(
        f"Selected {len(selected)} genebuilds; {len(unselected)} legacy species unselected (see {selection_file})"
    )
    check_selection(selected, unselected, min_genebuilds)

    failed = {}
    for genebuild in selected:
        try:
            _retry(genebuild.path, partial(download_genebuild, organisms_url, genebuild, ensembl_dir))
        except Exception as exc:
            failed[genebuild.species] = exc
    if failed:
        raise RuntimeError(f"{len(failed)} genebuild download(s) failed: {failed}")
    write_manifest(manifest_file, selected)


def read_gff3_ids(gff3_file) -> tuple[list[str], list[str]]:
    """Return the gene and translation stable IDs a genebuild's genes.gff3.gz names, each in file order.

    A gene is any feature whose ``ID`` is ``gene:<id>``, whatever its type (``gene``, ``ncRNA_gene``,
    ``pseudogene``, ``transposable_element_gene``, ...); a translation is the ``protein_id`` of a CDS
    feature, repeated on every CDS line of that translation. Attribute values are percent-decoded, as
    GFF3 escapes reserved characters. Reading stops at a ``##FASTA`` section.
    """
    genes, proteins = {}, {}
    with gzip.open(gff3_file, "rt") as inf:
        for line in inf:
            if line.startswith("##FASTA"):
                break
            if line.startswith("#"):
                continue
            columns = line.rstrip("\n").split("\t")
            if len(columns) != 9:
                continue
            attributes = dict(a.split("=", 1) for a in columns[8].split(";") if "=" in a)
            feature_id = attributes.get("ID", "")
            if feature_id.startswith("gene:"):
                genes[urllib.parse.unquote(feature_id.removeprefix("gene:"))] = None
            elif columns[2] == "CDS" and "protein_id" in attributes:
                proteins[urllib.parse.unquote(attributes["protein_id"])] = None
    return list(genes), list(proteins)


def read_manifest_ids(manifest_file) -> Iterator[tuple[str, list[str], list[str]]]:
    """Yield ``(species, gene IDs, translation IDs)`` for each genebuild in a manifest (see read_gff3_ids()).

    Raises ValueError if a genebuild gives no gene IDs or no translation IDs. Every annotation Babel takes
    has both (the fewest of the 342 downloaded on 2026-12-11 were yeast's 7,127 genes and 6,600 translations),
    so none means its provider changed how the GFF3 names them, and the genome would drop out of the build
    with its MD5 still matching.
    """
    for species, gff3_file in read_manifest(manifest_file):
        genes, proteins = read_gff3_ids(gff3_file)
        for ids, kind, expected in [(genes, "gene", "'ID=gene:<id>'"), (proteins, "protein", "'protein_id' on CDS")]:
            if not ids:
                raise ValueError(f"{species}: {gff3_file} has no {kind} IDs (expected {expected} attributes)")
        yield species, genes, proteins
