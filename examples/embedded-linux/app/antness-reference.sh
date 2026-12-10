#!/bin/sh
# SPDX-License-Identifier: MIT

set -eu

if [ "$#" -gt 1 ]; then
  printf '%s\n' 'usage: antness-reference.sh [--check]' >&2
  exit 64
fi

case "${1-}" in
  ""|--check)
    printf '%s\n' 'antness-reference: ready'
    ;;
  *)
    printf '%s\n' 'usage: antness-reference.sh [--check]' >&2
    exit 64
    ;;
esac
