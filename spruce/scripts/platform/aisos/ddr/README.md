# RK3562 DDR init (Pocket AIS)

`rk3562-idbloader-ddr-v1.10.img` is the loader that `aisos_ddr_upgrade.sh` writes to the
eMMC during Spruce Setup. It replaces stock AisOS's DDR init, which runs the RAM at 798 MHz, with
Rockchip's newer one, which runs it at 1056 MHz. Nothing else on the eMMC changes: not the GPT, not stock's
U-Boot (the FIT in the `uboot` partition), not the system or storage partitions.

| | |
|---|---|
| File | `rk3562-idbloader-ddr-v1.10.img`, 393216 bytes (768 sectors), `RKNS` header |
| sha256 | `19262ec63e4c9c23e72934d587dff06210f4fe224967b7318dda9a951882241b` |
| DDR init (TPL) | rkbin `bin/rk35/rk3562_ddr_1056MHz_v1.10.bin`, reports `ddr-v1.10-64f5be0109` (sha256 `13dfbccb40a861db2ce0dbfa3d83141d7b99bac1a87295010f68fb3933444eec`), rkbin commit `3e288fe814e059dd06833495f845cab04ac20a5c` |
| SPL | Rockchip U-Boot `next-dev`, commit `1c535d65b8509f388d09e49fb6961f49fda35a1d`, built by the ROCKNIX RK3562 bring-up (GPL-2.0; source at that commit) |
| Replaces | stock AisOS's loader, `ddr-v1.07-6e9ae14bbb`, at eMMC sectors 64 and 1088 |

The DDR init blob is Rockchip's, redistributed under the rkbin license (`LICENSE.rkbin`, beside this file).

## Tested

On one Pocket AIS (2026-11-28): the RAM runs at 1056 MHz, and Spruce and a pure stock boot with no SD card
both start normally. Stock's SPL and this one both prefer a valid U-Boot FIT on the SD card at sector 16384
and otherwise load the eMMC's.

## What the upgrade checks

`aisos_ddr_upgrade.sh` does nothing unless:

- the device tree says `rockchip,rk3562` and `/etc/os-release` says `HW_DEVICE=RK3562` (AisOS);
- `/dev/mmcblk0` is an eMMC;
- both loader copies are stock's (`ddr-v1.07-6e9ae14bbb`) or already this image.

Before it writes anything, it backs up each copy to `/storage/.config/spruce-backup/` on the eMMC and to
`Saves/spruce/pocketais-loader-backup/` on the card. It writes the copy at sector 1088 first and the one at
sector 64 second, so a valid loader is always there for the boot ROM. It reads each one back from the eMMC
and compares. `aisos_ddr_upgrade.sh --restore` writes the backups back.
