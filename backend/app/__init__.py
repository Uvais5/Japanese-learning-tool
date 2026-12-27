import os
import sys
from pathlib import Path

# Ensure base Python DLL directory (e.g. Anaconda Library\bin) is discoverable before importing ssl/fastapi
_base_lib_bin = Path(sys.base_prefix) / "Library" / "bin"
if _base_lib_bin.is_dir():
    _lib_str = str(_base_lib_bin)
    if _lib_str not in os.environ.get("PATH", ""):
        os.environ["PATH"] = _lib_str + os.pathsep + os.environ.get("PATH", "")
    if hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(_lib_str)
        except OSError:
            pass
