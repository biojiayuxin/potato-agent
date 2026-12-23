#!/usr/bin/env bash
# Use the classified library belonging to this assembly.
set -euo pipefail
umask 077

fail() { echo "$*" >&2; exit 1; }
: "${GENOME_FASTA:?set GENOME_FASTA}" "${REPEAT_LIBRARY:?set REPEAT_LIBRARY}" "${OUTDIR:?set OUTDIR}"
for path in "$GENOME_FASTA" "$REPEAT_LIBRARY"; do
  [[ -f $path && -r $path && -s $path ]] || fail "Missing or empty input file $path"
done
genome=$(realpath -e -- "$GENOME_FASTA")
library=$(realpath -e -- "$REPEAT_LIBRARY")
name=$(basename -- "$GENOME_FASTA")
[[ $name =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]*$ ]] || fail "Use a simple FASTA filename"
stem=${name%.fasta}
UNIT_NAME=${UNIT_NAME:-${stem%.fa}}
[[ $UNIT_NAME =~ ^[a-zA-Z0-9_][a-zA-Z0-9_.-]*$ ]] || fail "Invalid UNIT_NAME"

threads=12
if [[ -n ${SLURM_JOB_ID:-} && -z ${SLURM_CPUS_PER_TASK:-} ]]; then
  threads=1
fi
for limit in "${THREADS:-12}" "${SLURM_CPUS_PER_TASK:-12}"; do
  [[ $limit =~ ^[1-9][0-9]{0,8}$ ]] || fail "Invalid CPU budget"
  if (( limit < threads )); then threads=$limit; fi
done
# Each parallel RMBlast search uses four CPUs.
(( threads >= 4 )) || fail "Request at least 4 CPUs for RepeatMasker with RMBlast"
parallel=$(( threads / 4 ))
if [[ -z ${BIO_ENV:-} ]]; then
  BIO_ENV=$(potato-bio-run find --unique BuildDatabase RepeatModeler RepeatMasker famdb.py)
fi

mkdir -p -- "$OUTDIR"
cd -P -- "$OUTDIR"
[[ $PWD =~ ^[a-zA-Z0-9_./-]+$ ]] || fail "Use a simple output path without spaces or shell metacharacters"
mkdir inputs masked_soft || fail "Use a fresh OUTDIR"
ln -s -- "$genome" "inputs/$name"
ln -s -- "$library" repeat_library.fa
grep -c '^>' repeat_library.fa >repeat_library.sequence_count.txt || fail "No FASTA records in repeat library"
echo "Running RepeatMasker in $BIO_ENV with $parallel parallel RMBlast searches"
potato-bio-run "$BIO_ENV" RepeatMasker -engine rmblast -xsmall -gff -pa "$parallel" \
  -dir masked_soft -lib repeat_library.fa "inputs/$name" >RepeatMasker.stdout 2>RepeatMasker.stderr

prefix="masked_soft/$name"
for suffix in masked out out.gff tbl; do
  [[ -s $prefix.$suffix ]] || fail "Missing $prefix.$suffix. Inspect RepeatMasker.stdout and RepeatMasker.stderr"
done
ln -s "$prefix.masked" "$UNIT_NAME.softmasked.fa"
ln -s "$prefix.out" "$UNIT_NAME.repeatmasker.out"
ln -s "$prefix.out.gff" "$UNIT_NAME.repeatmasker.gff"
ln -s "$prefix.tbl" "$UNIT_NAME.repeatmasker.tbl"
echo "Softmasked FASTA saved to $PWD/$UNIT_NAME.softmasked.fa"
