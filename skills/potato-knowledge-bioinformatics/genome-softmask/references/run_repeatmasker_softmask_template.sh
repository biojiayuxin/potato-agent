#!/usr/bin/env bash
# Compatibility for existing jobs that use the previous skill layout.
set -eu
script=${BASH_SOURCE[0]}
exec bash "$(dirname -- "$script")/../templates/${script##*/}" "$@"
