# mupen64plus-pow2

One static Mupen64Plus executable for aarch64 retro handhelds: the core, the console front-end and a fixed set of four plugins, linked
together with LTO. No plugin search path, no `.so` files to deploy; `--gfx`, `--audio`, `--input`, `--rsp`, `--plugindir` and `--corelib`
are ignored with a warning. SDL2 stays dynamic (the device's own). Generic armv8-a, `-O3`.

## What Is Inside

- **Core (dento)**: `mupen64plus-core-dento`, our core fork; new arm64 dynarec on aarch64, with conditional block exits linked and a
  faster indirect-jump lookup. The DP interrupt is delayed by an estimate of the RDP's drawing time (from foir), so games that pace
  themselves by it draw the frames the console did instead of running slow; while the emulator is behind, the delay grows and the game
  drops frames instead of going into slow motion. Built with a built-in plugin table, no OSD. Options, reasons and measurements:
  [docs/core.md](docs/core.md).
- **Front-end (inn)**: `mupen64plus-ui-inn`, the console front-end; in bundle mode the core is the executable itself.
- **Video (foir)**: `mupen64plus-rdp-foir`, LLE software RDP: hand-written NEON kernels with per-state specialised variants, order-exact
  worker threads, no GPU rendering path. Frames finish behind the game instead of at the full sync; per-game speed / accuracy toggles
  (mip-mapping off among them), widescreen, smoothing, frame skip.
- **RSP (arMLEt)**: `mupen64plus-rsp-armlet`, rsp-hle's audio / JPEG / video HLE and native C / NEON graphics for the known ucodes: F3D
  (with Sprite2D), F3DEX 1.x (with the Rej and L3DEX builds), F3DEX2 and its dialects, S2DEX 1.x / 2.x, and the studios' own ones: Rare
  (Diddy Kong Racing, Jet Force Gemini), Factor 5 (Rogue Squadron, Indiana Jones, Battle for Naboo), ZSortp, T3DUX, Boss Game Studios
  (World Driver Championship, Stunt Racer 64, whose ucode also mixes the audio) and SETA (Saint Andrews, Morita Shougi 64, Pachinko 365 Nichi, Tetris 64). An unknown ucode is derived from a known one, checked against the JIT on the game's own tasks and then switched on. parallel-rsp's
  Lightning JIT is the reference and the fallback for everything else. Games still mostly on the fallback:
  [docs/game-coverage.md](docs/game-coverage.md).
- **Audio (altru)**: `mupen64plus-audio-altru`, audio-sdl fork: dynamic rate control instead of pause / delay sync, time-stretch
  concealment when the core is late, normal-pitch fast-forward, automatic buffer size, own NEON resampler.
- **Input (suxty)**: `mupen64plus-input-suxty`, gamepad-only in-game menu: save states (with auto-save on quit), reset, remapping,
  hotkeys, per-game profiles, pak switching and rumble, foir and altru options.

Each component's own README and `docs/` have the details.

## Layout

| path | content |
|---|---|
| `ext/` | the six components as submodules (`devel` branches) |
| `docs/` | `core.md` (the core fork's options and changes), `netplay.md` (netplay: use, determinism, what was tested), `game-coverage.md` (games on the fast graphics path, and those not yet) |
| `bundle/` | `build-bundle.sh`, `gen-rename.py`, `check-clashes.py`, generated rename headers and export lists (`rename-*.h`, `extra-*.txt`, `core_api.*`), `stdcxx_compat.cpp`, `device/` (on-device session scripts), `netplay/` (netplay test ROM and localhost runner) |
| `LICENSES/`, `NOTICE` | licence texts and the per-component table |

## How It Is Linked

- Each plugin builds as a static archive with its own symbol prefix (`foir_`, `armlet_`, `altru_`, `suxty_`, `ui_`): a generated header
  (`-include bundle/rename-<p>.h`) renames its plugin API exports and its `Config*` / `VidExt_*` / `Core*` pointer globals; `check-clashes.py` finds
  the remaining duplicate globals, which go in `bundle/extra-<p>.txt`.
- `plugin.c` in the core resolves the plugin API from a built-in table instead of `dlsym`.
- The executable exports only the core API (`--dynamic-list` + `--version-script`, `bundle/core_api.*`), which the plugins still look up with `dlsym`.
- suxty finds foir's and altru's option interfaces through weak symbols (the `dlopen` scan stays for `.so` builds).

## Build

```sh
git clone --recurse-submodules https://github.com/beebono/mupen64plus-pow2
bundle/build-bundle.sh x86_64                  # desktop, native gcc, scalar foir   -> out/x86_64/mupen64plus-pow2
bundle/build-bundle.sh aarch64                 # Ubuntu aarch64-linux-gnu-* cross   -> out/aarch64/mupen64plus-pow2
bundle/build-bundle.sh rg35xxsp                # (RG35_TOOLCHAIN overrides ../resources/toolchains/rg35xxsp)  glibc 2.31 sysroot, floor check <= 2.17 -> out/rg35xxsp/mupen64plus-pow2
```

- Sources are copied to `work/<target>/` first; `JOBS`, `SDL2_LIBDIR` (aarch64: dir with the device's `libSDL2-2.0.so.0`), `SKIP_LINK=1`,
  `RELINK=1` are the knobs. An LTO link takes 7-10 minutes (mostly serial).
- aarch64 needs the Ubuntu cross toolchain plus cmake/ninja; rg35xxsp uses the host GCC 13 for C (LTO) and g++-12 for parallel-rsp (no LTO, the two
  LTO formats do not mix), with static libstdc++/libgcc from the sysroot. Two small shims in `bundle/stdcxx_compat.cpp` keep the glibc floor at 2.17.
- `vu_inline.cpp` (parallel-rsp, built with the fixed `-ffixed-x*` registers) is kept out of LTO.

## Running

```sh
./mupen64plus-pow2 --configdir <dir> --datadir <core data dir> game.z64
```

- On spruce the process must be called `./mupen64plus`: rename (or copy) `mupen64plus-pow2` at deploy time.
- `voice/` next to the binary (6.4 MB) is the VRU's speech recognition (Hey You, Pikachu!): deploy it with the binary, or
  leave it out for the pad list alone.
- Netplay ([docs/netplay.md](docs/netplay.md)): `--netplay-host` on player 1 (it runs the relay server),
  `--netplay-join <host>` on the others; the same binary and ROM on every player.
- No OSD from the core; the in-game menu is suxty's.

## Licence

GPL version 3 as a whole (foir and the arMLEt/Lightning combination are GPL-3 / LGPL-3, suxty's VRU word labels GPL-3.0-only, the rest
GPL-2.0-or-later). Per-component table in
[NOTICE](NOTICE), texts in [LICENSES/](LICENSES).
