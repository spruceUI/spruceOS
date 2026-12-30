#!/bin/sh
# tasks/bugReport.sh: nothing that identifies the user's network goes into a report.
. "$(dirname "$0")/lib.sh"
_HEX2="$(sed -n "s/^_HEX2='\(.*\)'/\1/p" "$REPO/spruce/scripts/tasks/bugReport.sh")"
load_functions "$REPO/spruce/scripts/tasks/bugReport.sh" redact_mac redact_ip6

mac() { check "$1" "$3" "$(echo "$2" | redact_mac)"; }
mac "MAC" "link/ether 12:34:ab:CD:ef:56 brd" "link/ether <mac-redacted> brd"
mac "two on a line" "a4:b1:c1:00:11:22 > 12:34:56:78:9a:bc" "<mac-redacted> > <mac-redacted>"
mac "inside a longer word" "bssid=12:34:56:78:9a:bc," "bssid=<mac-redacted>,"
mac "all zeros, a fault worth seeing" "addr 00:00:00:00:00:00" "addr 00:00:00:00:00:00 <ALL-ZERO>"
mac "a time isn't one" "12:34:56 up" "12:34:56 up"

ip6() { check "$1" "$3" "$(echo "$2" | redact_ip6)"; }
ip6 "public address" "    inet6 2001:db8:1:2:a4b1:c1ff:fe00:1122/64 scope global" "    inet6 <ipv6-redacted>/64 scope global"
ip6 "ifconfig's form" "inet6 addr: 2001:db8:1:2:a4b1:c1ff:fe00:1122/64 Scope:Global" "inet6 addr: <ipv6-redacted>/64 Scope:Global"
ip6 "link-local stays" "inet6 fe80::1234/64 scope link" "inet6 fe80::1234/64 scope link"
ip6 "loopback stays" "inet6 ::1/128 scope host" "inet6 ::1/128 scope host"
ip6 "other lines stay" "12:34:56 up" "12:34:56 up"
ip6 "ifconfig's link-local stays" "inet6 addr: fe80::1234/64 Scope:Link" "inet6 addr: fe80::1234/64 Scope:Link"
ip6 "ifconfig's loopback stays" "inet6 addr: ::1/128 Scope:Host" "inet6 addr: ::1/128 Scope:Host"
ip6 "public with ::1 in it" "inet6 2001:db8:1:2::1a2b/128 scope global" "inet6 <ipv6-redacted>/128 scope global"
ip6 "public ending in ::1" "inet6 addr: 2001:db8:1:2::1/64 Scope:Global" "inet6 addr: <ipv6-redacted>/64 Scope:Global"
ip6 "public with fe80 in it" "inet6 2001:db8:fe80:2::7/64 scope global" "inet6 <ipv6-redacted>/64 scope global"

finish
