# Theme options: an authoring guide

This guide is for someone who has made a PyUI theme and wants to add colour palettes or variants to it. The exact rules are in [theme-options-format.md](theme-options-format.md), the format PyUI reads. This guide shows how to use them and doesn't repeat them.

Everything here is optional, and the extra files live in an `options/` folder in your theme. A PyUI without theme options ignores that folder and shows your theme exactly as before.

## 1. What your users get

In **Settings > Theme Settings** (or press X on the **Theme** row of Settings), a theme with options gets two rows at the top:

- **Variant** switches between sets of files you made, such as two icon styles. It only appears when you ship at least two variants. Left and right step through them.
- **Colors** opens a menu with **Palette**, where left and right step through your palettes and A lists them, with a colour strip for the highlighted one. Below it is one row per colour role, where A opens a colour picker and X takes a hex code. **Revert to palette** appears once the user has edited a colour. **Apply** applies the choice.

Applying shows "Applying theme..." while PyUI rewrites the theme's files in place, then PyUI restarts with the new look. A user who leaves with changes that aren't applied is asked "Apply theme changes now?". Theme Settings is hidden in simple mode.

## 2. A colours-only theme in three steps

This recolours PyUI's text. No images change yet; section 3 adds them. The examples come from the repo's `SPRUCE` theme, copied as `Sprout`.

### Step 1: `options/manifest.json`

```json
{
  "formatVersion": 1,
  "colors": {
    "roles": [
      {"id": "text", "name": "Text"},
      {"id": "bright", "name": "Highlight"},
      {"id": "accent", "name": "Accent"},
      {"id": "dim", "name": "Dim"},
      {"id": "panel", "name": "Panel"},
      {"id": "bg", "name": "Background"}
    ],
    "configKeys": {
      "title.color": "text",
      "hint.color": "text",
      "batteryPercentage.color": "text",
      "currentpage.color": "text",
      "total.color": "accent",
      "grid.color": "dim",
      "grid.selectedcolor": "bright",
      "list.color": "bright",
      "list.selectedcolor": "bright",
      "screensaver.bgColor": "bg",
      "screensaver.widgets[type=date].color": "text"
    },
    "igmKeys": {},
    "defaultPalette": "Gruvbox",
    "palettes": [
      {"name": "Gruvbox", "colors": {"text": "#EBDBB2", "bright": "#FBF1C7", "accent": "#D65D0E",
                                     "dim": "#7C6F64", "panel": "#504945", "bg": "#282828"}},
      {"name": "Nord", "colors": {"text": "#D8DEE9", "bright": "#ECEFF4", "accent": "#88C0D0",
                                  "dim": "#616E88", "panel": "#434C5E", "bg": "#2E3440"}},
      {"name": "Dracula", "colors": {"text": "#F8F8F2", "bright": "#FFFFFF", "accent": "#FF79C6",
                                     "dim": "#6272A4", "panel": "#44475A", "bg": "#282A36"}}
    ]
  }
}
```

- **Roles** are the colours a user can change. Each has an `id` and the `name` shown in the Colors menu. Choose them by what the colour does in your theme, not by the colour itself.
- **Palettes** are the presets. Every palette gives a `#RRGGBB` colour for every role.
- **`defaultPalette`** must be what your top-level files show now: the colours already in your `config.json` and drawn in your images. Users without theme options see those files, and the images in section 3 are made from them.
- **`configKeys`** says which `config.json` setting takes which role's colour. `panel` and `bg` aren't used here; the images take them in section 3.

### Step 2: `options/applied.json`

This file records what the top-level files show. You ship it with the default palette's colours:

```json
{
  "variant": null,
  "palette": "Gruvbox",
  "colors": {"text": "#EBDBB2", "bright": "#FBF1C7", "accent": "#D65D0E",
             "dim": "#7C6F64", "panel": "#504945", "bg": "#282828"}
}
```

`variant` is the default variant's id, or `null` when the theme has no variants.

### Step 3: choose the `configKeys`

These are the colour settings PyUI reads from `config.json`:

