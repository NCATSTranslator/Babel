# Which bad-xref rows still match a concord

Every build writes `reports/manual_overrides.tsv`: for each row of a bad-xref list, whether any
concord row still wrote its pair ([`releases/ARTIFACTS.md`](../../../releases/ARTIFACTS.md)). The
release review removes the rows that matched nothing
([`releases/README.md`](../../../releases/README.md)).
[`scripts/replay_bad_xref_matches.py`](scripts/replay_bad_xref_matches.py) writes the same report
for a build made before the compendium rules did. It replays only the matching, the way each
pipeline's build does, over a build's `intermediate/`. Its docstring says how each list is matched,
and what happens when a concord is missing.

## Against 2026jul22

[`2026jul22.tsv`](2026jul22.tsv) is the script run over 2026jul22's concords, with the bad-xref
lists as they were at the commit that last wrote the file (`git log` on it), not as 2026jul22 had
them. So it reports on rows that build never applied, such as every row of `efo_badxrefs.txt`, and
goes out of date whenever a list changes. Regenerate it, as below, before acting on it.

That is why it lives here and not in `releases/2026jul22/reports/manual_overrides.tsv`. A release
directory holds what that build wrote, or something regenerated from that build's own files
([`releases/ARTIFACTS.md`](../../../releases/ARTIFACTS.md)), and this file has newer lists in it.
From the next build on, the build's own report replaces it, and that build's release note deletes
this file ([`releases/README.md`](../../../releases/README.md)).

To regenerate it, point the script at a complete copy of the build's `intermediate/`. The script
reads only the concords of the disease, anatomy, chemicals and process pipelines, about 260 MB in
2026jul22, so a directory holding just those `<pipeline>/concords/` folders will do:

```bash
uv run python docs/manual-overrides/bad-xref-matches/scripts/replay_bad_xref_matches.py \
    path/to/2026jul22/intermediate docs/manual-overrides/bad-xref-matches/2026jul22.tsv
```

[`scripts/tests/`](scripts/tests/) checks that a list whose concords are missing is left out
rather than reported as unmatched.
