# PyUI rules for agents

PyUI is the CFW's menu, not the CFW itself. It must not know where the CFW keeps its files,
which tools it ships, or which CPU it runs on. These rules apply to every Python file under
`App/PyUI/`. They are not style preferences: a change that breaks one is wrong, however small.

Python outside `App/PyUI/` (the CFW's own apps, such as `App/RAOfflineProxy` or `App/Cheevos`)
is not bound by these rules. Code inside PyUI that talks to such an app is.

The unit tests in `App/PyUI/tests/` are not bound by these rules either. They pin the paths and
commands the code resolves to, so they name them literally; and `unittest` wants module-level
helpers in places. They still test through the code's own classes, never around them.

Older code here predates these rules and breaks some of them. Don't copy it, and don't take it
as permission. Don't rewrite unrelated old code to fix it unless asked; do follow the rules in
every line you add or change.

## 1. No hardcoded absolute paths to programs, scripts or data

Python code never writes out an absolute path. A program PyUI runs comes from one of two places:

- **`PATH`**, for a tool run by its bare name: `["qrencode", ...]`, never
  `["/mnt/SDCARD/.../bin/qrencode", ...]`. Putting the right binary on `PATH` is the CFW's job,
  done before PyUI starts.
- **The CFW's config**, for a CFW script: a `...Cmd` key in `py-ui-config.json` (read through a
  `PyUiConfig` getter, like `raproxyCliCmd` or `launchInPyUiCmd`), or a command key on an option in
  `spruce-config.json` (see rule 5). Those JSON values may be full paths: the CFW owns those files.

Data locations (roms, saves, emulators, apps, collections) come from the `Device` or the config
(`PyUiConfig`, `CfwSystemConfig`), not from a literal path written in the code.

**The one exception is `devices/`.** A `Device` subclass is where device-specific paths belong:
its data folders, and the stock firmware's own tools (such as `/usr/miyoo/bin/miyoo_inputd`), which
are not on the CFW's `PATH`. The rest of PyUI asks the `Device` for them. Rules 2 to 5 still apply
inside `devices/`.

Wrong:
```python
CLI = [f"/mnt/SDCARD/spruce/{BIN}/Tailscale/bin/tailscaled", "--socket=/tmp/tailscaled.sock"]
```

## 2. No references to spruce paths

Python under `App/PyUI/`, `devices/` included, never names a path inside the CFW's tree: no
`/mnt/SDCARD/spruce/...`, no `spruce/bin`, `spruce/bin64` or `spruce/scripts`, and no CFW
folders in `Saves/` (like `Saves/spruce`), whether built up with `os.path.join` or an f-string.
If PyUI must run a CFW script or use a CFW file, it comes from the CFW's config (rule 1).

## 3. Classes and instances, no global functions

Every function is a method of a class, and an instance method: callers make an object and
call it. No `def` at module level. Module-level constants and state belong on the class too, as
class attributes.

**A static or class method is allowed only to delegate to an implementation, the way `Device`
does.** A holder keeps one shared object and has nothing but `init(impl)` and a getter; all the
logic lives on the object it hands out, and callers go through it:
`Device.get_device().get_roms_dir()`. A class with no state is still instantiated
(`ProgressBarGeometry().compute(...)`), and a decorator is an object too
(`@Throttle(seconds=15)`).

Older classes that are static throughout (`Theme`, `Language`, `Display`, `PyUiConfig`,
`Controller`...) predate this. A getter added to one follows that class for now; don't make
new classes like them.

**The only exceptions are the entry points `main-ui/mainui.py` and `main-ui/desktop.py`.**
Rule 3 does not apply to them; the other rules do.

Apps outside PyUI import some PyUI names directly (for example
`devices.device_factory.initialize_device`). When a function they import moves into a class,
keep a one-line module-level alias to it with a comment naming who needs it. PyUI's own code
uses the class.

Wrong:
```python
SOCKET = "/tmp/tailscaled.sock"

def status():
    ...

class ServiceStatus:
    @classmethod
    def status(cls):
        ...
```

Right:
```python
class ServiceStatus:
    SOCKET = "/tmp/service.sock"

    def status(self):
        ...

ServiceStatus().status()
```

A shared object, like `Device`:
```python
class Service:
    _impl: ServiceStatus = None

    @staticmethod
    def init(impl: ServiceStatus):
        Service._impl = impl

    @staticmethod
    def get_service() -> ServiceStatus:
        return Service._impl
```