| Key | What it colours |
| --- | --- |
| `title.color` | Top bar title. Without it, `grid.selectedcolor` is used. |
| `batteryPercentage.color` | Battery percentage. Without it, the title colour is used. |
| `hint.color` | Bottom bar button hints. Without it, `grid.color` is used. |
| `grid.color`, `grid.selectedcolor` | Grid labels, unselected and selected. `grid.color` also colours messages and the on-screen keyboard. |
| `list.color`, `list.selectedcolor` | List text, unselected and selected. Without them, the `grid` colours are used. |
| `currentpage.color`, `total.color` | The page counter, such as `01/10`. |
| `shadowed.shadowedFontColor`, `shadowed.shadowedFontBackdropColor`, `shadowed.shadowedFontSmallColor`, `shadowed.shadowedFontBackdropSmallColor` | Shadowed text and its backdrop. |
| `screensaver.bgColor`, `screensaver.overlayColor` | Screensaver background and overlay. |
| `screensaver.widgets[type=clock].color` | The screensaver's clock. Use `type=date`, `type=battery` or `type=text` for its other widgets. |

`screensaver.widgets` is a list, so `[type=clock]` picks the widgets whose `type` is `clock`. A key is set only when its parent is already in your `config.json`. For example, `hint.color` does nothing unless `config.json` has a `"hint": {...}` object, so add the object first.

The keys are patched in every top-level `config*.json`, including `config_<W>x<H>.json`.

**`igmKeys`** does the same for `igm.json`, the in-game menu's theme, if you ship one. Its colours have an alpha byte (`#RRGGBBAA`), so each key gives the role and the alpha to add. For example, `"colors.accent": {"role": "accent", "suffix": "FF"}` gives `colors.accent` the Accent colour, fully opaque.

With these three steps, a palette change already recolours the text. Your images still show the default palette.

## 3. Recolouring images with the template tool

An image follows the palette through a template, `options/templates/<image path>.tpl`. A template records, for each pixel, either a fixed colour or "this role's colour".

**First, sort out your screen-size folders** (section 5):

- If your theme folder has been used on a device or on the desktop, it can hold `skin_<W>x<H>/`, `icons_<W>x<H>/` and `config_<W>x<H>.json` that PyUI made for a size you don't ship. Delete them.
- Mark every size you do ship, as section 5 shows.

The tool makes no templates in a `skin_<W>x<H>/` or `icons_<W>x<H>/` of a size that isn't marked, because it can't tell that folder from PyUI's copy. It prints one note per such size:

```
note: 752x560 isn't a size the theme ships, so icons_752x560/ and skin_752x560/ look like PyUI's scaled copies and get no templates; delete them, or mark 752x560 as shipped first (tools/theme-options/theme-options-authoring.md, Screen sizes)
```

Then the tool makes templates from your PNGs:

```
python3 tools/theme-options/theme_template_tool.py path/to/Sprout
```

It needs Python 3.8 or newer and nothing else. It is a script in the spruceOS repository's `tools/theme-options/` folder and uses PyUI's `App/PyUI/main-ui/themes/theme_options.py`, so run it from a clone of the repository. The commands here run from the repository's top folder. `--help` lists its options. `python3 -m unittest discover -s tools/theme-options/tests` runs all its tests, which needs Python 3.10 or newer because the engine tests import PyUI; `python3 tools/theme-options/tests/test_theme_template_tool.py` runs only the tool's tests, which work on Python 3.8.

### Paint in the default palette

The tool takes the default palette's colours as keys. A pixel whose colour is exactly a role's default colour (`#282828` for `bg` above) becomes that role. Every other pixel stays as it is. So:

- **Use the exact colours.** `#282829` is not `#282828`, and it stays fixed.
- **Anti-alias with transparency, not blending.** A partly transparent pixel of a role colour keeps its alpha and follows the role. A pixel blended halfway into the background colour is a different colour, so it stays fixed and shows as a fringe under other palettes. Fully transparent pixels are left alone.
- **Give every role your images use a distinct default colour.** If two roles share a default colour, the tool can't tell which one a pixel of that colour means. A shared colour that no image uses is fine; the tool only notes it. Each image that does use it is an error, and gets no template. Here, Sprout's default `bright` was set to the `text` colour:

  ```
  note: role text and role bright share #EBDBB2, so an image that uses that colour is an error
  error: Sprout/skin/ic-MENU.png: ambiguous key colour in the default palette 'Gruvbox': role text and role bright share #EBDBB2, and this image uses it. A pixel of a shared colour can't tell which to follow; make the default palette's colours distinct (or drop the --shade).
  ```

  Change one of them slightly in the default palette and in your art.

