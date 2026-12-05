#!/bin/bash
# Stock AisOS (AISLPC Pocket AIS) lists this in its apps. It undoes Spruce Setup and puts the eMMC back as stock
# had it; see spruce/scripts/platform/aisos/aisos_restore.sh.
card="$(cd "$(dirname "$0")/.." && pwd)"
exec /bin/bash "$card/spruce/scripts/platform/aisos/aisos_restore.sh"
