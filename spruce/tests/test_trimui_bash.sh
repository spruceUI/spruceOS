#!/bin/sh
# TrimUI boot installs a working Bash only when the system shell needs it.
. "$(dirname "$0")/lib.sh"
new_card
script="$SCRIPTS/platform/tina-stock/ensure_bash.sh"
system_bash="$T/bin/bash"
bundled_bash="$SD/spruce/smartpro/bin/bash"
# shellcheck disable=SC2016
probe='a=(1); [ "${a[0]}" = 1 ]'
mkdir -p "$T/bin" "$(dirname "$bundled_bash")"
sed -i "s#SYSTEM_BASH=\"/bin/bash\"#SYSTEM_BASH=\"$system_bash\"#" "$script"
cp /bin/bash "$bundled_bash"

check_status "missing Bash installed" 0 sh "$script"
check_status "installed Bash supports arrays" 0 "$system_bash" -c "$probe"

rm "$system_bash"
ln -s /bin/bash "$system_bash"
check_status "working Bash retained" 0 sh "$script"
check "working symlink retained" /bin/bash "$(readlink "$system_bash")"

rm "$system_bash"
cp /bin/sh "$T/bin/sh"
ln -s "$T/bin/sh" "$system_bash"
check_status "incompatible Bash replaced" 0 sh "$script"
check_status "original symlink target untouched" 0 cmp /bin/sh "$T/bin/sh"
check_status "replacement supports arrays" 0 "$system_bash" -c "$probe"

rm "$system_bash" "$bundled_bash"
ln -s /bin/sh "$system_bash"
check_status "missing bundled Bash fails safely" 1 sh "$script"
check "incompatible shell retained on failure" /bin/sh "$(readlink "$system_bash")"
cp /bin/sh "$bundled_bash"
check_status "incompatible bundled Bash fails safely" 1 sh "$script"
check "shell retained when bundle is incompatible" /bin/sh "$(readlink "$system_bash")"

cp /bin/bash "$bundled_bash"
mkdir "${system_bash}.spruce-new"
check_status "failed staging reports an error" 1 sh "$script"
check "shell retained when staging fails" /bin/sh "$(readlink "$system_bash")"

for model in Brick BrickPro SmartPro; do
    check "$model uses shared TrimUI init" 1 "$(grep -c 'device_init_a133p' "$SCRIPTS/platform/$( [ "$model" = Brick ] && echo BrickCommon.sh || echo "tina-stock/$model.sh" )")"
done
check "shared TrimUI init checks Bash" 1 "$(grep -c 'sh /.*ensure_bash.sh' "$SCRIPTS/platform/tina-stock/trimui_a133p.sh")"
check "Smart Pro S checks Bash" 1 "$(grep -c 'sh /.*ensure_bash.sh' "$SCRIPTS/platform/tina-stock/SmartProS.sh")"
finish
