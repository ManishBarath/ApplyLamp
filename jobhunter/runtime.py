"""Which Python and browser to use: your .venv and Chrome, or what the Docker image brings."""

import os
import sys
from pathlib import Path

from jobhunter.paths import ROOT as HERE

DOCKER = bool(os.environ.get("JOB_HUNTER_DOCKER"))


def tool(name):
    """A program from the Python environment, such as python or rendercv."""
    own = HERE / ".venv" / "bin" / name
    if not DOCKER and own.exists():
        return str(own)
    return sys.executable if name == "python" else str(Path(sys.executable).with_name(name))


def screen():
    """Is there a display to open a window on?"""
    wayland_or_x = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    return not DOCKER and (sys.platform != "linux" or bool(wayland_or_x))


def launch(p, headless=True):
    if DOCKER and not headless:
        raise ValueError("Docker has no screen to open the form on. Use Read the posting and fill it in there.")
    return p.chromium.launch(channel=None if DOCKER else "chrome", headless=headless)
