"""Split multi-component standard InChIs into components, and reduce a salt or hydrate to its parent component.

A salt or hydrate is one record whose standard InChI holds several disconnected components: fluoxetine hydrochloride
is ``InChI=1S/C17H18F3NO.ClH/...``, naproxen sodium ``InChI=1S/C14H14O3.Na/...;/q;+1/p-1``. The ChemicalParent
conflation maps such a record to its parent compound (issue #1173, rule 3) by dropping the components on a reviewed
list of counterions and solvents (``input_data/chemical_parent_components.tsv``) and taking the parent key of the one
component left.

Two decisions make this safe:

- **Only listed components are dropped.** "Keep the largest component" would map a two-drug co-crystal to whichever
  drug is bigger, and would strip the metal from a coordination compound: standard InChI disconnects metals, so
  cobalamin is ``C...O14P.Co`` and cisplatin ``2ClH.2H3N.Pt``, where the metal is part of the drug. The list says
  ``drop`` or ``keep`` for each component reviewed; anything unlisted is kept.
- **A record maps only when exactly one distinct component remains.** None left (sodium chloride, a bare
  counterion) or several (a combination, a co-crystal, a metal complex) and the record keeps its own key.

Components are compared by *parent key* -- the InChIKey without its protonation block, as in
``chemicalparent.split_inchikey()`` -- so hydrochloric acid and chloride are one list entry, and the remaining
component's parent key groups with every charge state of the parent compound.

Splitting needs RDKit: it parses the InChI, separates the fragments and computes each fragment's standard InChI
and InChIKey. That is the slow part (~0.5 ms per InChI), so ``write_inchi_components()`` does it once per build for
every multi-component InChI and the result is reused.

The same pass records the parent key of every InChI it reads, and separately of every InChI with no carbon, so that
``chemicalparent`` can keep the charge states of inorganic structures apart (water and hydroxide, ammonia and
ammonium; see ``has_carbon()``) and can leave alone a parent key whose structure it has never seen.
"""

import csv
import gzip
import re
from itertools import chain, groupby

from more_itertools import chunked
from pebble import ProcessExpired, ProcessPool

from src.createcompendia.chemicalparent import (
    CARBON_FREE_PARENT_KEYS_TSV_HEADER,
    INCHI_PARENT_KEYS_TSV_HEADER,
    INCHIKEY_PATTERN,
)
from src.datahandlers.unichem import UNICHEM_STRUCT_TSV_HEADER
from src.util import ensure_parent_dir, get_logger

logger = get_logger(__name__)

# The prefix of a standard InChI; anything else (InChI beta "InChI=1B/", non-standard "InChI=1/") is skipped.
STANDARD_INCHI_PREFIX = "InChI=1S/"

# Header of the intermediate components file: one row per distinct component of each multi-component InChI.
COMPONENTS_TSV_HEADER = ["inchikey", "component_inchikey", "component_heavy_atoms", "component_inchi"]

# Columns of input_data/chemical_parent_components.tsv, the reviewed list of components.
DECISIONS_TSV_HEADER = ["component_parent_key", "decision", "kind", "name", "example_inchi", "note"]
DROP = "drop"
KEEP = "keep"

# Lines handed to each worker at a time when splitting InChIs in parallel: large enough that pickling overhead is
# small next to ~0.5 ms of RDKit work per multi-component line, small enough to keep every worker busy.
CHUNK_LINES = 2000

# Chunks queued per worker process at once. Two keeps every worker busy while the next batch is read, and bounds
# memory to a few thousand InChIs per process (see write_inchi_components()).
CHUNKS_IN_FLIGHT_PER_PROCESS = 2

# Seconds before a chunk of CHUNK_LINES InChIs is abandoned and its worker killed. A chunk normally takes 1-5 s
# (large peptides are the slow ones); a hanging InChI would otherwise hold a worker forever. Generous, because a
# timed-out chunk is re-run one InChI at a time.
CHUNK_TIMEOUT_SECONDS = 120

# Seconds allowed for a single InChI when a timed-out chunk is re-run. The slowest real InChIs seen take under 3 s.
ITEM_TIMEOUT_SECONDS = 30

# How many InChIKeys of InChIs RDKit couldn't split to log; the count goes in the metadata.
MAX_FAILURE_EXAMPLES = 20

