#!/bin/sh
# Require exactly one checksum for the release asset before unpacking.
set -eu
hash=$(awk -v file="$1" '$2 == file { count++; print $1 } END { exit count != 1 }' "$2")
printf '%s  %s\n' "$hash" "$1" | sha256sum -c -
