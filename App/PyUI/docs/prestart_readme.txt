Starting PyUI early, at boot and after a game
=============================================

Loading Python and PyUI's modules takes 1-2 s on a cold boot, and so does the shell
work before the menu. After a game the menu starts from scratch too, behind a second or
two of clean-up. On a device with two or more cores the two can overlap.

How it works
------------
  - runtime.sh calls prestart_pyui (spruce/scripts/boot/pyui_prestart.sh) as soon as
    its helpers are loaded. The Miyoo Mini's startup script does it even earlier.
    TrimUI's Brick, Brick Pro and Smart Pro call it from device_init, once the C library
    and SDL that PyUI uses are mounted (trimui_a133p.sh). Anbernic's H700 devices call it from
    device_init_prepare, once MainUI is mounted (AnbernicXXCommon.sh).
    That runs launch.sh with PYUI_PRESTART_ENV set.
  - PyUI imports its modules and then waits (utils/prestart.py). It has read no
    settings and has not touched the display or the sound by then.
  - When the boot reaches the menu, principal.sh runs launch.sh as always. launch.sh
    writes its environment to the file PYUI_PRESTART_ENV names; PyUI takes it over and
    goes on as if just launched. launch.sh waits on a pipe that closes when PyUI exits.
  - If the early PyUI died, launch.sh starts one the usual way.

It is skipped when the boot is known not to go to the menu (first boot, a game to
resume, upgrades), and cancelled when that turns out later (a boot action, archives
to unpack).

After a game
------------
run_retroarch, or for other emulators standard_launch.sh, calls prestart_pyui_after_game as
soon as the emulator has exited; the rest is as above. Not while the emulator runs: PyUI's libraries need memory that it holds.
It is skipped when the device is powering off (principal.sh is gone by then), and
principal.sh cancels it if something else than the menu comes next. Apps don't go
through standard_launch.sh, so PyUI starts the usual way after those, and so it does on
the TrimUI boards and the H700 devices, whose device_prestarts_pyui says yes only during the boot.

Turning it on for a device
--------------------------
Return 0 from device_prestarts_pyui in the device's script, and have its part of
launch.sh use exec_pyui_prestart and run_prestarted_pyui, as the Miyoo Mini's does.
Modules must not read settings or the environment when they are imported.