# How many InChIs may lose their worker (a segfault or abort in RDKit's C++, or an out-of-memory kill) before the rule
# fails. One structure that crashes RDKit costs only itself, and its record keeps its own key, as an unparseable one
# does. Hundreds mean something is wrong with the workers rather than with a few InChIs -- a broken RDKit install, or
# too little memory for the processes -- and carrying on would write a components file missing most of its rows
# while every later rule ran as if nothing had happened.
MAX_CRASHED_INCHIS = 100


def is_multi_component(inchi):
    """Whether a standard InChI's formula layer has more than one component (``C17H18F3NO.ClH``)."""
    parts = inchi.split("/", 2)
    return len(parts) > 1 and "." in parts[1]


def parent_key(inchikey):
    """The parent key of a bare InChIKey (no ``INCHIKEY:`` prefix): the key without its protonation block."""
    match = INCHIKEY_PATTERN.match(inchikey)
    if match is None:
        raise ValueError(f"Malformed InChIKey: {inchikey!r}")
    return match.group(1)


def split_inchi(inchi):
    """Split a standard InChI into its distinct components.

    :return: a list of (component InChIKey, heavy-atom count, component InChI), one per distinct component, in
        decreasing heavy-atom order; or None if RDKit can't parse the InChI, sanitize a fragment, or produce a key.
    """
    from rdkit import Chem, RDLogger

    RDLogger.DisableLog("rdApp.*")
    mol = Chem.MolFromInchi(inchi)
    if mol is None:
        return None
    # Fragments are re-sanitized: an unsanitized fragment keeps aromatic flags that can't be kekulized on their
    # own. Some fragments (large fused polyaromatics, e.g. CID 11194182) sanitize but still fail to kekulize when
    # their InChI is generated. Either makes the InChI unsplittable; only RDKit's sanitization error (which
    # KekulizeException subclasses) is caught, so anything else still fails the build.
    components = {}
    try:
        for fragment in Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=True):
            key = Chem.MolToInchiKey(fragment)
            if not key:
                return None
            if key not in components:
                components[key] = (fragment.GetNumHeavyAtoms(), Chem.MolToInchi(fragment))
    except Chem.rdchem.MolSanitizeException:
        return None
    return sorted(
        ((key, heavy, component_inchi) for key, (heavy, component_inchi) in components.items()),
        key=lambda c: (-c[1], c[0]),
    )


def _split_lines(lines):
    """Worker for write_inchi_components(): split each (InChIKey, InChI) line, returning rows and a failure count."""
    rows = []
    failures = []
    for inchikey, inchi in lines:
        components = split_inchi(inchi)
        if components is None:
            failures.append(inchikey)
            continue
        rows.extend((inchikey, key, heavy, component_inchi) for key, heavy, component_inchi in components)
    return rows, failures


def read_unichem_inchis(structure_gz):
    """Yield (InChIKey, InChI) for every row of UniChem's ``structure.tsv.gz``.

    This is the file write_unichem_concords() takes nearly every clique's ``INCHIKEY:`` from, so each such key's
    InChI is here, from the same release. The header is checked as read_inchikeys() checks it.
    """
    with gzip.open(structure_gz, "rt") as inf:
        header = inf.readline()
        if header != UNICHEM_STRUCT_TSV_HEADER:
            raise ValueError(f"{structure_gz}: unexpected header {header!r}, expected {UNICHEM_STRUCT_TSV_HEADER!r}")
        for line in inf:
            fields = line.rstrip("\n").split("\t")
            if len(fields) != 3:
                raise ValueError(f"{structure_gz}: expected UCI, InChI, InChIKey; got {line!r}")
            _, inchi, inchikey = fields
            yield inchikey, inchi


def read_gtopdb_inchis(ligands_tsv):
    """Yield (InChIKey, InChI) for every ligand in GtoPdb's ``ligands.tsv`` that has both.

    make_gtopdb_relations() adds GtoPdb's InChIKeys to cliques directly (some aren't in UniChem), so their InChIs
    come from the same file. Values are double-quoted; an optional ``# GtoPdb Version`` line precedes the header.
    """
    with open(ligands_tsv) as inf:
        header = inf.readline()
        if header.startswith('"# GtoPdb Version'):
            header = inf.readline()
        columns = header.rstrip("\n").split("\t")
        key_index = columns.index('"InChIKey"')
        inchi_index = columns.index('"InChI"')
        for line in inf:
            fields = line.rstrip("\n").split("\t")
            inchikey = fields[key_index].strip('"')
            inchi = fields[inchi_index].strip('"')
            if inchikey and inchi:
                yield inchikey, inchi


