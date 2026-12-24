# PyUI rules for agents

PyUI is the CFW's menu, not the CFW itself. It must not know where the CFW keeps its files,
which tools it ships, or which CPU it runs on. These rules apply to every Python file under
`App/PyUI/`. They are not style preferences: a change that breaks one is wrong, however small.

Older code here predates these rules and breaks some of them. Don't copy it, and don't take it
as permission. Don't rewrite unrelated old code to fix it unless asked; do follow the rules in
every line you add or change.

## 1. No hardcoded absolute paths to programs or scripts

Run a program by its bare name and let `PATH` find it: `["qrencode", ...]`, never
`["/mnt/SDCARD/.../bin/qrencode", ...]`. Putting the right binary on `PATH` is the CFW's job,
done before PyUI starts.

Data locations (roms, saves, collections) come from the `Device` or the config
(`PyUiConfig`, `CfwSystemConfig`), not from a literal path written in the code.

Wrong:
```python
CLI = [f"/mnt/SDCARD/spruce/{BIN}/Tailscale/bin/tailscaled", "--socket=/tmp/tailscaled.sock"]
```

## 2. No references to spruce paths

Python under `App/PyUI/` never names a path inside the CFW's tree: no `/mnt/SDCARD/spruce/...`,
no `spruce/bin`, `spruce/bin64` or `spruce/scripts`, whether built up with `os.path.join` or
an f-string. If PyUI must run a CFW script, that command comes from the CFW's config (see rule 5),
or by bare name from `PATH`.

## 3. Classes only, no global functions

Every function is a method of a class: an instance method, a `@classmethod` or a
`@staticmethod`. No `def` at module level. Module-level constants and state belong on the
class too, as class attributes.

Wrong:
```python
SOCKET = "/tmp/tailscaled.sock"

def status():
    ...
```

Right:
```python
class ServiceStatus:
    SOCKET = "/tmp/service.sock"

    @classmethod
    def status(cls):
        ...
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

## Before you finish

Check your diff for each rule, for example:
```sh
git diff -U0 -- App/PyUI | grep -nE '^\+.*(/mnt/SDCARD|spruce/|PLATFORM_ARCHITECTURE|armhf|aarch64|platform\.machine)'
git diff -U0 -- App/PyUI | grep -nE '^\+def '
```
Both must print nothing, unless the user has agreed to an exception.
