#!/bin/bash
# Stock AisOS (AISLPC Pocket AIS) lists this in its apps. Launched once, it installs the boot hook that starts
# spruce whenever this card is in; see spruce/scripts/platform/aisos/aisos_setup.sh.
card="$(cd "$(dirname "$0")/.." && pwd)"
exec /bin/bash "$card/spruce/scripts/platform/aisos/aisos_setup.sh"