def read_pubchem_inchis(cid_inchi_key_gz):
    """Yield (InChIKey, InChI) for every CID in PubChem's ``CID-InChI-Key.gz`` (no header: CID, InChI, InChIKey).

    chemicals.make_pubchem_inchikey_concord() gives every PubChem CID its ``INCHIKEY:`` from this file (#1207), and
    for 2.47 million CIDs that key isn't UniChem's, so those keys' InChIs are only here. A line that isn't three
    columns raises, as it does there.
    """
    with gzip.open(cid_inchi_key_gz, "rt") as inf:
        for line in inf:
            fields = line.rstrip("\n").split("\t")
            if len(fields) != 3:
                raise ValueError(f"{cid_inchi_key_gz}: expected CID, InChI, InChIKey; got {line!r}")
            _, inchi, inchikey = fields
            yield inchikey, inchi


def _standard_only(inchi_pairs, counts):
    """Pass on only standard InChIs (``InChI=1S/``) with a v1 InChIKey, counting the rest.

    Parent keys are only comparable between standard keys. UniChem's STANDARDINCHI column holds one InChI beta record
    (UCI 201259320, ``InChI=1B/612Li.Na.613H``); its key isn't one chemicalparent.split_inchikey() groups. That is
    counted in ``counts["non_standard_inchis_skipped"]``.

    A standard InChI whose key INCHIKEY_PATTERN rejects is counted in ``counts["non_v1_inchikeys_skipped"]``. No
    compendium key can share its parent key (chemicalparent.split_inchikey() skips such a key or fails the build on
    it), and passing it on would make write_salt_parents() raise on it after hours of splitting.
    """
    for inchikey, inchi in inchi_pairs:
        if not inchi.startswith(STANDARD_INCHI_PREFIX):
            counts["non_standard_inchis_skipped"] += 1
            continue
        if INCHIKEY_PATTERN.match(inchikey) is None:
            counts["non_v1_inchikeys_skipped"] += 1
            continue
        yield inchikey, inchi


def _multi_component_chunks(inchi_pairs, counts):
    """Batch the multi-component (InChIKey, InChI) pairs into lists of CHUNK_LINES, each distinct key once.

    UniChem and PubChem share most of their multi-component structures, so a key already batched is skipped and
    counted in ``counts["repeated_multi_component_inchis_skipped"]`` rather than split twice. Only multi-component
    keys are remembered: UniChem alone had 14.4 million (2026-11-14), a couple of GB as a set, where a set of every
    key read would be ten times that.
    """
    seen = set()
    chunk = []
    for inchikey, inchi in inchi_pairs:
        if not is_multi_component(inchi):
            continue
        if inchikey in seen:
            counts["repeated_multi_component_inchis_skipped"] += 1
            continue
        seen.add(inchikey)
        chunk.append((inchikey, inchi))
        if len(chunk) >= CHUNK_LINES:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def _note_carbon_free(inchi_pairs, carbon_free, parent_keys_out=None):
    """Pass every (InChIKey, InChI) pair on, adding the parent key of each one with no carbon to ``carbon_free``.

    The pairs must have come through _standard_only(), so every key has a parent key. With ``parent_keys_out``, an
    open text file, the parent key of every pair is also written to it, one per line (see write_inchi_components()).
    """
    for inchikey, inchi in inchi_pairs:
        key = parent_key(inchikey)
        if parent_keys_out is not None:
            parent_keys_out.write(key + "\n")
        if not has_carbon(inchi):
            carbon_free.add(key)
        yield inchikey, inchi


def write_carbon_free_parent_keys(carbon_free, outfile):
    """Write a set of carbon-free parent keys, sorted, under CARBON_FREE_PARENT_KEYS_TSV_HEADER."""
    ensure_parent_dir(outfile)
    with open(outfile, "w", newline="") as outf:
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(CARBON_FREE_PARENT_KEYS_TSV_HEADER)
        writer.writerows([key] for key in sorted(carbon_free))


def _split_one_at_a_time(pool, lines, item_timeout, split_lines):
    """Split a chunk one InChI per task, so a single InChI that hangs or kills its worker costs only itself.

    Returns (rows, failures, timed-out InChIKeys, InChIKeys whose worker died).
    """
    futures = [
        (inchikey, pool.schedule(split_lines, args=[[(inchikey, inchi)]], timeout=item_timeout))
        for inchikey, inchi in lines
    ]
    rows, failures, timed_out, crashed = [], [], [], []
    for inchikey, future in futures:
        try:
            item_rows, item_failures = future.result()
        except TimeoutError:
            timed_out.append(inchikey)
            continue
        except ProcessExpired as error:
            logger.warning(f"The worker splitting {inchikey} died ({error}); that record keeps its own key")
            crashed.append(inchikey)
            continue
        rows.extend(item_rows)
        failures.extend(item_failures)
    return rows, failures, timed_out, crashed


