"""Compare how a set of CURIEs normalizes on several NodeNorm deployments, for answering a duplicate-node report.

A report that "these show up as separate results" is answered by asking what each deployment serves for each
CURIE, with and without conflation; which of the resulting cliques are distinct; and how the
distinct cliques' InChIKeys relate, since that usually names the cause (see :mod:`src.model.inchikeys` and
``docs/issues/AGENTS.md``). This module turns the services' responses into that comparison and renders it
as Markdown, with a Babel Explorer link and a draft ``babel_tests`` block to start the issue's tests from.

It does no network access itself: ``src/tools/compare_resolution/cli.py`` fetches with
:mod:`src.utils.translator_services` and passes the responses in, so everything here is testable offline.
"""

import itertools
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field

from src.model.inchikeys import InchikeyRelation, classify_inchikey_pair, is_inchikey
from src.util import Text

# Prefixes whose members are listed for each clique by default. They are the ones that decided today's
# chemical duplicate reports: a GTOPDB ligand in the wrong clique carries the drug's name with it (#1206),
# and a drug's MESH and DRUGBANK identifiers have no structure of their own, so they show which of two
# structures the sources attached the drug to (#1208).
DEFAULT_HIGHLIGHT_PREFIXES = ("GTOPDB", "MESH", "DRUGBANK")

# Order in which relations are "most alike", used to pick one relation for two cliques that carry several
# InChIKeys each (a few cliques do; #1068).
_RELATION_ORDER = list(InchikeyRelation)

# Relations that don't by themselves tie two cliques together: any two unrelated chemicals have one of these.
_UNRELATED_RELATIONS = (InchikeyRelation.DIFFERENT_SKELETON, InchikeyRelation.MISSING)

# A sign that is part of a chemical's name rather than punctuation: one that ends a bracket or the label, as in
# "(+)-epicatechin", "iron(3+)" and "Na+". A hyphen or plus anywhere else ("5-fluorouracil", "a + b") is
# punctuation. Each is replaced by a word, so that it survives dropping everything but letters and digits.
_SIGNS = (
    (re.compile(r"±|\+\s*/?\s*[-\u2212](?=\s*(?:[)\]]|$))"), " plusminus "),
    (re.compile(r"\+(?=\s*(?:[)\]]|$))"), " plus "),
    (re.compile(r"[-\u2212](?=\s*(?:[)\]]|$))"), " minus "),
)


@dataclass(frozen=True)
class CliqueSummary:
    """The parts of a NodeNorm result that matter when comparing cliques."""

    leader: str
    label: str
    biolink_type: str
    size: int
    inchikeys: tuple[str, ...]
    highlighted: tuple[str, ...]
    members: tuple[str, ...] = ()


@dataclass
class InstanceResult:
    """What one NodeNorm deployment serves for each CURIE, without and with conflation.

    ``unconflated`` has GeneProtein and DrugChemical conflation both off, so it shows the cliques Babel built;
    ``conflated`` has both on, which is what a BabelTest sees unless it has a ``conflations=`` parameter.
    ``error`` is set, and both maps are empty, when the deployment could not be queried.
    """

    target: str
    babel_version: str | None = None
    error: str | None = None
    unconflated: dict[str, CliqueSummary | None] = field(default_factory=dict)
    conflated: dict[str, CliqueSummary | None] = field(default_factory=dict)


@dataclass(frozen=True)
class FailedNameSearch:
    """A ``--name`` search that NameRes didn't answer, so the report may be missing cliques with that name."""

    name: str
    target: str
    error: str


