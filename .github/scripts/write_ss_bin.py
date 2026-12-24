import os
import sys

pyui = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "App", "PyUI")
sys.path.insert(0, os.path.join(pyui, "main-ui"))
from utils.py_ui_config import PyUiConfig

PyUiConfig.init(os.path.join(pyui, "py-ui-config.json"))
from utils.scrapers.screenscraper import SsDevLogin

credentials = {"devid": os.environ["SS_DEVID"], "devpassword": os.environ["SS_DEVPASSWORD"]}
login = SsDevLogin()
with open(SsDevLogin.FILE, "wb") as f:
    f.write(login.encode(credentials))
if login.load() != credentials:
    sys.exit(f"{SsDevLogin.FILE} does not decode back to the credentials")