## 4. Never check the platform architecture

No code in PyUI reads `PLATFORM_ARCHITECTURE`, or otherwise branches on the CPU
(`platform.machine()`, `os.uname()`, `"armhf"`, `"aarch64"`, `"bin"` vs `"bin64"`). Choosing the
binary for the CPU is the CFW's job, done through `PATH`. A real hardware difference belongs
in the `Device` subclass for that device.

## 5. No feature-specific code for CFW services

PyUI has no code for any one CFW feature or service (Tailscale, Syncthing, Samba, SSH...): no
modules named after them, no checks for their option keys (`"enableTailscale"`), no calls to
their tools. A CFW feature's settings are declared in the CFW's `spruce-config.json`, and its
behaviour lives in the CFW's shell scripts. PyUI only offers generic keys that any option can use:

| Key | Meaning |
|---|---|
| `options`, `selected` | List option: the values and the saved choice |
| `changeCmd` | Runs with the new value appended, after a change is saved |
| `"type": "freeText"` | Edited with the on-screen keyboard |
| `"type": "info"` | Read-only row; shows what `valueCmd` prints |
| `"type": "action"` | Runs `actionCmd` on A; PyUI shows the script's messages while it runs |
| `valueCmd` | Its output is the row's value |
| `visibleCmd` | The row shows only if this exits 0 |
| `warning` | Yes/no prompt before an option is turned on (`"True"`) |
| `confirm` | Yes/no prompt before an `actionCmd` runs |
| `devices` | Show only on these devices |
| `subMenu` | A nested menu: `display`, `description`, `showWhen`, `visibleCmd`, `devices`, and `options` (any of the above, nesting included) |

If a feature needs something these keys can't express, add a new generic key to
`SettingsMenu` / `CfwSystemConfig` that would make sense for any feature. Don't add a special case.

## 6. Unit tests for new and changed behaviour

Every change to PyUI's behaviour comes with a unit test in `App/PyUI/tests/`, in the same change:

- New code: test what it does, including edge cases such as missing files or bad config.
- Changed code: update the tests that cover it, or add one if there are none.
- Bug fix: add a test that fails without the fix.

Add to the existing `test_*.py` file for that area if there is one, and reuse `tests/support.py`.
Use `unittest` only, no pytest or other packages. Never delete or weaken a test just to make it
pass.

No test is needed when there is no logic to check: comments, log text, renames, pure drawing
code, or code that only works on real hardware. Say so when you finish, and why. If logic is
mixed in with drawing or hardware code, move it into its own method or class and test that.

**Warnings are never allowed.** A test during which Python shows any warning fails
(`tests/support.py` sees to it). Fix the code the warning points to: an unclosed file, socket or
`os.scandir`, for example, belongs in a `with` block. Never silence one, in the code or in the
tests, with `warnings.simplefilter`, `filterwarnings`, `catch_warnings` or `-W ignore`. A test for a
warning the code raises on purpose uses `assertWarns`.

Run them from `App/PyUI`: `python -m unittest discover -s tests -t .`

## 7. Reuse existing helpers

Before writing new code, search PyUI for a helper that already does the job, and use it. This
matters most for menus, display, views, input and text, where most of what you need exists:

- **Settings rows**: the `build_..._entry` methods on `SettingsMenu` (`build_defined_list_entry`,
  `build_enabled_disabled_entry`, `build_numeric_entry`, `build_percent_entry`,
  `build_enum_entry`...). They build the row, show its value and handle its buttons.
- **Lists, grids and prompts**: `ViewCreator`, `ListOfOptionsSelectionMenu`, `UserPrompt`,
  `OnScreenKeyboard`.
- **Drawing, theme and text**: `Display`, `Theme`, `Language`.

If a helper almost fits, extend it or wrap it in a few lines; don't write a parallel version. Its
standard behaviour, such as which buttons do what, is preferred over a custom one unless the user
asks for something else. Add a new helper only when none fits, next to the similar ones.

Wrong: a new class that formats a setting's `<    value    >` text and steps through its choices
on left and right.

Right:
```python
self.build_defined_list_entry(
    primary_text=Language.animation_speed(),
    all_options=[0.5, 1, 1.5, 2, 2.5, 3],
    get_value_func=Device.get_device().animation_divisor,
    set_value_func=Device.get_device().get_system_config().set_animation_speed
)
```

