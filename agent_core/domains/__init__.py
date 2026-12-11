"""Domains: the logic of one field of work. One folder per domain, found by name.

The core reads a question word by word, remembers, learns a reviewed route,
calls tools and refuses rather than guess. It does not know what a level, a
room or a unit is. A domain supplies that:

- ``handlers``     one ``do_<intent>(p)`` method per kind of question it answers
- ``new_session``  what a conversation remembers between turns

This is logic, not memory: what the words of one site mean, its playbooks and
its learned routes are data, and live in that site's pack (``packs/<site>/``).
A pack names its domain in ``pack.json`` (``"domain": "aec"``).

    from agent_core import Pack, domains
    pack = Pack.load("packs/snowdon")               # its pack.json names the domain
    pack = Pack.load("packs/yours", domain=mine)    # or pass a Domain object from your own code

To add a domain, add a folder here with ``DOMAIN = YourDomain()`` in its
``__init__.py``. No list has to be edited. A name in ``pack.json`` must be a
plain identifier, so a data file can only pick a domain that is in this folder.

Not swappable yet: the rules that read a question (``router/rules.py``), the
vocabulary lookups (``memory/semantic.py``) and the words in ``locale/`` are
still written for buildings. Until they are split, a second domain can change
how questions are answered, not how they are read. docs/RESTRUCTURE_PLAN.md
tracks that work.
"""
from __future__ import annotations

import sys
from typing import Any

from .. import registry
from ..memory.session import new_session
from ..router.handlers import CoreHandlers

DEFAULT = "aec"         # for a pack.json written before packs named their domain


class Domain:
    """What the core asks of a domain. The defaults answer nothing but help, a known gap and "can't answer"."""

    name: str = ""
    handlers: type = CoreHandlers       # mixed into the turn: one ``do_<intent>(p)`` per intent

    def new_session(self) -> dict[str, Any]:
        """A fresh conversation. Plain JSON, so any transport (web page, HTTP, CLI) can carry it."""
        return new_session()


def names() -> list[str]:
    """The domains in this folder."""
    return registry.names(sys.modules[__name__])


def load(name: str | None = None) -> Domain:
    """The domain ``name``; the default one when a pack names none."""
    return registry.find(sys.modules[__name__], DEFAULT if name is None else name, "domain").DOMAIN
