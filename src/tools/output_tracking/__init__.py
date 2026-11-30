"""``babel-check-pr`` — does this pull request say what it does to Babel's output?

A pull request is tested alone, and the pipeline only runs whole at a full build, so a pull request
that can change the output has to leave something the next build can be checked against: a
BabelTest file, or a file of its own under ``releases/unreleased/``. ``check.py`` decides whether it has;
``cli.py`` collects the changed files and the pull request's number, body and labels, from the
GitHub Actions event or from ``gh``. The rule itself is in ``docs/PullRequests.md``.

Like ``slurm``, this is self-contained and not a frontend over ``src/``: it reads a pull request,
not Babel data. The one thing it shares, the BabelTest file reader, is in
``src/model/babel_test_files.py``.
"""
