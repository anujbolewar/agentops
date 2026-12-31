#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p dist
cp web/demo.html dist/index.html
cp deploy/netlify/_headers deploy/netlify/_redirects dist/
