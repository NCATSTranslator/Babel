#!/usr/bin/env python
"""Assemble the disease intermediates today's code would build, but with EFO's publication xrefs still in.

``replay_drop_pmid_xrefs.py`` measures what dropping those rows does, so it needs a ``concords/EFO`` that still has
them, and a build made with the exclusion has none. An older build has them, but also has an older choice of EFO
classes and of which ones are concorded through hasDbXref. This takes a finished build's ``intermediate/disease/`` and
redoes, with the production functions, the files that depend on EFO:

  - ``ids/EFO`` and ``concords/EFO``, from ``efo.owl``, as built today except that only MP is excluded;
  - ``concords/ORDO_legacy``, ``EFO_label`` and ``GARD_label``, in that order, since each label concord reads every
    concord before it;
  - ``concords/Manual``, from ``input_data/manual_concords/disease.txt``, whose rows for EFO classes change between builds;
  - ``concords/HP``, minus its publication rows, in case the build predates ``HP_XREF_IGNORE_PREFIXES`` dropping them.

Everything else is copied, with ``umls/mesh_ownership.tsv`` if the build has one. ``EFO_label`` is built once, from the
concord that still has the publication rows. That is the same file the exclusion would give: it skips an EFO disease
class that another concord names, and disease classes never write an xref row (``EFO_EXACT_MATCH_ONLY_TYPES``).

Usage, with the ``babel_downloads`` the build was made from::

    uv run python docs/sources/EFO/pmid-xrefs/scripts/assemble_current_inputs.py <intermediate> <downloads> <outdir>
"""

import argparse
import shutil
import sys
from pathlib import Path

# Allow running this script directly from a checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[5]))

from src.createcompendia import diseasephenotype  # noqa: E402
from src.datahandlers import efo, orphanet  # noqa: E402
from src.model.intermediates import parse_concord_line  # noqa: E402
from src.prefixes import MP  # noqa: E402
from src.util import Text, get_config  # noqa: E402


def names_publication(line):
    """True if either end of a concord row is a publication, by the list the build drops."""
    fields = line.rstrip("\n").split("\t")
    return any(
        (Text.get_prefix_or_none(curie) or "") in diseasephenotype.PUBLICATION_XREF_PREFIXES
        for curie in (fields[0], fields[-1])
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("intermediate", type=Path, help="A finished build's intermediate/ directory.")
    parser.add_argument("downloads", type=Path, help="The babel_downloads/ directory that build read.")
    parser.add_argument("outdir", type=Path, help="Where to write the assembled intermediate/; must not exist.")
    args = parser.parse_args(argv)
    config = get_config()

    ids, concords = args.outdir / "disease" / "ids", args.outdir / "disease" / "concords"
    ids.mkdir(parents=True)
    concords.mkdir()
    ownership = args.intermediate / "umls" / "mesh_ownership.tsv"
    if ownership.exists():
        (args.outdir / "umls").mkdir()
        shutil.copy(ownership, args.outdir / "umls")

    for name in config["disease_ids"]:
        if name != "EFO":
            shutil.copy(args.intermediate / "disease" / "ids" / name, ids)
    rebuilt = {"EFO", "Manual", "ORDO_legacy", "EFO_label", "GARD_label"}
    for name in [*config["disease_concords"], "MONDO_close"]:
        if name not in rebuilt:
            shutil.copy(args.intermediate / "disease" / "concords" / name, concords)

    # As rule disease_manual_concord does: every line but blanks and '#' comments.
    manual = "input_data/manual_concords/disease.txt"
    with open(manual) as inf, open(concords / "Manual", "w") as outf:
        for line_number, line in enumerate(inf, start=1):
            if line.strip() and not line.lstrip().startswith("#"):
                outf.write("\t".join(parse_concord_line(line, manual, line_number)) + "\n")

    hp_rows = (concords / "HP").read_text().splitlines(keepends=True)
    kept = [row for row in hp_rows if not names_publication(row)]
    (concords / "HP").write_text("".join(kept))
    print(f"HP: dropped {len(hp_rows) - len(kept)} publication rows of {len(hp_rows)}")

    owl = str(args.downloads / "EFO" / "efo.owl")
    diseasephenotype.write_efo_ids(owl, str(ids / "EFO"))
    efo.make_concords(
        owl,
        str(ids / "EFO"),
        str(concords / "EFO"),
        excluded_target_prefixes=[MP],
        exact_match_only_types=diseasephenotype.EFO_EXACT_MATCH_ONLY_TYPES,
    )
    orphanet.write_legacy_concord(str(ids / "ORDO"), str(concords / "ORDO_legacy"))

    def pool(key):
        prefixes = config[key]
        return [str(ids / p) for p in prefixes], [str(args.downloads / p / "labels") for p in prefixes]

    def concords_except(*skipped):
        return [str(concords / name) for name in config["disease_concords"] if name not in skipped]

    diseasephenotype.build_efo_label_concord(
        str(ids / "EFO"),
        str(args.downloads / "EFO" / "labels"),
        *pool("disease_efo_label_match_prefixes"),
        concords_except("EFO_label", "GARD_label"),
        "input_data/efo_label_badxrefs.txt",
        str(concords / "EFO_label"),
        str(concords / "metadata-EFO_label.yaml"),
    )
    diseasephenotype.build_gard_label_concord(
        str(args.downloads / "GARD" / "labels"),
        *pool("disease_gard_label_match_prefixes"),
        concords_except("GARD_label"),
        str(concords / "GARD_label"),
        str(concords / "metadata-GARD_label.yaml"),
    )
    for path in sorted(p for p in concords.iterdir() if not p.name.startswith("metadata")):
        with open(path) as inf:
            print(f"{path.name}: {sum(1 for _ in inf)} rows")


if __name__ == "__main__":
    main()