### What it writes

For every PNG under the top-level `skin*/` and `icons*/` folders, the tool writes a template when at least one pixel has a role colour. It renders each template back with the default palette and checks that the result equals your PNG exactly. It ends with a summary. Here is the Sprout run:

```
wrote options/templates/icons/32X.png.tpl
...
wrote 1223, unchanged 8, skipped 0 (variant files), 1715 without role colours, 0 stale templates, 0 errors, 0 unshipped sizes skipped, 0 excluded
```

The 8 unchanged templates are the ones that mark Sprout's sizes (section 5).

- **Read the list.** Sprout's dark background `#282828` also appears as stray pixels in hundreds of console icons, so they got templates too, and those pixels follow the Background role. If an image is in the list and you didn't mean it to be, that colour appears in it by chance. Change those pixels, pick a default colour your art doesn't use elsewhere, or leave those images out with `--exclude`. `--exclude 'icons*/*'` keeps every Sprout icon fixed. It takes a path inside the theme, matched case-insensitively as with `fnmatch`, where `*` also matches `/`, and you can repeat it. An excluded image that already has a template is reported as stale.
- **Run it again after every art change.** Templates that haven't changed are left alone and counted as `unchanged`.
- **Run it only on art in the default palette.** If you applied another palette in the same folder, the images now show that palette. No pixel then matches, and every template is reported stale.
- **Check the size notes.** A note for a size you ship means you haven't marked it yet. A note for a size you don't ship means a folder PyUI made is still there, so delete it.
- **It deletes nothing.** If an image no longer has any role colour, its old template is reported as stale, and you delete it yourself. A template at a variant file's path (section 4) is reported as stale too.
- `--dry-run` lists the key colours to paint with, shades included, and what it would write, without writing anything.
- **Single image:** `--in skin/x.png --out options/templates/skin/x.png.tpl --manifest options/manifest.json` converts one file. In this mode it writes the template even when no pixel has a role colour (the template then draws the image as it is), which section 5 needs.

### Shades

A role can also colour shades of itself, such as a lighter edge on a bar. `--shade ROLE:white|black:T` mixes the role's colour toward white or black by `T` thousandths. You can repeat it. Sprout's loading screen `skin/loading-bg.png` uses `#404040`, the Background colour `#282828` mixed 110 thousandths toward white, so this makes it follow the Background role too. `#404040` also appears by chance in hundreds of console icons, so the command keeps the icons fixed with `--exclude` ("Read the list" above):

```
python3 tools/theme-options/theme_template_tool.py path/to/Sprout --shade bg:white:110 --exclude 'icons*/*'
```

Paint each shade in its exact colour under the default palette. Don't compute it yourself: `--dry-run` lists every key colour first.

```
key #D65D0E: role accent
key #282828: role bg
key #FBF1C7: role bright
key #7C6F64: role dim
key #504945: role panel
key #EBDBB2: role text
key #404040: shade bg:white:110
```

Under another palette, each shade is computed from that palette's colour, as the format's Mixing rule describes. A shade that equals a role's colour or another shade is treated like a shared colour: it's an error only in an image that uses it.

On a Sprout copy whose sizes are marked (section 5) and that has no other templates yet, it prints:

```
wrote 387, unchanged 8, skipped 0 (variant files), 1095 without role colours, 0 stale templates, 0 errors, 0 unshipped sizes skipped, 1456 excluded
```

43 of the 387 templates hold the shade: the loading and charging screens in `skin*/`. On a copy that already has icon templates from a run without `--exclude`, those templates are reported as stale. The tool can't make a shade of a shade (a role mixed toward white or black, then mixed again), so pixels of one stay fixed.

## 4. Variants

A variant is a set of files that replaces some top-level files, such as console icons and controller icons:

```json
"variants": {
  "default": "consoles",
  "list": [ {"id": "consoles", "name": "Consoles"}, {"id": "controllers", "name": "Controllers"} ]
}
```

```
options/variants/consoles/icons/gb.png       ← the default's own copy
options/variants/consoles/skin/background.png
options/variants/controllers/icons/gb.png
options/variants/controllers/skin/background.png
```

- **Every variant holds the full set**, including the default. A file that one variant has and the next one doesn't is never removed, so it would keep showing the previous variant.
- **The top-level files show the default variant**, which old PyUI and users who never switch see. Set `applied.json`'s `variant` to the default's id.
- **A template wins over a variant file at the same path.** After a variant switch, the template is rendered over the variant's file, so every variant would show the template's image. The tool therefore makes no template for a variant path and says so:

  ```
  skipped skin/icon-A-54.png: it's a variant file, and a template at that path would override every variant's file
  ```

  An image that changes per variant therefore can't follow the palette as well. Keep recolourable art in files that don't vary.

## 5. Screen sizes

PyUI uses your `skin/`, `icons/` and `config.json` at any screen size you don't ship. At such a size, it makes scaled copies called `skin_<W>x<H>/`, `icons_<W>x<H>/` and `config_<W>x<H>.json`. When the user applies new options, the scaled image folders are out of date, so they are deleted and PyUI makes them again from the newly applied files. The scaled `config_<W>x<H>.json` is kept, because it holds the user's settings, and its colours are patched.

PyUI can't tell your own `skin_752x560/` from a copy it made, so you mark it. A size counts as yours when `options/templates/skin_752x560/` exists, or a `skin_752x560/`, `icons_752x560/` or `config_752x560.json` is in a variant folder. Otherwise, applying deletes your top-level files of that size, and PyUI's scaled copies replace your hand-tuned art.

A theme without variants marks a size with a template in `options/templates/skin_<W>x<H>/`. Before the first full run of the tool, convert one image of each size you ship with single-image mode. This writes a template even when the image has no role colour. In Sprout, every `skin_<W>x<H>/` has a `background.png`, so from the theme folder:

```
for d in skin_*x*/; do
  d=${d%/}
  python3 path/to/spruceOS/tools/theme-options/theme_template_tool.py --in "$d/background.png" \
    --out "options/templates/$d/background.png.tpl" --manifest options/manifest.json
