"""``babel-refresh-biolink-model`` — vendor a Biolink Model version and point config.yaml at it.

Downloads ``biolink-model.yaml``, ``predicate_mapping.yaml``, the Biolink prefix map and the model's
licence file for one release (or commit) into ``input_data/biolink_model/``, records their source and
SHA-256 in its ``manifest.yaml``, and sets ``config.yaml: biolink_version`` to match::

    uv run babel-refresh-biolink-model v4.6.0
    uv run babel-refresh-biolink-model 0123456789abcdef0123456789abcdef01234567

Then run the unit tests: tests that assert facts about the model (a class's ancestors or id_prefixes)
fail where the new version changed them.
"""

import argparse
import sys

from src.util import get_logger, get_repo_root
from src.utils.biolink_model import fetch_biolink_model_files, set_config_biolink_version, vendored_directory

logger = get_logger(__name__)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "biolink_version",
        help="A Biolink Model release tag (e.g. v4.6.0), or a 40-character commit SHA.",
    )
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="Leave config.yaml's biolink_version alone (the vendoring test then fails until it matches).",
    )
    args = parser.parse_args(argv)

    manifest = fetch_biolink_model_files(args.biolink_version)
    print(
        f"Vendored Biolink Model {manifest['biolink_version']} (commit {manifest['commit']}) into {vendored_directory()}"
    )
    if not args.no_config:
        config_path = get_repo_root() / "config.yaml"
        set_config_biolink_version(config_path, args.biolink_version)
        print(f'Set biolink_version: "{args.biolink_version}" in {config_path}')
    return 0


if __name__ == "__main__":
    sys.exit(main())
