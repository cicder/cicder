#!/usr/bin/env bash
set -euo pipefail
python3 -m json.tool schema/exposure.schema.json >/dev/null
if find exposures -type f -print -quit | grep -q .; then
  echo 'Publication is disabled: exposure files cannot be merged yet.' >&2
  exit 1
fi
echo 'Draft schema parses; exposure directory is empty.'
