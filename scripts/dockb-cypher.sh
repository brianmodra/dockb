#!/usr/bin/env bash
set -euo pipefail
set -a; source /home/brian-modra/dockb/.env; set +a
exec cypher-shell -a "$NEO4J_URL" -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" --access-mode read --format plain "$@"
