import os
import sys

pyui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "App", "PyUI")
sys.path.insert(0, os.path.join(pyui, "main-ui"))
from utils.py_ui_config import PyUiConfig

PyUiConfig.init(os.path.join(pyui, "py-ui-config.json"))
from utils.scrapers.screenscraper import DEV_FILE, _load_dev, _encode_dev

credentials = {"devid": os.environ["SS_DEVID"], "devpassword": os.environ["SS_DEVPASSWORD"]}
with open(DEV_FILE, "wb") as f:
    f.write(_encode_dev(credentials))
if _load_dev(DEV_FILE) != credentials:
    sys.exit(f"{DEV_FILE} does not decode back to the credentials")
