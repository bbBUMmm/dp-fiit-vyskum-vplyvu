"""Výskum AI vo výučbe -- the production web application.

Every part that ran as a separate process in the school kit (9 lesson servers,
21 test runners, the code issuer, the data check) runs here in one process,
behind one address. Schools, classes and class sessions are data, not ports.

The research core -- pedagogy, PEQI, privacy, consent texts, tests, scoring --
is in `app/core/`, copied from the repository with two documented additions
(see docs/ARCHITECTURE.md). Its modules import each other flat (`import
linkage`), as in the kit, so `app/core` is put on the import path here.
"""
from __future__ import annotations

import sys
from pathlib import Path

__version__ = "1.0.0"

CORE = Path(__file__).resolve().parent / "core"
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))