def write_inchi_components(
    unichem_structure_gz,
    gtopdb_ligands_tsv,
    pubchem_inchikeys_gz,
    outfile,
    carbon_free_outfile,
    parent_keys_outfile,
    processes,
    chunk_timeout=CHUNK_TIMEOUT_SECONDS,
    item_timeout=ITEM_TIMEOUT_SECONDS,
    *,
    max_crashed=MAX_CRASHED_INCHIS,
    split_lines=_split_lines,
):
    """Write the components of every multi-component InChI in UniChem's ``structure.tsv.gz``, GtoPdb's
    ``ligands.tsv`` and PubChem's ``CID-InChI-Key.gz`` to a TSV.

    Those are the three files clique InChIKeys come from (write_unichem_concords(), make_gtopdb_relations(),
    make_pubchem_inchikey_concord()), so every clique key has its InChI here, from the same release. None of them
    is enough alone: PubChem's lacked 1.6% of 2025dec11's clique keys, including 71,288 ChEMBL cliques, and UniChem's
    key differs from PubChem's own for 2.47 million CIDs (#1207). SMILES aren't used: the InChI is the exact string a
    clique's key hashes, while a source's SMILES may describe a different tautomer or charge.

    Columns are COMPONENTS_TSV_HEADER, one record per distinct InChIKey (see _multi_component_chunks()). An InChI RDKit can't split, that takes longer than ``item_timeout`` seconds, or
    whose worker dies is counted and left out, and a sample is logged; its record keeps its own key. More than
    ``max_crashed`` dead workers fail the rule (see MAX_CRASHED_INCHIS). Returns counts for the rule's metadata.

    The parent key of every standard InChI without carbon, single- or multi-component, is written to
    ``carbon_free_outfile`` (see _note_carbon_free()), sorted. The parent key of every standard InChI read is
    written to ``parent_keys_outfile``, gzipped, unsorted and with repeats: hundreds of millions of rows, too
    many to deduplicate in memory here. chemicalparent.build_conflation() reads both: it groups only parent keys in the
    second file and not in the first.

    Two guards keep this from taking the machine down, and both have done so without them:

    - **Bounded queue.** The pool gets processes * CHUNKS_IN_FLIGHT_PER_PROCESS chunks at a time. Feeding it the
      reader directly (``Pool.imap()``) queued the whole file -- reading is far faster than RDKit -- and on
      2026-11-10 that exhausted a 36 GB laptop.
    - **Timeouts that kill the worker.** RDKit's InChI parser can hang on a structure: up to 2026.9.1 it never
      returned on the pentafoil knot (CID 53389302), growing ~150 MB a minute while it ran. Being C++, it can't be
      interrupted from Python. pebble kills a worker whose chunk passes ``chunk_timeout``; that chunk is then
      re-run one InChI per task with ``item_timeout`` each, so only the hanging InChI is lost. A chunk whose worker
      dies instead (pebble raises ProcessExpired: a crash in RDKit's C++, or an out-of-memory kill) is re-run the
      same way, so only the InChI that kills its worker is lost.

    ``split_lines`` is the worker each task runs. It exists so a test can pass one that hangs or crashes: the workers are
    started with ``spawn``, so a monkeypatch made in the calling process never reaches them, and a test can't rely
    on RDKit hanging or crashing on any particular InChI.
    """
    ensure_parent_dir(outfile)
    counts = {
        "multi_component_inchis": 0,
        "component_rows": 0,
        "unparseable_inchis": 0,
        "timed_out_inchis": 0,
        "crashed_inchis": 0,
        "non_standard_inchis_skipped": 0,
        "non_v1_inchikeys_skipped": 0,
        "repeated_multi_component_inchis_skipped": 0,
    }
    carbon_free = set()
    failure_examples = []
    timeout_examples = []
    crash_examples = []
    ensure_parent_dir(parent_keys_outfile)
    with (
        open(outfile, "w", newline="") as outf,
        # Level 1: the keys are hashes, which barely compress, so a higher level costs minutes for little.
        gzip.open(parent_keys_outfile, "wt", compresslevel=1) as parent_keys_out,
        ProcessPool(max_workers=processes) as pool,
    ):
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(COMPONENTS_TSV_HEADER)
        parent_keys_out.write("\t".join(INCHI_PARENT_KEYS_TSV_HEADER) + "\n")
        inchis = chain(
            read_unichem_inchis(unichem_structure_gz),
            read_gtopdb_inchis(gtopdb_ligands_tsv),
            read_pubchem_inchis(pubchem_inchikeys_gz),
        )
        inchis = _note_carbon_free(_standard_only(inchis, counts), carbon_free, parent_keys_out)
        for batch in chunked(_multi_component_chunks(inchis, counts), processes * CHUNKS_IN_FLIGHT_PER_PROCESS):
            futures = [(lines, pool.schedule(split_lines, args=[lines], timeout=chunk_timeout)) for lines in batch]
            for lines, future in futures:
                try:
                    rows, failures = future.result()
                    timed_out, crashed = [], []
                except (TimeoutError, ProcessExpired) as error:
                    problem = "timed out" if isinstance(error, TimeoutError) else f"lost its worker ({error})"
                    logger.warning(f"A chunk of {len(lines):,} InChIs {problem}; re-running it one InChI at a time")
                    rows, failures, timed_out, crashed = _split_one_at_a_time(pool, lines, item_timeout, split_lines)
                writer.writerows(rows)
                counts["component_rows"] += len(rows)
                counts["multi_component_inchis"] += (
                    len({row[0] for row in rows}) + len(failures) + len(timed_out) + len(crashed)
                )
                counts["unparseable_inchis"] += len(failures)
                counts["timed_out_inchis"] += len(timed_out)
                counts["crashed_inchis"] += len(crashed)
                failure_examples.extend(failures[: max(0, MAX_FAILURE_EXAMPLES - len(failure_examples))])
                timeout_examples.extend(timed_out[: max(0, MAX_FAILURE_EXAMPLES - len(timeout_examples))])
                crash_examples.extend(crashed[: max(0, MAX_FAILURE_EXAMPLES - len(crash_examples))])
                if counts["crashed_inchis"] > max_crashed:
                    raise RuntimeError(
                        f"{counts['crashed_inchis']:,} InChIs lost their worker, more than the {max_crashed:,} "
                        f"allowed; the workers are failing, not a few InChIs. Examples: {crash_examples}"
                    )
    write_carbon_free_parent_keys(carbon_free, carbon_free_outfile)
    counts["carbon_free_parent_keys"] = len(carbon_free)
    if failure_examples:
        logger.warning(
            f"RDKit could not split {counts['unparseable_inchis']:,} InChIs; those records keep their own keys. "
            f"Examples: {failure_examples}"
        )
    if timeout_examples:
        logger.warning(
            f"{counts['timed_out_inchis']:,} InChIs took over {item_timeout}s to split and were left out; those "
            f"records keep their own keys. Examples: {timeout_examples}"
        )
    if crash_examples:
        logger.warning(
            f"{counts['crashed_inchis']:,} InChIs killed the worker splitting them and were left out; those records "
            f"keep their own keys. Examples: {crash_examples}"
        )
    logger.info(f"InChI components: {counts}")
    return counts


