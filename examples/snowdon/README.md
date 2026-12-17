# The worked example: Snowdon Towers

One building, served by the core (`agent_core/`) with the buildings domain (`domains/aec/`). The building is
Snowdon Towers, Autodesk's public sample, exported once from Revit 2024. Every asset property (status, remaining
life, manufacturer) is invented and describes no real equipment.

Everything about this one building is in this folder. Nothing outside it opens it on its own: a command is given
the pack, and the pack names its domain (`"domain": "aec"` in `pack/pack.json`).

| | What it is |
|---|---|
| `pack/` | The building's data, with no code: skills (`skill.md`), glossary, learned routes, the golden set (`evals.jsonl`, the questions and the answers they must keep), the saved building data (`facility.json`) and the 3D scene |
| `demo/` | The browser demo. The page runs the core in the browser (Pyodide) on this pack |
| `benchmark/` | The LLM benchmark on this building: the recorded runs, the [results](benchmark/BENCHMARK.md), and the [labeling rules](benchmark/labeling/LABELING.md) with the labels |
| `serve_demo.py` | Serves the demo on this computer only |
| `build_demo_manifest.py` | Writes `demo/files.json`, the list of files the page loads |
| `replay_benchmark.py` | Plays the recorded benchmark again through today's rules and check, without a model |

From the repository's root folder:

```
python examples/snowdon/serve_demo.py                # the demo, at http://127.0.0.1:8030/demo/
python -m agent_core examples/snowdon/pack --trace   # chat in the terminal; type quit to leave
python -m agent_core.eval examples/snowdon/pack      # the golden set
python examples/snowdon/replay_benchmark.py          # the recorded benchmark, replayed
python examples/snowdon/build_demo_manifest.py       # after a change to what the agent imports or opens
```

On GitHub Pages the page is published at `/demo/`, with the core, the domains and this pack beside it
(`.github/workflows/pages.yml`); `serve_demo.py` serves it the same way.

## How the building data was made

`facility.json`, `scene.glb` and `scene.json` came from one Revit export, through the buildings domain's
exporter. The export itself is not in the repository. To make them again from it:

```
python -m domains.aec.revit.export export.json geometry.bin out/ --name "Snowdon Towers (Autodesk sample)" --source-name "Autodesk Snowdon Towers sample (Revit 2024)" --site SNOWDON --asset-family HeatRecoveryUnit --asset-label "Heat Recovery Unit"
```

It writes into `out/`, a new folder; compare before you copy anything into `pack/`.
