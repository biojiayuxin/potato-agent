set -euo pipefail
version=$(famdb.py info | awk '$1=="Version" {print $NF}')
[[ $version == 4.0 ]]
protein=PROT-Dfam_$version
consensus=CONS-Dfam_$version
mkdir "$protein" "$consensus"
famdb.py repeat_peps > "$protein/repeatpeps.lib"
famdb.py fasta_all > "$consensus/reference.fa"
for ref in "$protein/repeatpeps.lib" "$consensus/reference.fa"; do
  kind=nucl
  if [[ $ref == PROT* ]]; then kind=prot; fi
  grep -c '^>' "$ref" >&2
  makeblastdb -dbtype "$kind" -in "$ref" -out "$ref" -blastdb_version 4 >&2
done
test -s "$protein/repeatpeps.lib.psq"
test -s "$consensus/reference.fa.nsq"
tar -cf - "$protein" "$consensus"
