# Babel documentation

This folder contains reference documentation for Babel, organized by audience.

## For Babel users — understanding and using outputs

| Document                               | Description                                                                                                                                                                                 |
|----------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [Understanding.md](./Understanding.md) | How Babel constructs cliques, chooses preferred identifiers and labels, sources descriptions and IC values, and what split/lumped cliques are. Also covers how to report incorrect cliques. |
| [DataFormats.md](./DataFormats.md)     | Compendium, synonym, and conflation file format specification.                                                                                                                              |
| [Conflation.md](./Conflation.md)       | What conflations are, how GeneProtein, DrugChemical and ChemicalParent conflation work, and when to use them.                                                                                |
| [Downloads.md](./Downloads.md)         | Where to download published Babel outputs and which formats are available.                                                                                                                  |

## For pipeline operators — running and deploying

| Document                             | Description                                                                             |
|--------------------------------------|-----------------------------------------------------------------------------------------|
| [RunningBabel.md](./RunningBabel.md) | Build instructions, configuration, Snakemake targets, and system requirements.          |
| [tools/README.md](./tools/README.md) | Developer tools under `src/tools/`: the source-impact report, the build-vs-build clique diff, the SLURM run analyzer, and the RDF-load estimator — plus the convention for writing a new one. Per-tool detail under [tools/](./tools/). |
| [Deployment.md](./Deployment.md)     | Release checklist and deployment instructions for Node Normalization and Name Resolver. |
| [Babel.ipynb](./Babel.ipynb)         | Interactive Jupyter notebook demonstrating what running Babel looks like.               |

## For contributors and maintainers

| Document                             | Description                                                                                                                                                                                                                              |
|--------------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [Architecture.md](./Architecture.md) | Source code layout, data-flow narrative, key data structures (concord files, compendium JSONL), and key patterns (factory pattern, TSVSQLiteLoader, union-find, Biolink Model integration).                                              |
| [BiolinkModel.md](./BiolinkModel.md) | How Babel uses the Biolink Model: clique types, the preferred identifier, which identifiers are dropped, where the version is set, and what to do when Biolink doesn't list a prefix. |
| [Development.md](./Development.md)   | Development workflow, how to obtain prerequisites, how to build individual compendia, known challenges, and ideas for improving the pipeline.                                                                                            |
| [checklists/StartingNewBuild.md](./checklists/StartingNewBuild.md) | What to check before starting a full build: which pull requests to land first, the per-release pins in `config.yaml`, the network and pipeline tests, a dry run, and the run directory. |
| [Testing.md](./Testing.md)           | Testing strategy: what to automate, recommended cadence by environment (per-PR, nightly, weekly, pre-release), GitHub Actions vs HPC self-hosted runner trade-offs, and other testing strategies worth considering.                      |
| [IngestCoverage.md](./IngestCoverage.md) | Where an identifier or a mapping is lost between a source and the compendia, which reports show it, and how to count what a source leaves out, with GO as the worked example. |
| [DuckDBChecks.md](./DuckDBChecks.md) | Declarative build audits: a YAML file of SQL over the build's Parquet tables plus the result it should have, and how a failing one fails the build. |
| [AgentInstructions.md](./AgentInstructions.md) | The `AGENTS.md` files for coding agents: why there are no `CLAUDE.md` files, how to add a directory-scoped one, and which Claude Code versions load them. |
| [NewIssue.md](./NewIssue.md)         | For reporters: how to file a useful issue, which repository it belongs in, how to fill in priority, impact and size, and how to track when it will be addressed.                                                                         |
| [Triage.md](./Triage.md)             | For developers: the triage checklist, how to embed automated tests (BabelTests) in an issue and check them, and sprint planning heuristics.                                                                                              |
| [FeedbackTriage.md](./FeedbackTriage.md) | Triaging reports from Translator's Feedback tracker in a coding-agent session in this repository: what stays in babel-validation and the private triage queue, setting up, and where BabelTests go at triage and at the fix. A working design. |
| [sources/README.md](./sources/)      | Per-source documentation: how Babel downloads, parses, types, and routes an individual upstream data source's identifiers, with one directory per source named by its CURIE prefix.                                                       |
| [biolink/README.md](./biolink/)      | Per-Biolink-class notes: how Babel represents (or deliberately does not represent) a Biolink class, and the modelling questions still open for it, starting with `ProteinFamily`.                                                        |
