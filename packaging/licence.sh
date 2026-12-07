#!/usr/bin/env bash
# The licence the installer shows (packaging/acrmg.nsi) and installs, LICENSE.txt: which licences, then both texts.
# Usage: packaging/licence.sh <version> <out file>   (run from the repository root)
set -euo pipefail
{
  printf 'ACR Map Generator %s\r\n' "$1"
  printf 'https://github.com/icq4ever/ACRMapGenerator\r\n\r\n'
  printf 'Copyright (c) Yi donghoon & ACR Map Generator contributors\r\n\r\n'
  printf 'Licensed under either of the MIT License or the Apache License 2.0, at your option. Both texts follow.\r\n'
  printf 'The software it uses and the data it downloads are listed with their licences in THIRD_PARTY_NOTICES.md,\r\n'
  printf 'installed next to the program.\r\n\r\n'
  printf '==============================================================================\r\n\r\n'
  sed 's/\r$//; s/$/\r/' LICENSE-MIT
  printf '\r\n==============================================================================\r\n\r\n'
  sed 's/\r$//; s/$/\r/' LICENSE-APACHE
} > "$2"
