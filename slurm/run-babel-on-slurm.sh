#!/bin/bash

# The output directory of the build being run: config.yaml's output_directory, or the BABEL_CONFIG_OVERLAY file's
# when a variant build is being run (BABEL_CONFIG_OVERLAY=config/level-0.yaml bash slurm/run-babel-on-slurm.sh).
# The SLURM logs and efficiency reports go under it, so that a variant's never land among the main build's:
# slurm/config.yaml names babel_outputs/ for both, and a profile cannot read the overlay, so they are passed to
# Snakemake on the command line below, where they override the profile.
BABEL_OUTPUT_DIR=$(uv run python -c "from src.util import get_config; print(get_config()['output_directory'])") || exit 1
mkdir -p "$BABEL_OUTPUT_DIR/logs"

sbatch <<EOF
#!/bin/bash
#SBATCH --job-name=babel-${BABEL_VERSION:-current}
#SBATCH --output=$BABEL_OUTPUT_DIR/logs/sbatch-${BABEL_VERSION:-babel-current}.out
#SBATCH --error=$BABEL_OUTPUT_DIR/logs/sbatch-${BABEL_VERSION:-babel-current}.err
#SBATCH --time=${BABEL_TIMEOUT:-24:00:00}
#SBATCH --mem=16G
#SBATCH --nodes=1
#SBATCH --chdir=$PWD

# Notes:
# --chdir: Change the directory to whatever directory the sbatch job was
#          started from. So you should run: BABEL_VERSION=babel-1.14 bash slurm/run-babel-on-slurm.sh

source ~/.bashrc

# UV likes setting up a local .venv with the packages hardlinked in, but on Hatteras, project directories are on
# their own partitions and you can't create hardlinks across partition boundaries. So all Babel runs on Hatteras
# share a UV cache on their own partition.
export UV_CACHE_DIR="/projects/babel/runs/uv-cache/"

# Run Babel in a distributed fashion as defined in slurm/config.yaml profile
#
# Note that since Snakemake supports slurm executor plugin natively, submitting this as a SLURM batch
# job is not recommended since that will create an outer SLURM job running Snakemake which then
# submits inner SLURM jobs for workflow rules as specified in the profile. The recommended way
# is to run this directly on the login or head node. However, it might not be a good thing to have
# a long-running process on login/head nodes. So a good compromise is to still use the sbatch wrapper
# to submit the snakemake job but request minimal resources for the outer job as shown in this job script.

uv run snakemake --profile slurm \\
    --slurm-logdir $BABEL_OUTPUT_DIR/logs \\
    --slurm-efficiency-report-path $BABEL_OUTPUT_DIR/reports/slurm/slurm_efficiency_reports \\
    $@
snakemake_exit=\$?

if [ \$snakemake_exit -ne 0 ]; then
    report=$BABEL_OUTPUT_DIR/logs/error-report-${BABEL_VERSION:-babel-current}.md
    if uv run babel-slurm-errors ${BABEL_VERSION:-babel-current} --logs --markdown --logs-dir $BABEL_OUTPUT_DIR/logs > "\$report"; then
        echo "Error report written to \$report" >&2
    else
        echo "Warning: error report generation failed (exit \$?); partial output may be in \$report" >&2
    fi
fi

exit \$snakemake_exit

EOF