def read_component_decisions(filename):
    """Read the reviewed component list into {component parent key: "drop" or "keep"}.

    Raises on an unknown decision, a malformed key or a key listed twice, so a bad edit to the list fails loudly.
    """
    decisions = {}
    with open(filename, newline="") as inf:
        reader = csv.DictReader(inf, delimiter="\t")
        if reader.fieldnames != DECISIONS_TSV_HEADER:
            raise ValueError(f"{filename}: expected columns {DECISIONS_TSV_HEADER}, got {reader.fieldnames}")
        for row in reader:
            key = row["component_parent_key"]
            if INCHIKEY_PATTERN.match(key + "-N") is None:
                raise ValueError(f"{filename}: malformed component parent key {key!r}")
            if row["decision"] not in (DROP, KEEP):
                raise ValueError(f"{filename}: decision for {key} must be {DROP!r} or {KEEP!r}: {row['decision']!r}")
            if key in decisions:
                raise ValueError(f"{filename}: component {key} is listed twice")
            decisions[key] = row["decision"]
    return decisions


# Outcomes of resolve_parent() for one multi-component record.
RESOLVED = "resolved"  # exactly one distinct organic component is left: the record maps to it
EVERY_COMPONENT_DROPPED = "every_component_dropped"  # nothing is left, e.g. sodium chloride
INORGANIC_PARENT = "inorganic_parent"  # the one component left has no carbon, e.g. Mg2+ in magnesium sulfate
BLOCKED = "blocked"  # two or more components are left: a combination, co-crystal or metal complex

