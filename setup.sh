#!/bin/sh
set -eu
umask 077
if [ ! -e .env ]; then
  printf 'DB_PASSWORD=%s\nGRAFANA_PASSWORD=%s\n' "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > .env
fi
if [ ! -e .api.env ]; then
  printf 'API_KEY=%s\n' "$(openssl rand -hex 24)" > .api.env
fi
