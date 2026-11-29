# Theme options format

This is spruceOS's theme options format. PyUI implements it on the device (`App/PyUI/main-ui/themes/theme_options.py`, the reference implementation), and any tool that writes a theme's `options/` or copies a theme to a card follows it. It is `formatVersion` 1; change it only by bumping `formatVersion`.

## Theme folder

```
Themes/Example/
  config.json, config_WxH.json …   ← default palette's colors (valid for old PyUI)
  skin/, skin_WxH/, icons/, icons_WxH/ …  ← default variant + default palette
  igm.json                         ← optional
  preview.png
  options/
    manifest.json                  ← opt-in marker + all metadata
    applied.json                   ← what the top-level files currently show (shipped = defaults)
    selected.json                  ← the user's choice (NOT shipped; written on the device or by a tool)
    variants/<id>/<relpath>        ← every variant-specific file, for EVERY variant incl. default
    templates/<relpath>.tpl        ← one per palette-dependent image, per resolution folder
```

Every variant folder holds the full set of variant-specific files: a file missing from the newly selected variant isn't removed, so it would keep showing the previous variant.

## `options/manifest.json`

```json
{
  "formatVersion": 1,
  "variants": {
    "default": "consoles",
    "list": [ {"id": "consoles", "name": "Consoles"}, {"id": "controllers", "name": "Controllers"} ]
  },
  "colors": {
    "roles": [ {"id": "text", "name": "Text"}, {"id": "list", "name": "List"},
               {"id": "selected", "name": "Selected"}, {"id": "accent", "name": "Accent"},
               {"id": "dim", "name": "Dim"}, {"id": "bar", "name": "Bar"} ],
    "configKeys": {
      "title.color": "text", "hint.color": "text", "batteryPercentage.color": "text",
      "currentpage.color": "text", "total.color": "accent", "grid.color": "dim",
      "grid.selectedcolor": "accent", "list.color": "list", "list.selectedcolor": "selected",
      "screensaver.widgets[type=clock].color": "selected",
      "screensaver.widgets[type=date].color": "text",
      "screensaver.widgets[type=battery].color": "accent"
    },
    "igmKeys": {},
    "defaultPalette": "Gruvbox",
    "palettes": [ {"name": "Gruvbox", "colors": {"text": "#…", "list": "#…", "selected": "#…",
                                                  "accent": "#…", "dim": "#…", "bar": "#…"}} ]
  }
}
```

- **Either section is optional:** a theme can ship only `variants` or only `colors`.
- **`configKeys`** maps a key path to a role id. It applies to every top-level `config*.json`.
- **`igmKeys`** maps a key path to `{"role": "<id>", "suffix": "FF"}`, because igm.json colours are 8-digit `#RRGGBBAA`. It applies to `igm.json` if present.
- **Key paths:** keys are dot-separated. `name[field=value]` selects the list `name` and applies the rest of the path to every item that is an object whose `field` equals the string `value`; items that aren't objects or don't match are skipped. The last key is set whenever its parent object exists, and created if it is missing. Nothing else is ever created, and a missing parent (key, list or non-object) is skipped without error.

## `selected.json` / `applied.json`

```json
{ "variant": "controllers", "palette": "Nord", "colors": { "bar": "#3b4252", … } }
```

- **`colors`** always holds all role values, so custom edits survive.
- **`palette`** is the preset name, or `null` once the user edits a color.

## Template `.tpl` (magic `PUT2`)

This extends Accent Color's `NUTP` format.

```
magic    b"PUT2"
header   u16 width, height, entry_count, flags   (little endian; flags bit0 = 2-byte index)
entries  entry_count × 10 bytes, struct "<BBHBHBBB":
           alpha u8, kind u8, src u16, target u8, t u16, r u8, g u8, b u8
pixels   zlib-compressed index per pixel (u8, or u16 when flags bit0)
```

