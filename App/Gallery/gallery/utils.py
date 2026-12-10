#!/usr/bin/env python3

import os
import re
import time
from typing import List, Dict
from pathlib import Path
from dataclasses import dataclass

from views.grid_or_list_entry import GridOrListEntry

from gallery.views.display import CustomDisplay


@dataclass
class ViewResult:
    index: int
    reload_files: bool

@dataclass
class FilterResult:
    filter_key: (str | None)
    clear: bool

def generate_entries(files: List[Path]) -> List[GridOrListEntry]:
    entries = []

    for f in files:
        if f.exists():
            if f.suffix.lower() in [".png", ".jpg", ".jpeg", ".bmp"]:
                    entries.append(GridOrListEntry(primary_text=" ", image_path=str(f)))

    return entries

def get_image_files() -> List[GridOrListEntry]:
    spath = Path("/mnt/SDCARD/Saves/screenshots")
    files = sorted(spath.rglob("*"), key=os.path.getmtime, reverse=True)

    return generate_entries(files)

def cleanup_name(fname: str):
    p = Path(fname)
    name = p.stem

    name = re.sub(r"\([^)]*\)", "", name)
    name = re.sub(r"\[[^\]]*\]", "", name)
    name = re.sub(r"^\d+\.", "", name)
    name = re.sub(r"(-|_)?(\d{6}-\d{6}|\d{4}[-.]\d{2}[-.]\d{2}[_ ]\d{2}[-.]\d{2}[-.]\d{2}(?:\.\d+)?)", "", name)
    name = re.sub(r"(_|\.)?\d+$", "", name)
    name = name.replace("_", " ")
    name = name.strip()

    return name

def generate_filters(entries: List[GridOrListEntry]) -> Dict[str, List[Path]]:
    filters = {}

    for f in entries:
        dkey = cleanup_name(f.image_path)
        ipath = Path(f.image_path)

        try:
            filters[dkey].append(ipath)
        except KeyError:
            filters[dkey] = []
            filters[dkey].append(ipath)

    return filters

def verify_filter(image_list: List[GridOrListEntry],
                  filters: Dict[str, List[Path]],
                  current_filter: None|str) -> tuple[List[GridOrListEntry], str] | None:

    if current_filter:
        filtered = filters[current_filter]
        image_list = generate_entries(filtered)

        if not image_list:
            image_list = get_image_files()
            current_filter = None
            filters = generate_filters(image_list)
    else:
        image_list = get_image_files()

    return (image_list, current_filter)

def no_images_screen() -> None:
    CustomDisplay.clear("")

    notfound = "/mnt/SDCARD/spruce/imgs/notfound.png"
    CustomDisplay.render_image_and_text(notfound, "No screenshots found.", 35, 25, 75)
    CustomDisplay.present()

    time.sleep(3)
