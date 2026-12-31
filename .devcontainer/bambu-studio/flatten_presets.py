"""Write the complete presets that Bambu Studio's command line needs.

Bambu Studio ships each preset as its differences from a parent preset, and only the app combines them. The command line
expects complete presets in `machine_full`, `process_full` and `filament_full`, which the public release lacks. It also
reads the printer's model ID from the printer model files in `machine_full`, and leaves it blank in the sliced file
without them.
"""

import json
import sys
from pathlib import Path
from typing import Any

type Preset = dict[str, Any]


def _complete(preset: Preset, *, presets: dict[str, Preset]) -> Preset:
    complete: Preset = {}
    if "inherits" in preset:
        complete.update(_complete(presets[preset["inherits"]], presets=presets))
    if "include" in preset:
        for name in preset["include"]:
            complete.update(presets[name])
    complete.update(preset)
    return complete


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def _write_json(content: dict[str, Any], *, name: str, output_dir: Path) -> None:
    path = output_dir / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps(content))


def _write_complete_presets(presets: dict[str, Preset], *, output_dir: Path) -> None:
    for name, preset in presets.items():
        if preset["instantiation"] != "true":
            continue
        _write_json(_complete(preset, presets=presets), name=name, output_dir=output_dir)


def main(profiles_dir: Path) -> None:
    vendor_dir = profiles_dir / "BBL"
    index = _read_json(profiles_dir / "BBL.json")
    for preset_type in ("machine", "process", "filament"):
        presets = {entry["name"]: _read_json(vendor_dir / entry["sub_path"]) for entry in index[f"{preset_type}_list"]}
        _write_complete_presets(presets, output_dir=vendor_dir / f"{preset_type}_full")
    for entry in index["machine_model_list"]:
        model = _read_json(vendor_dir / entry["sub_path"])
        _write_json(model, name=entry["name"], output_dir=vendor_dir / "machine_full")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