def summarize_clique(result: dict | None, highlight_prefixes=DEFAULT_HIGHLIGHT_PREFIXES) -> CliqueSummary | None:
    """Reduce one ``get_normalized_nodes`` value to a :class:`CliqueSummary`; ``None`` stays ``None``.

    Members are de-duplicated: the Redis NodeNorm deployments (dev and exp) repeat a conflated clique's members
    once for each CURIE in the request that belongs to it. ``highlight_prefixes`` match in any case.
    """
    if not result:
        return None
    members = list(dict.fromkeys(eq["identifier"] for eq in result.get("equivalent_identifiers", [])))
    # get_prefix_or_none() returns the prefix in upper case, whatever its case in the CURIE (DrugCentral).
    highlighted = {prefix.upper() for prefix in highlight_prefixes}
    types = result.get("type") or [""]
    return CliqueSummary(
        leader=result["id"]["identifier"],
        label=result["id"].get("label", ""),
        biolink_type=types[0],
        size=len(members),
        inchikeys=tuple(m for m in members if Text.get_prefix_or_none(m) == "INCHIKEY"),
        highlighted=tuple(m for m in members if Text.get_prefix_or_none(m) in highlighted),
        members=tuple(members),
    )


def summarize_instance(
    target: str,
    babel_version: str | None,
    curies: list[str],
    raw_unconflated: dict,
    raw_conflated: dict,
    highlight_prefixes=DEFAULT_HIGHLIGHT_PREFIXES,
) -> InstanceResult:
    """Build an :class:`InstanceResult` from one deployment's two ``get_normalized_nodes`` responses."""
    return InstanceResult(
        target=target,
        babel_version=babel_version,
        unconflated={c: summarize_clique(raw_unconflated.get(c), highlight_prefixes) for c in curies},
        conflated={c: summarize_clique(raw_conflated.get(c), highlight_prefixes) for c in curies},
    )


def relate_cliques(a: CliqueSummary, b: CliqueSummary) -> InchikeyRelation:
    """How two cliques' structures relate: the most alike relation over every pair of their InChIKeys.

    A malformed InChIKey is passed over, and listed by :func:`malformed_inchikeys`: bad source data is what this
    report looks into, so it must not stop the report being written.
    """
    relations = [
        classify_inchikey_pair(x, y) for x in filter(is_inchikey, a.inchikeys) for y in filter(is_inchikey, b.inchikeys)
    ]
    return min(relations, key=_RELATION_ORDER.index, default=InchikeyRelation.MISSING)


def malformed_inchikeys(cliques: list[CliqueSummary]) -> list[tuple[str, str]]:
    """Each ``INCHIKEY`` member that doesn't parse as an InChIKey, with the leader of the clique it is in."""
    return [(key, clique.leader) for clique in cliques for key in clique.inchikeys if not is_inchikey(key)]


def distinct_cliques(summaries: dict[str, CliqueSummary | None]) -> list[CliqueSummary]:
    """The different cliques among the CURIEs' results, in the order the CURIEs were given."""
    seen = {}
    for summary in summaries.values():
        if summary and summary.leader not in seen:
            seen[summary.leader] = summary
    return list(seen.values())


def shared_identifiers(cliques: list[CliqueSummary]) -> dict[str, list[str]]:
    """Identifiers that are members of more than one of these cliques, with the leaders of those cliques.

    NodeNorm serves only one clique per identifier, so a shared identifier means two compendia both claim it
    and NodeNorm picks one arbitrarily. That breaks Babel's rule that compendia never share an identifier,
    and is the signature of a UMLS CUI typed T116 sitting in both Protein and a chemical compendium (#308).

    Only the Redis deployments (dev, exp) show this. NodeNorm ES (ci, test, prod) returns the identifier in one
    clique and leaves it out of the other, so an empty result there says nothing: pregabalin's
    ``MESH:D000069583`` is in both ``CHEBI:64356`` and ``UMLS:C0657912`` on dev, and only the second on test.
    """
    holders: dict[str, list[str]] = {}
    for clique in cliques:
        for member in clique.members:
            holders.setdefault(member, []).append(clique.leader)
    return {member: leaders for member, leaders in holders.items() if len(leaders) > 1}


def _normalize_label(label: str) -> str:
    """Reduce a label to its letters and digits, in any script, and the signs that are part of a name.

    Greek letters and signs are kept because they tell substances apart: α- and β-tocopherol, (+)- and
    (-)-epicatechin. NFKC first folds the different encodings of one character, such as superscript digits.
    """
    label = unicodedata.normalize("NFKC", label).casefold()
    for sign, word in _SIGNS:
        label = sign.sub(word, label)
    return "".join(character for character in label if character.isalnum())


