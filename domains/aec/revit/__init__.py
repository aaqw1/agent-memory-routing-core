"""Revit, for buildings: an exporter only. It builds a pack's building data from one offline Revit export.

- ``export.py``   writes ``facility.json``, ``scene.glb`` and ``scene.json``:
                  ``python -m domains.aec.revit.export export.json geometry.bin path/to/pack --name ... --site ...``

There is no live adapter (no ``connect``): nothing here talks to a running Revit.
"""
