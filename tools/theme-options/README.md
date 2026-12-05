# Theme options tools

Computer-side tools for PyUI theme options (colour palettes and variants). Nothing in `tools/` ships in a spruceOS release; the device code is `App/PyUI/main-ui/themes/theme_options.py`.

- `theme-options-format.md`: the format the device implements.
- `theme-options-authoring.md`: how to add palettes and variants to a theme.
- `theme_template_tool.py`: makes palette templates from a theme's PNGs, lists its colours (`--colours`) and checks it (`--check`). Python 3.8+, standard library only.
- `tests/`: tests for the tool and the device engine.

From the repository's top folder:

```
python3 tools/theme-options/theme_template_tool.py --help
python3 -m unittest discover -s tools/theme-options/tests
```

The full test run needs Python 3.10 or newer, because the engine tests import PyUI. The tool's own tests run on Python 3.8 and newer:

```
python3 tools/theme-options/tests/test_theme_template_tool.py
```

The tests folder is not a package, so `discover` takes it as `-s` without `-t`; from inside `tools/theme-options` it is `python3 -m unittest discover -s tests`.