def _same_label(a: str, b: str) -> bool:
    """Whether two labels are the same name. A missing label is no evidence, so it matches nothing."""
    normalized = _normalize_label(a)
    return bool(normalized) and normalized == _normalize_label(b)


def same_label_curies(lookup_hits: list[dict], name: str) -> list[str]:
    """The CURIEs of NameRes hits whose preferred label is ``name``, ignoring case and punctuation.

    These are the "same name, separate result" nodes a duplicate report is about. A hit whose label only
    contains the name ("ruxolitinib phosphate") is a different substance and is left out.
    :func:`_normalize_label` says which characters count.
    """
    return [hit["curie"] for hit in lookup_hits if _same_label(hit.get("label", ""), name)]


def instance_disagreements(instances: list[InstanceResult], curies: list[str]) -> dict[str, dict[str, str | None]]:
    """For each CURIE whose (unconflated) clique leader differs between deployments, the leader on each one."""
    reachable = [i for i in instances if not i.error]
    disagreements = {}
    for curie in curies:
        leaders = {i.target: (i.unconflated[curie].leader if i.unconflated.get(curie) else None) for i in reachable}
        if len(set(leaders.values())) > 1:
            disagreements[curie] = leaders
    return disagreements


def draft_babel_tests(same_groups: list[list[str]], different_groups: list[list[str]], resolving: list[str]) -> str:
    """A ``babel_tests`` YAML block: ``ResolvesWith`` for each same group, ``DoesNotResolveWith`` for each
    different group, and a ``Resolves`` guard for every CURIE in ``resolving``.

    It is a starting point. Before it goes in an issue, check each group says what the *fix* should
    produce, and run it with babel-validation (``docs/issues/AGENTS.md``).
    """
    lines = ["babel_tests:"]
    for key, groups in (("ResolvesWith", same_groups), ("DoesNotResolveWith", different_groups)):
        if groups:
            lines.append(f"  {key}:")
            lines += [f"    - [{', '.join(repr(c) for c in group)}]" for group in groups]
    if resolving:
        lines.append("  Resolves:")
        lines.append(f"    - [{', '.join(repr(c) for c in resolving)}]")
    return "\n".join(lines) + "\n"


def _cell(values) -> str:
    return ", ".join(f"`{v}`" for v in values) if values else ""


def _render_relations(instance: InstanceResult, cliques: list[CliqueSummary]) -> list[str]:
    """Say how each pair of separate cliques relates, counting rather than listing the pairs nothing ties together.

    A shared skeleton, the same label, or being joined by conflation ties a pair together. Without the rest left
    out, comparing several drugs at once would list every drug against every other.
    """
    conflated_leader = {
        summary.leader: instance.conflated[curie].leader
        for curie, summary in instance.unconflated.items()
        if summary and instance.conflated.get(curie)
    }
    out = ["How the separate cliques' structures relate:", ""]
    unrelated = 0
    for a, b in itertools.combinations(cliques, 2):
        relation = relate_cliques(a, b)
        joined = a.leader in conflated_leader and conflated_leader.get(a.leader) == conflated_leader.get(b.leader)
        if relation in _UNRELATED_RELATIONS and not joined and not _same_label(a.label, b.label):
            unrelated += 1
            continue
        note = "; joined by conflation" if joined else ""
        out.append(f"- `{a.leader}` and `{b.leader}`: {relation.value}{note}")
    if unrelated:
        pairs = "1 more pair shares" if unrelated == 1 else f"{unrelated} more pairs share"
        out.append(f"- ({pairs} no skeleton, label or conflation, so left out)")
    return out + [""]