done
```

Only do this for sizes you made yourself. Marking a folder PyUI made freezes it as it was, so it never follows later changes to your `skin/`. Delete PyUI's copies instead. The full run (section 3) then makes the rest of the templates for every marked size, in both `skin_<W>x<H>/` and `icons_<W>x<H>/`.

## 6. Testing and shipping

### Testing on a computer

PyUI runs in a window from a clone of the spruceOS repository. Setup and keys are in [desktop_readme.txt](../../App/PyUI/docs/desktop_readme.txt). It needs Python 3.10 or newer and `python3 -m pip install pysdl2 pysdl2-dll`.

Applying writes into the theme folder: it creates `selected.json`, rewrites the top-level files and changes `applied.json`. **Test on a copy** in a separate folder, never on the folder you ship:

```
mkdir -p ~/theme-test && cp -R path/to/Sprout ~/theme-test/
python3 App/PyUI/main-ui/desktop.py --themes ~/theme-test --theme Sprout --data ~/theme-test-data
```

Then open **Settings > Theme Settings > Colors**, pick a palette and choose **Apply**. Try other sizes with `--res 752x560`. A scripted run saves screenshots and exits:

```
python3 App/PyUI/main-ui/desktop.py --headless --res 640x480 --themes ~/theme-test --theme Sprout \
  --data ~/theme-test-data --out ~/theme-shots \
  --script "right,right,right,a,down,down,down,down,a,a,right,down,down,down,down,down,down,down,a,wait:36,shot:nord"
