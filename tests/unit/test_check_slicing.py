import random
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / ".devcontainer" / "bambu-studio" / "check_slicing.py"


class TestWhenCheckRun:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        self.slicer_path = tmp_path / "programs" / "bambu-studio-cli"
        monkeypatch.setenv("PATH", str(self.slicer_path.parent))
        monkeypatch.setenv("BAMBU_STUDIO_DIR", str(tmp_path / "bambustudio"))

    def _install_slicer_writing(self, *names: str) -> None:
        self._install_slicer(f"""
import pathlib, sys, zipfile
options = dict(argument.removeprefix("--").split("=", 1) for argument in sys.argv[1:-1])
with zipfile.ZipFile(pathlib.Path(options["outputdir"], options["export-3mf"]), "w") as sliced:
    for name in {names!r}:
        sliced.writestr(name, "")
""")

    def _install_slicer(self, source: str) -> None:
        self.slicer_path.parent.mkdir()
        _ = self.slicer_path.write_text(f"#!{sys.executable}\n{source}")
        self.slicer_path.chmod(0o755)

    def test_Given_slicer_crashes__Then_check_fails(self):
        exit_status = random.randint(1, 255)
        self._install_slicer(f"raise SystemExit({exit_status})")

        with pytest.raises(subprocess.CalledProcessError, match=str(exit_status)):
            _ = runpy.run_path(str(SCRIPT), run_name="__main__")

    def test_Given_sliced_file_without_thumbnail__Then_check_fails(self):
        self._install_slicer_writing("Metadata/plate_1.gcode")

        with pytest.raises(SystemExit, match="thumbnail"):
            _ = runpy.run_path(str(SCRIPT), run_name="__main__")

    def test_Given_sliced_file_with_thumbnail__Then_check_passes(self):
        self._install_slicer_writing("Metadata/plate_1.gcode", "Metadata/plate_1.png")

        _ = runpy.run_path(str(SCRIPT), run_name="__main__")
