#!/usr/bin/env bash
# Run once per assembly in a fresh output directory.
set -euo pipefail
umask 077

fail() { echo "$*" >&2; exit 1; }
: "${GENOME_FASTA:?set GENOME_FASTA}" "${OUTDIR:?set OUTDIR}"
DB_NAME=${DB_NAME:-repeatdatabase}
[[ $DB_NAME =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]*$ ]] || fail "Invalid DB_NAME"
[[ -f $GENOME_FASTA && -r $GENOME_FASTA && -s $GENOME_FASTA ]] || fail "Missing or empty genome FASTA"
genome=$(realpath -e -- "$GENOME_FASTA")

threads=12
if [[ -n ${SLURM_JOB_ID:-} && -z ${SLURM_CPUS_PER_TASK:-} ]]; then
  threads=1
fi
for limit in "${THREADS:-12}" "${SLURM_CPUS_PER_TASK:-12}"; do
  [[ $limit =~ ^[1-9][0-9]{0,8}$ ]] || fail "Invalid CPU budget"
  if (( limit < threads )); then threads=$limit; fi
done
if [[ -z ${BIO_ENV:-} ]]; then
  BIO_ENV=$(potato-bio-run find --unique BuildDatabase RepeatModeler RepeatMasker famdb.py)
fi

mkdir -p -- "$OUTDIR"
cd -P -- "$OUTDIR"
# The upstream Perl tools interpolate paths into shell commands.
[[ $PWD =~ ^[a-zA-Z0-9_./-]+$ ]] || fail "Use a simple output path without spaces or shell metacharacters"
[[ ! -e $DB_NAME-families.fa ]] || fail "Use a fresh OUTDIR"
mkdir inputs || fail "Use a fresh OUTDIR"
ln -s -- "$genome" inputs/genome.fa
potato-bio-run "$BIO_ENV" famdb.py info >famdb.info
echo "Running RepeatModeler in $BIO_ENV with $threads threads"
potato-bio-run "$BIO_ENV" BuildDatabase -name "$DB_NAME" inputs/genome.fa >BuildDatabase.out 2>BuildDatabase.err
potato-bio-run "$BIO_ENV" RepeatModeler -threads "$threads" -database "$DB_NAME" >run.out 2>run.err

# RepeatModeler can exit successfully even when RepeatClassifier failed.
grep -q '^>' "$DB_NAME-families.fa" || fail "Missing classified library. Inspect run.out and run.err"
echo "Classified library saved to $PWD/$DB_NAME-families.fa"