## 8. Images in the pull request for anything visual

A change to what the user sees has images attached to its pull request. That means any visible
change, however small: a new or renamed menu entry, a prompt, a message, an icon, a layout or a
color, not just new features. Show every screen that changed; for a change to an existing screen,
show before and after.

- Render the real screens: `App/PyUI/main-ui/desktop.py --headless --script "..."` saves one with
  each `shot:<name>` step (see `App/PyUI/docs/desktop_readme.txt`).
- Look at the images before using them.
- Attach them to the pull request itself: `gh pr create --attach './menu.png#What it shows'`, or
  `gh pr edit <number> --attach ...` for one that is already open. Don't commit them to the repo.

## 9. One interface for a feature with several providers

When something can be done by more than one provider or method (box art, manuals, cheats, updates,
any online service), it has **one interface**, and everything outside the providers uses only
that. Nobody else imports a provider, checks which one is in use, or knows its addresses, IDs,
login or errors. Swapping, adding or removing a provider then touches one list and no callers.

- **The interface** is an `ABC` that says what the feature needs, in the feature's words and not in
  one provider's. What only some providers have (an account, a list to pick from) is an ordinary
  method with a default that means "none", never an `isinstance` or a name check in the caller.
- **Each provider** implements it in its own module. It may use its own API client; the client
  isn't the interface.
- **One module** chooses the providers and their order. It is the only one that imports them.
  Falling back from one to the next is an implementation of the same interface, made of the others.
- **Tests**: each provider against the interface, callers with a stand-in for it, and one test that
  fails if any other module names a provider.

A second way of doing something PyUI already does goes behind the interface it has. If there is
none, because there was only one way until now, **add the interface first**, move the existing code
behind it, then add the new provider. Never add an `if` for the second one, or a parallel class
that callers choose between. A feature with one provider and no second in sight needs no interface.

**Box art** is the model to copy, in `main-ui/utils/scrapers/`:

| Module | What it is |
|---|---|
| `box_art_source.py` | `BoxArtSource`, the interface |
| `libretro_box_art_source.py`, `screenscraper_box_art_source.py` | The providers |
| `box_art_sources.py` | `BoxArtSources.ORDER`, the providers in order; one the user prefers (`preferred()`) goes first |
| `box_art_scraper.py` | `BoxArtScraper`, which menus use to download art; it knows only `BoxArtSource` |

So a new place to get box art from is a new `BoxArtSource` and an entry in `ORDER`. A new menu or
task that needs art calls `BoxArtScraper`, and never fetches an image itself.

Wrong:
```python
if self.screenscraper.ready():
    self._download_from_screenscraper(...)
else:
    self._download_from_libretro(...)
```

Right:
```python
self.source.download(request)
```

## Before you finish

Check your diff for each rule, from the repo root:
```sh
# Rules 2 and 4, everywhere in PyUI but the tests:
git diff -U0 -- 'App/PyUI/*.py' ':!App/PyUI/tests' | grep -nE '^\+.*(spruce/|Saves/spruce|PLATFORM_ARCHITECTURE|armhf|aarch64|platform\.machine|os\.uname)'
# Rule 1, outside devices/ and the tests:
git diff -U0 -- 'App/PyUI/*.py' ':!App/PyUI/tests' ':!App/PyUI/main-ui/devices' | grep -nE '^\+.*["'"'"']/(mnt|usr|bin|opt|media|userdata|root)/'
# Rule 3, outside the entry points and the tests (check any static or class method is a holder):
git diff -U0 -- 'App/PyUI/*.py' ':!App/PyUI/tests' ':!App/PyUI/main-ui/mainui.py' ':!App/PyUI/main-ui/desktop.py' | grep -nE '^\+(def |\s*@(staticmethod|classmethod))'
```
All three must print nothing, unless the user has agreed to an exception.

CI runs the same checks on every pull request (`.github/scripts/pyui_rules.py`, from the
`pyui` job in `.github/workflows/pr-checks.yml`), plus the unit tests. You can run them
yourself from the repo root: `python .github/scripts/pyui_rules.py <base> HEAD`. For rule 3
it checks the whole tree against `.github/pyui-rule3-allowlist.txt`. **Never edit that
allowlist**, not even to make the check pass: for now only a human maintainer changes it. If
the check fails, change the code to use instances.