# A chemical element in a Hill formula: a capital, an optional lower-case letter, an optional count.
FORMULA_ELEMENT = re.compile(r"([A-Z][a-z]?)(\d*)")


def has_carbon(inchi):
    """Whether a standard InChI's formula layer contains carbon (``C``, not ``Cl``, ``Ca``, ``Co``, ...).

    Both ChemicalParent rules use it to leave inorganic structures alone: a salt maps only to a parent with carbon
    (resolve_parent()), and the charge states of a structure without carbon are never grouped
    (chemicalparent.group_cliques_by_parent_key()).
    """
    parts = inchi.split("/", 2)
    return len(parts) > 1 and any(element == "C" for element, _ in FORMULA_ELEMENT.findall(parts[1]))


def resolve_parent(components, decisions):
    """Return (outcome, parent key) for one multi-component record; the parent key is None unless RESOLVED.

    Components on the list as ``drop`` are removed. The record maps only when exactly one distinct component is
    left *and* it contains carbon. A bare inorganic ion left over is part of what the record is: magnesium sulfate,
    magnesium hydroxide and magnesium citrate are different drugs, and mapping each to the magnesium cation would
    merge them (PR #1214 review, 2026-11-18). Before this rule 87,149 of 4.75M salt parent keys mapped to a
    carbon-free parent -- metal cations, hydride, fluoride, phosphine. Such a record keeps its own key, as it does
    when nothing or several components are left. A carbon test needs no list of inorganic ions and only ever stops
    a mapping. Its cost: an inorganic hydrate (magnesium sulfate heptahydrate) no longer maps to its anhydrous salt,
    which is multi-component anyway and so was never this rule's target.

    :param components: the record's (component InChIKey, component InChI) pairs.
    :param decisions: from read_component_decisions().
    """
    remaining = {}
    for key, inchi in components:
        key = parent_key(key)
        if decisions.get(key) != DROP:
            remaining[key] = inchi
    if not remaining:
        return EVERY_COMPONENT_DROPPED, None
    if len(remaining) > 1:
        return BLOCKED, None
    ((key, inchi),) = remaining.items()
    if not has_carbon(inchi):
        return INORGANIC_PARENT, None
    return RESOLVED, key


def write_salt_parents(components_tsv, decisions_tsv, outfile):
    """Write ``salt parent key -> parent key`` for every multi-component record the reviewed list resolves.

    The salt is keyed by its own parent key (its InChIKey without the protonation block), so every charge state of
    the salt follows the mapping even when only one of them has a multi-component InChI in the sources; a component's
    parent key doesn't depend on which component carries the protons, so all of them resolve alike.

    Streams the components file one record at a time (write_inchi_components() writes a record's components on
    consecutive rows), so memory stays flat. Records are counted, and written, once per InChIKey, so the charge
    states of one salt give a row each; chemicalparent.load_salt_parents() checks repeats agree. Returns counts for
    the rule's metadata.
    """
    from src.createcompendia.chemicalparent import SALT_PARENTS_TSV_HEADER

    decisions = read_component_decisions(decisions_tsv)
    counts = {"records": 0, RESOLVED: 0, EVERY_COMPONENT_DROPPED: 0, INORGANIC_PARENT: 0, BLOCKED: 0}
    ensure_parent_dir(outfile)
    with open(components_tsv, newline="") as inf, open(outfile, "w", newline="") as outf:
        reader = csv.reader(inf, delimiter="\t")
        header = next(reader)
        if header != COMPONENTS_TSV_HEADER:
            raise ValueError(f"{components_tsv}: expected header {COMPONENTS_TSV_HEADER}, got {header}")
        writer = csv.writer(outf, delimiter="\t", lineterminator="\n")
        writer.writerow(SALT_PARENTS_TSV_HEADER)
        for inchikey, rows in groupby(reader, key=lambda row: row[0]):
            counts["records"] += 1
            outcome, parent = resolve_parent([(row[1], row[3]) for row in rows], decisions)
            counts[outcome] += 1
            if outcome == RESOLVED:
                writer.writerow([parent_key(inchikey), parent])
    logger.info(f"Salt parents: {counts}")
    return counts
