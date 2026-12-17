"""Domains: the logic of one field of work, one folder each. Not part of the core.

The core (``agent_core/``) is the same for every field. A domain teaches it one:
how its questions are read, its words in each language, the handlers that answer,
its data tools, and how the LLM and the golden set speak of it. What it must and
may provide is ``agent_core.domain.Domain``.

- ``aec/``   buildings and facilities: levels, rooms, assets; also ``aec/revit/``,
             which exports a building's data from Revit into a pack

A pack names its domain in ``pack.json`` (``"domain": "aec"``), and the core finds
the folder of that name here. To add a field, add a folder with
``DOMAIN = YourDomain()`` in its ``__init__.py``; ``tests/test_second_domain.py``
shows a small one, a warehouse.
"""
