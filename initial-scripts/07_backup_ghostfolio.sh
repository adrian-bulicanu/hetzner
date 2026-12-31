#!/bin/sh
set -eu
PATH=/usr/bin:/bin
export PATH
exec /usr/bin/python3 -I "$(dirname -- "$0")/postgres_backup.py" ghostfolio "$@"