- **kind 0** is the fixed colour `(r, g, b)`; it ignores `src`, `target` and `t`.
- **kind 1** is role `src` (its position in `manifest.colors.roles`) mixed toward `target`.
- **kind 2** is entry `src` (an earlier entry: `src` < this entry's index) mixed toward `target`.
- **`target`** is 0 = none (the source colour itself), 1 = white, 2 = black, 3 = the fixed colour `(r, g, b)`.
- **Mixing** is exactly `round(a + (b - a) * amount)` per channel, where `amount` is the float `t / 1000` (computed first: `(b - a) * t / 1000` rounds differently), with Python's `round` (half to even), `a` the source channel and `b` the target channel. `t` is in thousandths because `t/255` can't reproduce `.35`, `.45`, `.5` or `.7`: dozens of channel values would round differently.
- **A kind-2 entry** mixes the earlier entry's already rounded colour, so a shade of a shade is rounded twice.
- **Output path:** the template's path with `templates/` stripped and `.tpl` removed, at the theme's top level.

## Apply (device)

The device applies whenever `selected.json` differs from `applied.json`.

1. If the variant differs from `applied.json`'s, copy `options/variants/<selected>/**` over the top level.
2. If the colours differ from `applied.json`'s, render every template with `selected.colors`. Otherwise render only the templates whose output path is a file step 1 copied, matched case-insensitively because the card's FAT/exFAT ignores case. A template output therefore always wins over a variant file at the same path. Write each output atomically. A template that can't be read or decoded is skipped with a warning, leaving any variant file at its path, and the apply still completes.
3. Patch `configKeys` in every top-level `config*.json`, and `igmKeys` in `igm.json` if present.
4. Clear PyUI's resized copies (next section).
5. Write `applied.json` = `selected.json` last, so an interrupted apply re-runs.
6. Restart PyUI.

## PyUI's resized copies

At a screen size the theme doesn't ship, PyUI makes top-level `config_<W>x<H>.json`, `skin_<W>x<H>/` and `icons_<W>x<H>/`, scaled from `config.json`, `skin/` and `icons/`, and stores the user's theme settings in that `config_<W>x<H>.json`. It makes each copy only while it is missing and never remakes an existing one, so a copy keeps the files and colours it was made from.

- **Shipped:** a size `<W>x<H>` is shipped when `options/templates/skin_<W>x<H>/` exists, or `skin_<W>x<H>/`, `icons_<W>x<H>/` or `config_<W>x<H>.json` exists under any `options/variants/<id>/`. A theme that ships its own copies for a size must put at least one file of that size under `options/templates/` or `options/variants/`. Otherwise the device treats them as PyUI's and deletes them, and any art or setting tuned for that size is lost to PyUI's rescale.
- **Apply step 4**, for every size that isn't shipped, deletes the top-level `skin_<W>x<H>/` and `icons_<W>x<H>/`. It deletes the top-level `config_<W>x<H>.json` only when step 1 copied a top-level `config.json`, because that copy was scaled from the previous `config.json`. Otherwise it keeps it, since step 3 already patched its colours. PyUI then remakes what is missing from the applied `config.json`, `skin/` and `icons/`, scaled.
- **PyUI rescaling:** when PyUI starts at a size that isn't shipped, in a theme with `options/manifest.json` and `skin/`, and finds `config_<W>x<H>.json` but `skin_<W>x<H>/` is missing, or `icons/` exists and `icons_<W>x<H>/` is missing, it remakes only the missing image folders from `skin/` and `icons/`, scaled as before, and leaves `config_<W>x<H>.json` untouched. It remakes nothing when `skin/background` is already `<W>` wide; this check, which reads the background's size, then repeats on every boot, without a restart.
- **Replacing `config.json` outside an apply:** apply can't tell, so whoever replaces it deletes the top-level `config_<W>x<H>.json` of every size that isn't shipped. A tool that copies themes to a card does this (next section); a manual reinstall of the theme needs the same step. PyUI without theme options never remade `config_<W>x<H>.json` after a theme update either.

## Theme updates and reinstalls

- The archive ships `applied.json` = defaults and never ships `selected.json`. A `-aoa` reinstall therefore resets the files and `applied.json` together, and the user's choice survives and is re-applied.
- A tool that copies a changed `options/` file to a card also copies the source theme's top-level files and its `applied.json` (the defaults), so the device re-applies the user's `selected.json` on next boot.
- A tool that copies a changed top-level `config.json` to a card also deletes the top-level `config_<W>x<H>.json` of every size that isn't shipped.
