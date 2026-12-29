PyUI startup files
==================

On a cold boot much of PyUI's startup is waiting for the SD card: it loads about
200 small files, one after another. spruce reads them into the page cache while it
is still setting the device up, so they are in memory when PyUI asks for them.

How it works
------------
  - launch.sh exports PYUI_STARTUP_FILES, the path of the list. There is one per
    platform (Saves/spruce/pyui-startup-files-<PLATFORM>.txt), since a card can
    move between devices.
  - After its first frame, PyUI adds the modules and libraries it has loaded to
    that list, one path per line (utils/startup_files.py). It writes only when a
    file is new. Files over 1 MB (Python itself, the GPU driver) are left out:
    reading them whole slowed the rest of the boot by more than PyUI gained.
    Without the variable, PyUI writes no list.
  - runtime.sh calls read_ahead_pyui_files early in the next boot. It is skipped
    when a game is about to resume, as the menu doesn't come first then.

The list is safe to delete; PyUI writes it again. The first boot has none.
