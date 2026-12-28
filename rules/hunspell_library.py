"""Load Hunspell from the system or an explicit shared library path."""

import ctypes
import ctypes.util
import hashlib
from pathlib import Path


def load_hunspell(path):
    hint = "Install Hunspell (Homebrew: brew install hunspell) or pass --hunspell PATH."
    if path is not None:
        name = str(path.resolve())
    else:
        name = ctypes.util.find_library("hunspell-1.7") or ctypes.util.find_library("hunspell")
        if not name:
            for prefix in ("/opt/homebrew", "/usr/local"):
                library = Path(prefix) / "opt/hunspell/lib/libhunspell-1.7.dylib"
                if library.is_file():
                    name = str(library)
                    break
    if not name:
        raise SystemExit(f"Hunspell shared library was not found. {hint}")
    try:
        engine = ctypes.CDLL(name)
    except OSError as error:
        raise SystemExit(f"Could not load Hunspell: {error}. {hint}") from error
    # A linker name alone cannot identify the library after a package upgrade.
    library = Path(name)
    signature = hashlib.sha256(library.read_bytes()).hexdigest() if library.is_absolute() else None
    return engine, signature
