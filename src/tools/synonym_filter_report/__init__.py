"""What `input_data/obsolete_synonyms.yaml` would remove from a finished build.

A thin CLI (:mod:`src.tools.synonym_filter_report.cli`, installed as
``babel-synonym-filter-report``) over :mod:`src.synonyms.report`, which works out what the filter
does to each clique, and :mod:`src.synonyms.blocklist`, which measures a CURIE blocklist against
that. See ``docs/tools/SynonymFilterReport.md``.
"""
