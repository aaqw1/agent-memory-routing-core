"""Find a domain, a system or a planner by its short name: ``<folder>/<name>``, and nothing else.

The three folders (``domains/`` beside this package, ``systems/`` and ``llm/`` in it) each load what is in them by name,
so adding one is adding a file or a folder: no list has to be edited. A name must be a plain
identifier. That is what keeps a data file such as ``pack.json`` from making the loader import a
module from anywhere else.
"""
from __future__ import annotations

import importlib
import pkgutil
import re
from types import ModuleType

_NAME = re.compile(r"[a-z][a-z0-9_]*\Z")


def names(package: ModuleType) -> list[str]:
    """What is in the folder of ``package``."""
    return sorted(m.name for m in pkgutil.iter_modules(package.__path__) if not m.name.startswith("_"))


def find(package: ModuleType, name: str, kind: str) -> ModuleType:
    """The module ``<package>.<name>``; a ValueError that lists what exists when there is none."""
    known = ", ".join(names(package)) or "none"
    if not isinstance(name, str) or not _NAME.match(name):
        raise ValueError(f'"{name}" is not the name of a {kind} (known: {known})')
    target = f"{package.__name__}.{name}"
    try:
        return importlib.import_module(target)
    except ModuleNotFoundError as error:
        if error.name != target:
            raise                   # it exists; something it needs is not installed
        raise ValueError(f'no {kind} named "{name}" (known: {known})') from None
