import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import pyvista as pv
from build123d import Box
from build123d import Cylinder
from build123d import Mesher

SCRIPT = Path(__file__).parents[2] / "src" / "render_preview.py"
PLATE_SIZE = 40
PLATE_THICKNESS = 2  # thin enough that a view from any corner still looks straight through the hole
HOLE_RADIUS = 12


class TestWhenPreviewRendered:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path):
        self.model_path = tmp_path / "plate"
        self.picture_path = tmp_path / "plate.png"
        self.mesher = Mesher()
        self.mesher.add_shape(Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS) - Cylinder(HOLE_RADIUS, PLATE_THICKNESS))

    @pytest.mark.parametrize("file_type", [pytest.param(".3mf", id="3mf"), pytest.param(".stl", id="stl")])
    def test_Given_plate_with_hole_in_its_middle__Then_picture_shows_background_through_hole_and_plate_around_it(
        self, file_type: str
    ):
        model_path = self.model_path.with_suffix(file_type)
        self.mesher.write(model_path)

        _ = subprocess.run(  # noqa: S603 # this is all our own input
            [sys.executable, SCRIPT, model_path, self.picture_path], check=True
        )

        picture = pv.read(self.picture_path)
        width, height, _ = picture.dimensions
        pixels = np.asarray(picture.active_scalars).reshape(height, width, -1)
        middle_row = pixels[height // 2]
        background = pixels[0, 0]
        shows_plate = [bool(np.any(pixel != background)) for pixel in middle_row]
        assert not shows_plate[width // 2]
        assert any(shows_plate[: width // 2])
        assert any(shows_plate[width // 2 :])
