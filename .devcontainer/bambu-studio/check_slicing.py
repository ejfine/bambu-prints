"""Slice a small model for the P2S, and fail unless that works and gives the sliced file a thumbnail.

CI runs it when the slicer changes, because glx_osmesa_shim.c may not fit another Bambu Studio version. It is not part of
the devcontainer's own build: a slicer that fails must not keep anyone from opening the devcontainer to fix it.
"""

import os
import subprocess
import tempfile
import zipfile
from pathlib import Path


def main() -> None:
    resources_dir = Path(os.environ["BAMBU_STUDIO_DIR"]) / "resources"
    presets_dir = resources_dir / "profiles" / "BBL"
    machine = presets_dir / "machine_full" / "Bambu Lab P2S 0.4 nozzle.json"
    process = presets_dir / "process_full" / "0.20mm Standard @BBL P2S.json"
    filament = presets_dir / "filament_full" / "Bambu PLA Basic @BBL P2S.json"
    with tempfile.TemporaryDirectory() as output_dir:
        sliced_path = Path(output_dir) / "cube.gcode.3mf"
        _ = subprocess.run(  # noqa: S603 # this is all our own input
            [  # noqa: S607 # the Dockerfile decides where the command is installed
                "bambu-studio-cli",
                f"--load-settings={machine};{process}",
                f"--load-filaments={filament}",
                "--curr-bed-type=Textured PEI Plate",
                "--arrange=1",
                "--slice=0",
                f"--outputdir={output_dir}",
                f"--export-3mf={sliced_path.name}",
                resources_dir / "model" / "Bambu_Cube.stl",
            ],
            check=True,
        )
        with zipfile.ZipFile(sliced_path) as sliced:
            if "Metadata/plate_1.png" not in sliced.namelist():
                raise SystemExit("The sliced file has no thumbnail; see glx_osmesa_shim.c")


if __name__ == "__main__":
    main()