def _render_instance(instance: InstanceResult, curies: list[str], highlight_prefixes) -> list[str]:
    version = f"Babel {instance.babel_version}" if instance.babel_version else "Babel version unknown"
    out = [f"## {instance.target} ({version})", ""]
    if instance.error:
        return out + [f"Could not query this instance: {instance.error}", ""]
    out += [
        f"| CURIE | Clique | Label | Type | Size | InChIKey | {', '.join(highlight_prefixes)} | With conflation |",
        "|---|---|---|---|---:|---|---|---|",
    ]
    for curie in curies:
        summary = instance.unconflated.get(curie)
        conflated = instance.conflated.get(curie)
        if not summary:
            out.append(f"| `{curie}` | does not normalize | | | | | | |")
            continue
        if not conflated:
            with_conflation = "does not normalize"
        elif conflated.leader != summary.leader:
            with_conflation = f"joins `{conflated.leader}` ({conflated.size} IDs)"
        elif conflated.size != summary.size:
            with_conflation = f"same leader, {conflated.size} IDs"
        else:
            with_conflation = "unchanged"
        out.append(
            f"| `{curie}` | `{summary.leader}` | {summary.label} | {summary.biolink_type} | {summary.size} "
            f"| {_cell(summary.inchikeys)} | {_cell(summary.highlighted)} | {with_conflation} |"
        )
    out.append("")
    cliques = distinct_cliques(instance.unconflated)
    missing = sum(1 for curie in curies if not instance.unconflated.get(curie))
    if not cliques:
        out += ["None of these CURIEs normalize.", ""]
    elif len(cliques) > 1:
        out += _render_relations(instance, cliques)
    elif missing:
        do = "does" if missing == 1 else "do"
        out += [f"{missing} of these {len(curies)} CURIEs {do} not normalize; the rest are in one clique.", ""]
    else:
        out += ["All of these CURIEs are in one clique.", ""]
    shared = shared_identifiers(cliques)
    if shared:
        out += ["Identifiers in more than one of these cliques (two compendia claim them; see #308):", ""]
        out += [f"- `{member}`: {_cell(leaders)}" for member, leaders in shared.items()] + [""]
    malformed = malformed_inchikeys(cliques)
    if malformed:
        out += ["Malformed InChIKeys, left out of the comparison:", ""]
        out += [f"- `{key}` in `{leader}`" for key, leader in malformed] + [""]
    return out


def render_report(
    curies: list[str],
    instances: list[InstanceResult],
    explorer_url: str,
    same_groups: list[list[str]],
    different_groups: list[list[str]],
    highlight_prefixes=DEFAULT_HIGHLIGHT_PREFIXES,
    failed_searches: Sequence[FailedNameSearch] = (),
) -> str:
    """Render the whole comparison as Markdown.

    ``failed_searches`` go at the top: they mean the CURIEs compared may not be all there are to compare.
    """
    out = [
        f"# How {len(curies)} CURIEs normalize",
        "",
        f"[Compare them in Babel Explorer]({explorer_url}). The tables below are without "
        "conflation; the last column shows where GeneProtein and DrugChemical conflation move a CURIE.",
        "",
    ]
    if failed_searches:
        out += ["## Name searches that failed", "", "Cliques with these names may be missing from this report.", ""]
        out += [f"- `{f.name}` on {f.target}: {f.error}" for f in failed_searches] + [""]
    for instance in instances:
        out += _render_instance(instance, curies, highlight_prefixes)
    disagreements = instance_disagreements(instances, curies)
    if disagreements:
        out += ["## Instances disagree", ""]
        for curie, leaders in disagreements.items():
            out.append(f"- `{curie}`: " + "; ".join(f"{t} → `{leader}`" for t, leader in leaders.items()))
        out.append("")
    resolving = [c for c in curies if any(i.unconflated.get(c) for i in instances if not i.error)]
    out += [
        "## Draft BabelTests",
        "",
        "Edit before use: assert what the fix should produce. BabelTests run with both conflations on, so they "
        "see the last column of the tables above; add `conflations=none` to a line to test the cliques instead. "
        "Run the block with babel-validation before posting.",
        "",
        "```yaml",
        draft_babel_tests(same_groups, different_groups, resolving).rstrip("\n"),
        "```",
        "",
    ]
    return "\n".join(out)
