"""Start a headless Firefox (Selenium + geckodriver, fresh temp profile).

Uses the snap's Firefox binary directly (the /usr/bin/firefox wrapper needs snap-confine
privileges that a sandboxed shell lacks). Override with ASC_FIREFOX / ASC_GECKODRIVER.
"""

import json
import os
import shutil
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

SNAP = Path("/snap/firefox/current/usr/lib/firefox")


def firefox_paths() -> tuple[str | None, str | None]:
    b = os.environ.get("ASC_FIREFOX") or (
        str(SNAP / "firefox") if SNAP.exists() else shutil.which("firefox")
    )
    g = os.environ.get("ASC_GECKODRIVER") or (
        str(SNAP / "geckodriver") if SNAP.exists() else shutil.which("geckodriver")
    )
    return b, g


def start(
    width: int = 1400,
    height: int = 900,
    headless: bool | None = None,
    prefs: dict | None = None,
):
    b, g = firefox_paths()
    if not b or not g:
        raise RuntimeError("no firefox/geckodriver")
    if headless is None:
        headless = not os.environ.get("ASC_HEADED")
    o = Options()
    o.binary_location = b
    if headless:
        o.add_argument("-headless")
    for k, v in {
        **(prefs or {}),
        **json.loads(os.environ.get("ASC_FF_PREFS", "{}")),
    }.items():
        o.set_preference(k, v)
    svc = Service(executable_path=g, log_output=os.devnull)
    d = webdriver.Firefox(options=o, service=svc)
    d.set_window_size(width, height)
    return d
