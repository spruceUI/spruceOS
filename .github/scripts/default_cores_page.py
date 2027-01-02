#!/usr/bin/env python3
# usage: default_cores.sh | default_cores_page.py <version>
# Turns the output of default_cores.sh into the wiki page.

import sys

# Devices that usually share an answer, and what to call each one when they don't.
# A platform missing here still gets on the page, under its own name.
GROUPS = [
    ("Miyoo Mini family", {"MiyooMini": ""}),
    ("Miyoo A30", {"A30": ""}),
    ("Miyoo Flip", {"Flip": ""}),
    ("TrimUI Brick, Brick Pro and Smart Pro", {
        "Brick": "TrimUI Brick", "BrickOakMOSS": "TrimUI Brick (oakMOSS)", "BrickPro": "TrimUI Brick Pro",
        "SmartPro": "TrimUI Smart Pro"}),
    ("TrimUI Smart Pro S", {"SmartProS": ""}),
    ("GKD Pixel 2", {"Pixel2": ""}),
    ("Anbernic H700 devices", {
        "AnbernicRG28XX": "RG28XX", "AnbernicRGCubeXX": "RG CubeXX", "AnbernicXX640480": "RG35XX H/Pro, RG40XX H",
        "AnbernicXX640480NoStick": "RG35XX Plus/SP", "AnbernicXX640480OneStick": "RG40XX V",
        "AnbernicXX720480": "RG34XX SP", "AnbernicXX720480NoStick": "RG34XX, RG SP"}),
    ("dArkMoss devices", {
        "RGB30": "Powkiddy RGB30", "RGB20SX": "Powkiddy RGB20SX", "V10": "Powkiddy V10",
        "Miniloong": "Miniloong Pocket 1", "RG353M": "Anbernic RG353M", "RG351P": "Anbernic RG351P",
        "E5Plus": "E5 Plus", "A10Mini": "A10 Mini", "A10MiniV4": "A10 Mini v4", "G350": "BatleXP G350",
        "XUMiniM": "MagicX XU Mini M", "XU10": "MagicX XU10", "Pixel2DarkMoss": "GKD Pixel 2 (dArkMoss)"}),
    ("oakMOSS devices", {
        "Zero28": "MagicX Zero 28", "Zero40": "MagicX Zero 40", "XU20": "MagicX XU20",
        "V90S": "Powkiddy V90S", "V20": "Powkiddy V20"}),
    ("AISLPC Pocket AIS", {"PocketAIS": ""}),
]
NOT_OFFERED = "-"

INTRO = """\
The emulator core each system starts with in spruce {version}, by `Roms` folder. To use another one, press X on a game \
in the games list.

Arcade games have several folders, because each core wants its own ROM set: see \
[Arcade and MAME Explained](https://github.com/spruceUI/spruceOS/wiki/15.-Arcade-and-Mame-Explained).

Each device uses the default core unless it is listed under Exceptions.

| Folder | System | Default core | Exceptions |
|---|---|---|---|
"""
OUTRO = """
_Generated from spruce {version} by `.github/workflows/update-wiki-cores.yml`. Edits made here are overwritten._
"""


def read(lines):
    platforms, systems = [], {}
    for line in lines:
        platform, folder, label, core = line.rstrip("\r\n").split("\t")
        if core in ("", "null"):
            sys.exit(f"{folder} has no core on {platform}")
        if platform not in platforms:
            platforms.append(platform)
        systems.setdefault(folder, (label, {}))[1][platform] = core
    if len(platforms) < 30 or len(systems) < 50:
        sys.exit(f"only {len(platforms)} platforms and {len(systems)} systems")
    return sorted(platforms), systems


def group(platforms):
    groups = [(name, {p: label for p, label in members.items() if p in platforms}) for name, members in GROUPS]
    known = {p for _, members in groups for p in members}
    return [g for g in groups if g[1]] + [(p, {p: ""}) for p in platforms if p not in known]


def row(folder, label, cores, groups):
    votes = [core for _, members in groups for core in dict.fromkeys(cores[p] for p in members) if core != NOT_OFFERED]
    default = max(dict.fromkeys(votes), key=votes.count)
    others = {}
    for name, members in groups:
        if len({cores[p] for p in members}) == 1:
            members = {next(iter(members)): name}
        for platform, device in members.items():
            if cores[platform] != default:
                others.setdefault(cores[platform], []).append(device)
    missing = others.pop(NOT_OFFERED, None)
    exceptions = [f"{', '.join(devices)}: `{core}`" for core, devices in others.items()]
    if missing:
        exceptions.append(f"Not available: {', '.join(missing)}")
    return f"| `{folder}` | {label.replace('|', chr(92) + '|')} | `{default}` | {'<br>'.join(exceptions)} |\n"


def main():
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    platforms, systems = read(sys.stdin)
    groups = group(platforms)
    # Ports are scripts, not games for a core
    rows = [row(folder, label, cores, groups) for folder, (label, cores) in sorted(systems.items())
            if set(cores.values()) - {NOT_OFFERED, "sh"}]
    print(INTRO.format(version=sys.argv[1]) + "".join(rows) + OUTRO.format(version=sys.argv[1]), end="")


if __name__ == "__main__":
    main()
