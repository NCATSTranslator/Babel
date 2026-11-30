"""``babel-tests`` — check, run and import the BabelTest files in ``tests/babel_tests/``.

The files are read by :mod:`src.model.babel_test_files` and run by :mod:`src.reports.babel_tests`,
which is also what the build's ``run_babel_tests`` rule calls; ``cli.py`` only chooses what to run
them against and prints the result. See ``docs/tools/BabelTests.md``.
"""
