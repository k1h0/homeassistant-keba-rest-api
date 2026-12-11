#!/usr/bin/env bash

set -euo pipefail
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
src=src/content/docs/core/quality-scale

git clone -q --depth 1 --filter=blob:none --sparse \
  https://github.com/home-assistant/contributors.home-assistant.io "$tmp"
git -C "$tmp" sparse-checkout set "$src"

rm -rf docs/quality-scale && mkdir -p docs
cp -r "$tmp/$src" docs/quality-scale