```

That script opens Settings > Theme Settings > Colors, steps the palette to the next one (palettes are in alphabetical order), moves down past the six roles to Apply, presses it, and saves `nord.png` after the restart. Change the number of `down`s to match your own roles.

### Testing on a device

Copy the theme to the SD card's `Themes/` folder, choose it in Settings > Theme, and use Theme Settings as above. To go back to the shipped state, delete the theme folder and copy it again.

### What goes in the archive

Ship the top-level files showing the default variant and default palette, and in `options/`: `manifest.json`, `applied.json` with the defaults, `templates/` and `variants/`. **Never ship `selected.json`**. It holds a user's choice, and because the archive doesn't include it, reinstalling the theme keeps the user's choice and applies it again.

### Checklist

- [ ] Every palette gives a colour for every role, and the default palette's colours are all different.
- [ ] `defaultPalette` matches the colours in your `config.json` and your art.
- [ ] `applied.json` holds the default variant and the default palette's colours.
- [ ] Each `configKeys` key's parent exists in `config.json`.
- [ ] PyUI's scaled copies (sizes you don't ship) are deleted from the top level, and every size you ship is marked (section 5).
- [ ] The tool ran on art in the default palette, with no errors, and its list held no surprises and it printed no size notes. Stale templates are deleted.
- [ ] `theme_template_tool.py --check path/to/Sprout` reports no errors, and you've read every warning (section 7).
- [ ] Every shipped `skin_<W>x<H>/` has an `options/templates/skin_<W>x<H>/` (or variant files of that size).
- [ ] Every variant folder holds the full set of variant files, and no image under `variants/` has a template.
- [ ] Tested on a copy: at least one other palette and every variant, at two screen sizes.
- [ ] The archive has no `selected.json`, and its top-level files and `applied.json` show the defaults.

## 7. Converting a theme with an agent (or a script)

Each step below is a command whose output says what to do next, so an agent or a script can convert a theme without judging pixels by eye. Work on a copy of the theme. `TOOL` is `python3 tools/theme-options/theme_template_tool.py`.

1. **List the colours:** `TOOL --colours path/to/Sprout`. It works before `options/` exists. It lists every colour of the PNGs the tool would make templates from, most pixels first, with its pixel count, image count and up to three sample paths. `--limit N` sets how many (default 50, `0` for all), and `--exclude` works as in section 3. Below them it lists every colour value in `config.json` and `igm.json` with its key path, written as `configKeys` and `igmKeys` take it, such as `screensaver.widgets[type=clock].color`.
2. **Write `options/manifest.json` and `options/applied.json`** (section 2). The default palette is the exact colours from step 1, and the key paths are copied from it.
3. **Mark the sizes you ship** (section 5). Until a size is marked, the tool skips its `skin_<W>x<H>/` and `icons_<W>x<H>/`, and step 1 only printed a note for them.
4. **List the colours again.** The list now covers every folder the template run processes. Each colour shows the role or `--shade` it keys to (`-> role bg`), and the config values show their role. A role colour in images you didn't expect appears there by chance (section 3).
5. **Make the templates** (section 3), with the same `--shade` and `--exclude` options as in step 4. A glob that matches no image gets a note.
6. **Check the theme:** `TOOL --check path/to/Sprout`. It checks the manifest, `applied.json`, the key maps against the top-level `config*.json`, `igm.json` and each variant's copies of them, every template against its PNG, the variant folders and the leftover scaled copies. It prints one line per finding, `error: <path>: <message>` or `warning: <path>: <message>`, then a summary line. A warning doesn't fail the check, but each one names something to decide on, such as a `configKeys` path that resolves nowhere. `--check` checks every template, whatever `--shade` and `--exclude` the template run used. A template left over for an image you excluded later is reported by step 5 as stale, not by `--check`, so delete it.
7. **Fix and repeat.** Start again from step 4 when the manifest or the art changed, otherwise from step 5, until `--check` reports no errors.

### JSON output

`--json` prints the report as one JSON object on stdout instead. A template run then prints its log on stderr. The output depends only on the theme, so two runs on the same theme print the same thing. Paths, including those in messages, are relative to the theme folder.

- **`--colours`:** `images` (number of images read), `excluded` (paths), `unshippedSizes` (`"WxH"` strings), `distinct` (number of colours), `colours` (list of `colour` `"#RRGGBB"`, `pixels`, `images`, `samples` (up to three paths) and `keysTo` (`"role bg"`, `"shade bg:white:110"`, `"ambiguous: …"` or `null`)), `configColours` (list of `file`, `path`, `value` and `keysTo`), `errors` (list of `path` and `message`, for images that can't be read), and `notes` (strings).
- **`--check`:** `errors` and `warnings` (numbers), and `findings` (list of `level` (`"error"` or `"warning"`), `path` and `message`).
- **Template run:** lists of paths `written`, `unchanged`, `skipped` (variant files), `noRoleColours`, `stale` and `excluded`; `errors` (list of `path` and `message`, for images it can't convert); `unshippedSizes`; and `notes`.
- **When the tool can't run at all**, for example when there's no manifest: `{"error": "<message>"}`.

The tool exits with 1 on an error: a `--check` error, an image `--colours` can't read, an image the template run can't convert, or `{"error": …}`. It exits with 2 for wrong options, and with 0 otherwise.
