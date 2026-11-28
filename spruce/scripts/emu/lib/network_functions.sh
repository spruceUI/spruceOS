#!/bin/sh

: "${SPRUCE_ROOT:=/mnt/SDCARD}"

# Requires:
#   EMU_JSON_PATH
#   get_config_value
#   flag_check
#   flag_add
#   log_message
#   check_and_connect_wifi
#   wifi_request
#   start_syncthing_process
#
# External binaries:
#   /mnt/SDCARD/spruce/scripts/network/syncthing_sync_check.sh
#   /mnt/SDCARD/spruce/scripts/network/networkservices.sh
#
# Provides:
#   handle_network_services (returns 2 when the player pressed B on the WiFi wait screen)

cache_cheevos_at_launch() {
	[ "$(get_config_value '.menuOptions."RetroAchievements Settings".enableOfflineProxy.selected' "False")" = "True" ] || return 0
	[ "$disable_wifi_in_game" = "True" ] || return 0
	# RetroArch, PPSSPP, Flycast and DSperate go through the proxy, and only for systems
	# RetroAchievements supports. The proxy can't hash .cso; those games cache on their first online play.
	case "$EMU_NAME:$CORE" in
		PSP:*) case "$ROM_FILE" in *.cso|*.CSO) return 0 ;; esac ;;
		NDS:DSperate*|DC:Flycast*) ;;
		NDS:*|*:*standalone*) return 0 ;;
	esac
	case "$EMU_NAME" in
		ARCADE|ARDUBOY|ATARI|COLECO|CPC|CPS1|CPS2|CPS3|DC|FAIRCHILD|FBNEO|FC|FDS|GB|GBA|GBC|GG|\
		INTELLIVISION|JAGUAR|LYNX|MAME2003PLUS|MD|MEGADUCK|MS|MSU1|MSUMD|MSX|N64|NDS|NEOCD|NEOGEO|\
		NGP|NGPC|ODYSSEY|PCE|PCECD|POKE|PS|PSP|SATELLAVIEW|SATURN|SEGACD|SEGASGONE|SEVENTYEIGHTHUNDRED|\
		SFC|SGB|SGFX|SUFAMI|SUPERVISION|THIRTYTWOX|VB|VECTREX|VIDEOPAC|WS|WSC) ;;
		*) return 0 ;;
	esac
	. $SPRUCE_ROOT/spruce/scripts/network/raproxyFunctions.sh
	raproxy_rom_is_cached "$ROM_FILE" && return 0

	network_is_connected true || check_and_connect_wifi --cancellable
	case $? in
		0) ;;
		2) return 2 ;;
		*) return 0 ;;
	esac

	start_pyui_message_writer 1
	display_image_and_text "$SPRUCE_ROOT/spruce/imgs/signal.png" 35 20 "Caching achievements..." 75
	$SPRUCE_ROOT/spruce/scripts/raproxyCacheRom.sh "$ROM_FILE" >/dev/null
	rc=$?
	stop_pyui_message_writer
	[ "$rc" = "0" ] && log_message "Cached achievements for $GAME at launch"
}

handle_network_services() {
	if [ "$(jq -r '.wifi // 0' "$SYSTEM_JSON")" -eq 0 ]; then
		log_message "network_functions.sh: WiFi is off, don't try to connect."
		return 0
	fi

	wifi_needed=false
	syncthing_enabled=false
	wifi_connected=false
	disable_wifi_in_game="$(get_config_value '.menuOptions."Battery Settings".disableWifiInGame.selected' "False")"
	disable_net_serv_in_game="$(get_config_value '.menuOptions."Battery Settings".disableNetworkServicesInGame.selected' "False")"
	syncthing_enabled="$(get_config_value '.menuOptions."Network Settings".enableSyncthing.selected' "False")"

	##### RAC Check #####
	# Runs before prepare_ra_config applies the spruce setting, so read that setting;
	# Manual leaves RetroArch's own per-platform cfg in charge
	rac_mode="$(get_config_value '.menuOptions."RetroAchievements Settings".modeToggle.selected' "Manual")"
	case "$rac_mode" in
		Casual|Softcore|Hardcore) cheevos_wanted=true ;;
		Disabled)          cheevos_wanted=false ;;
		*)
			cheevos_wanted=false
			grep -q 'cheevos_enable = "true"' "$(platform_path "$SPRUCE_ROOT/Saves/ra-configs/retroarch-%s.cfg")" 2>/dev/null && cheevos_wanted=true
			;;
	esac
	if [ "$disable_wifi_in_game" = "False" ] && [ "$cheevos_wanted" = true ]; then
		log_message "Retro Achievements enabled, WiFi connection needed"
		wifi_needed=true
	fi

	##### Syncthing Sync Check, perform only once per session #####
	if [ "$syncthing_enabled" = "True" ] && ! flag_check "syncthing_startup_synced"; then
		log_message "Syncthing is enabled, WiFi connection needed"
		wifi_needed=true
		syncthing_enabled=true
	fi

	# Connect to WiFi if needed for any service
	if $wifi_needed; then
		check_and_connect_wifi --cancellable
		case $? in
			0) wifi_connected=true ;;
			2) return 2 ;;
		esac
	fi

	# Handle Syncthing sync if enabled
	if [ "$syncthing_enabled" = "True" ] && $wifi_connected; then
		start_syncthing_process
		$SPRUCE_ROOT/spruce/scripts/network/syncthing_sync_check.sh --startup
		flag_add "syncthing_startup_synced" --tmp

	fi

	if [ "$cheevos_wanted" = true ]; then
		cache_cheevos_at_launch
		[ $? -eq 2 ] && return 2
	fi

	# Handle network service disabling
	if [ "$disable_wifi_in_game" = "True" ] || [ "$disable_net_serv_in_game" = "True" ]; then
		$SPRUCE_ROOT/spruce/scripts/network/networkservices.sh off

		if [ "$disable_wifi_in_game" = "True" ]; then
			# Off without changing the setting; the apply at game exit brings it back
			wifi_request suspend
		fi
	fi
}