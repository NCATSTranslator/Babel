# Vendored Biolink Model

The files Babel reads from the [Biolink Model](https://github.com/biolink/biolink-model), for the
version `config.yaml: biolink_version` names, copied byte for byte from that release's tag:

- `biolink-model.yaml` and `attributes.yaml`, which it imports: the schema a bmt Toolkit is built
  from.
- `predicate_mapping.yaml`: loaded by the Toolkit too.
- `biolink-model-prefix-map.json`: the prefix map that turns IRIs into CURIEs
  (`get_biolink_prefix_map()`).
- `manifest.yaml`: the release and when it was published, the commit its tag pointed to and when
  it was made, each file's path in the biolink-model repository, and each file's SHA-256.

With these here, a build and the unit tests need no access to GitHub for the Biolink Model.
`src/utils/biolink_model.py` explains why they are vendored rather than taken from the
`biolink-model` PyPI package.

## Licence

The Biolink Model is licensed under the Apache License 2.0. `LICENSE` is the model's own licence
file, which from 4.6.0 on is the licence's full text; earlier releases ship only the short notice,
so `LICENSE-2.0.txt` keeps the full text beside it whichever release is vendored. The files are
unmodified.

Before 4.6.0 the model's repository disagreed with itself: its `pyproject.toml`, and so the PyPI
package, said MIT, and `biolink-model.yaml`'s own `license:` field said CC0, while `LICENSE` was
Apache-2.0, as [biolink/biolink-model#920](https://github.com/biolink/biolink-model/issues/920)
decided. [biolink/biolink-model#1875](https://github.com/biolink/biolink-model/issues/1875) made all
three say Apache-2.0.

## Updating

Don't edit these files by hand. To move to another release, or to a commit:

```bash
uv run babel-refresh-biolink-model v4.6.0
uv run pytest -m unit
```

The command replaces the files and the manifest and sets `config.yaml: biolink_version`.
`tests/test_biolink_model_vendoring.py` fails when the two disagree, or when a file no longer
matches its SHA-256. A weekly network test fails when Biolink publishes a release newer than the one
vendored here. See [`docs/tools/RefreshBiolinkModel.md`](../../docs/tools/RefreshBiolinkModel.md).
