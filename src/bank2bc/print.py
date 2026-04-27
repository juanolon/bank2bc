import io
import os
from pdfplumber import display as pdisplay
import subprocess


def _is_kitty() -> bool:
    return "KITTY_WINDOW_ID" in os.environ or os.environ.get("TERM") == "xterm-kitty"


def display_image(img: pdisplay.PageImage, title: str):
    print(title)

    if _is_kitty():
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        subprocess.run(["kitty", "+kitten", "icat"], input=buf.getvalue(), check=True)
