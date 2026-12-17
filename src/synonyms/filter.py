import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

logger = logging.getLogger(__name__)

_instance: Optional["SynonymFilter"] = None


def get_synonym_filter() -> "SynonymFilter":
    global _instance, logger
    if _instance is None:
        # Deferred import: synonym_filter.py sits near the top of the module graph,
        # so we defer util to avoid triggering config loading at import time.
        from src.util import get_config, get_logger

        logger = get_logger(__name__)
        config = get_config()
        filter_file = Path(config.get("input_directory", "input_data")) / "obsolete_synonyms.yaml"
        _instance = SynonymFilter(filter_file)
    return _instance


@dataclass
class FilterEntry:
    """One entry of obsolete_synonyms.yaml. ``term`` is its ``label`` or ``pattern`` as written there."""

    term: str
    reason: str
    only_for_types: frozenset  # empty = applies to all Biolink types; non-empty = type-scoped
    sources_seen: list  # documentation only; records which upstream sources emit this term
    action: str = "remove"  # "remove" = drop term; "warn" = keep but log
    _exact: str | None = field(default=None, repr=False)  # lowercased label text
    _partial: bool = field(default=False, repr=False)  # True → substring match; False → whole-label
    _pattern: re.Pattern | None = field(default=None, repr=False)

    def matches(self, label_lower: str) -> bool:
        if self._pattern is not None:
            return bool(self._pattern.search(label_lower))
        if self._exact is not None:
            return self._exact in label_lower if self._partial else self._exact == label_lower
        return False


class SynonymFilter:
    """Filter obsolete labels and synonyms from Babel output.

    Loaded from input_data/obsolete_synonyms.yaml. Each entry carries its own action:

    action="remove" (default): drop the term — should_suppress() returns True and the caller skips it.
    action="warn":             keep the term but log a warning — should_suppress() returns False.

    A warning is always emitted on match so build logs are searchable regardless of action.

    A "remove" entry takes a name out of both outputs: the label of the identifier that carries it is
    blanked in the compendium, and the name is left out of the synonym file. The exception is a clique
    whose every label is one the filter removes ("dwarfism, Levi type", MONDO:0007479, which no source
    calls anything else). Blanking those would leave Node Normalization returning an identifier with no
    name at all, so the clique keeps its labels and a preferred name in the compendium
    (NodeFactory.apply_labels(), choose_preferred_name()), and write_compendium() instead writes no
    synonym document for it, so Name Resolver doesn't offer it. That is what blocking the CURIE in Name
    Resolver used to do, without a list of CURIEs to keep up to date. Each compendium's metadata counts
    these cliques (cliques_hidden_from_synonyms), and `babel-synonym-filter-report` lists them: they are
    the ones only an upstream rename can bring back.

    An entry's `pattern` should anchor on word boundaries. A bare substring is rarely what is meant:
    "cretin" is also in "secretin", and "retard" in "growth retardation" and "flame retardant".
    """

    def __init__(self, filter_file: Path):
        self._entries: list[FilterEntry] = []
        self.filtered_count: int = 0
        self.filtered_by_source: dict[str, int] = {}
        self._load(filter_file)

    def _load(self, path: Path) -> None:
        if not path.exists():
            logger.warning(f"SynonymFilter: filter file not found at {path}; no labels will be filtered.")
            return
        with open(path) as f:
            data = yaml.safe_load(f) or {}
        for raw in data.get("obsolete_synonyms", []):
            reason = raw.get("reason", "(no reason given)")
            only_for_types = frozenset(raw.get("only_for_types", []))
            sources_seen = raw.get("sources_seen", [])
            partial = bool(raw.get("partial", False))
            action = raw.get("action", "remove")
            if action not in ("remove", "warn"):
                logger.warning(f"SynonymFilter: invalid action {action!r} in {path}; defaulting to 'remove'")
                action = "remove"
            if "label" in raw and "pattern" in raw:
                logger.warning(
                    f"SynonymFilter: entry in {path} has both 'label' and 'pattern'; 'label' will be used: {raw!r}"
                )
            if "label" in raw:
                self._entries.append(
                    FilterEntry(
                        term=raw["label"],
                        reason=reason,
                        only_for_types=only_for_types,
                        sources_seen=sources_seen,
                        action=action,
                        _exact=raw["label"].lower(),
                        _partial=partial,
                    )
                )
            elif "pattern" in raw:
                self._entries.append(
                    FilterEntry(
                        term=raw["pattern"],
                        reason=reason,
                        only_for_types=only_for_types,
                        sources_seen=sources_seen,
                        action=action,
                        _pattern=re.compile(raw["pattern"], re.IGNORECASE),
                    )
                )
            else:
                logger.warning(
                    f"SynonymFilter: skipping malformed entry in {path} (no 'label' or 'pattern' key): {raw!r}"
                )
        logger.info(f"SynonymFilter: loaded {len(self._entries)} entries from {path}")

    def should_suppress(self, label: str, source: str, node_types: list | None = None) -> bool:
        """Return True if label matches a 'remove' entry; False if it matches a 'warn' entry or no entry.

        A warning is always emitted on any match so build logs are searchable and the
        originating data source can be identified and reported.

        label:      the label or synonym text to check.
        source:     human-readable description of where the label came from (e.g. "UMLS labels file").
        node_types: full Biolink ancestor list for the node (most-specific first), used to honour
                    type-scoped filter entries (only_for_types in the YAML).  Pass None to skip
                    type-scope gating — entries with an empty only_for_types will still match.
                    Always pass `NodeFactory.get_ancestors(node_type)` here, not `[node_type]` —
                    a bare single-element list breaks any type-scoped entry that matches on a
                    parent type rather than the exact leaf type.
        """
        entry = self.match(label, node_types)
        if entry is None:
            return False
        logger.warning(f"Obsolete label '{label}' (reason: {entry.reason}) found in {source}; action={entry.action}")
        self.filtered_count += 1
        self.filtered_by_source[source] = self.filtered_by_source.get(source, 0) + 1
        return entry.action == "remove"

    @property
    def entries(self) -> tuple[FilterEntry, ...]:
        """The file's entries, in the order they are tried."""
        return tuple(self._entries)

    def applies_to(self, node_types: list) -> bool:
        """Return True if any entry could match a name of a node with these types (see should_suppress())."""
        return any(
            not entry.only_for_types or any(t in entry.only_for_types for t in node_types) for entry in self._entries
        )

    def removes(self, label: str, node_types: list | None = None) -> bool:
        """Return True if label matches a 'remove' entry: should_suppress() without the log line or the count."""
        entry = self.match(label, node_types)
        return entry is not None and entry.action == "remove"

    def match(self, label: str, node_types: list | None = None) -> FilterEntry | None:
        """Return the first entry that matches label for a node of these types, or None.

        Unlike should_suppress(), this neither logs nor counts, so it can be asked about a name
        that has already been through should_suppress() (write_compendium() asks it whether a
        clique's chosen name is itself a filtered one) and by a report that only wants to know what
        the filter would do. node_types is as for should_suppress().
        """
        if not label:
            return None
        label_lower = label.lower()
        for entry in self._entries:
            # Type-scoped check: skip entries whose only_for_types doesn't overlap this node's types.
            # When node_types=None we don't know the type, so we skip scoped entries to avoid false positives.
            if entry.only_for_types and (node_types is None or not any(t in entry.only_for_types for t in node_types)):
                continue
            if entry.matches(label_lower):
                return entry
        return None
