import os
import sys

pyui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "App", "PyUI")
sys.path.insert(0, os.path.join(pyui, "main-ui"))
from utils.py_ui_config import PyUiConfig

PyUiConfig.init(os.path.join(pyui, "py-ui-config.json"))
from utils.scrapers.screenscraper import ScreenScraper

credentials = {"devid": os.environ["SS_DEVID"], "devpassword": os.environ["SS_DEVPASSWORD"]}
with open(ScreenScraper.DEV_FILE, "wb") as f:
    f.write(ScreenScraper._encode_dev(credentials))
if ScreenScraper._load_dev(ScreenScraper.DEV_FILE) != credentials:
    sys.exit(f"{ScreenScraper.DEV_FILE} does not decode back to the credentials")
