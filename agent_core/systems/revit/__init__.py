"""Revit: an exporter only. It builds a pack's building data from one offline Revit export.

- ``export.py``   writes ``facility.json``, ``scene.glb`` and ``scene.json``:
                  ``python -m agent_core.systems.revit.export export.json geometry.bin packs/<name>``

There is no live adapter (no ``connect``): nothing here talks to a running Revit.
"""
