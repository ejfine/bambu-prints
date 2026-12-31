import random
import runpy
import sys
from pathlib import Path

import numpy as np
import pytest
import pyvista as pv
from build123d import Box
from build123d import Cylinder
from build123d import Mesher
from build123d import Part
from build123d import Pos
from build123d import Sphere
from pytest_mock import MockerFixture

SCRIPT = Path(__file__).parents[2] / "src" / "render_preview.py"
PLATE_SIZE = 40
PLATE_THICKNESS = 2  # thin enough that a view from any corner still looks straight through the hole
HOLE_RADIUS = 6


def _plate_with_hole_at_its_right_and_back() -> Part:
    toward_right_and_back = Pos(PLATE_SIZE / 4, PLATE_SIZE / 4)
    return Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS) - toward_right_and_back * Cylinder(HOLE_RADIUS, PLATE_THICKNESS)


def _place_of_hole(pixels: np.ndarray) -> str:
    background = pixels[-1, -1]
    shows_plate = np.any(pixels != background, axis=2)
    plate_on_left = np.logical_or.accumulate(shows_plate, axis=1)
    plate_on_right = np.logical_or.accumulate(shows_plate[:, ::-1], axis=1)[:, ::-1]
    rows, columns = np.nonzero(~shows_plate & plate_on_left & plate_on_right)
    assert len(rows) > 0, "no hole in the picture"
    height, width, _ = pixels.shape
    vertical = "upper" if np.median(rows) < height / 2 else "lower"
    horizontal = "left" if np.median(columns) < width / 2 else "right"
    return f"{vertical} {horizontal}"


class TestWhenPreviewRendered:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path, mocker: MockerFixture):
        self.folder = tmp_path
        self.mocker = mocker

    def _picture_of(self, part: Part, *options: str, file_type: str = ".3mf") -> np.ndarray:
        model_path = self.folder / f"model{file_type}"
        picture_path = self.folder / "picture.png"
        mesher = Mesher()
        mesher.add_shape(part)
        mesher.write(model_path)
        _ = self.mocker.patch.object(sys, "argv", [str(SCRIPT), str(model_path), str(picture_path), *options])
        _ = runpy.run_path(str(SCRIPT), run_name="__main__")
        picture = pv.read(picture_path)
        width, height, _ = picture.dimensions
        rows_from_the_bottom_up = np.asarray(picture.active_scalars).reshape(height, width, -1)
        return rows_from_the_bottom_up[::-1]

    @pytest.mark.parametrize(
        ("view", "expected_place"),
        [
            pytest.param("front", "upper right", id="front"),
            pytest.param("back", "lower left", id="back-swaps-both"),
            pytest.param("top", "upper right", id="top"),
            pytest.param("bottom", "upper left", id="bottom-swaps-left-and-right"),
        ],
    )
    def test_Given_plate_with_hole_at_its_right_and_back__When_view_chosen__Then_hole_is_where_that_view_shows_it(
        self, view: str, expected_place: str
    ):
        pixels = self._picture_of(_plate_with_hole_at_its_right_and_back(), "--view", view)

        assert _place_of_hole(pixels) == expected_place

    def test_Given_same_part_as_3mf_and_as_stl__Then_pictures_are_the_same(self):
        part = Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS)

        picture_from_3mf = self._picture_of(part, file_type=".3mf")
        picture_from_stl = self._picture_of(part, file_type=".stl")

        assert np.array_equal(picture_from_3mf, picture_from_stl)

    def test_Given_sphere_so_no_edges_to_outline__Then_sphere_still_shown(self):
        pixels = self._picture_of(
            Sphere(random.uniform(1, 100)), "--view", random.choice(["front", "back", "top", "bottom"])
        )

        height, width, _ = pixels.shape
        background = pixels[-1, -1]
        assert not np.array_equal(pixels[height // 2, width // 2], background)

    def test_Given_plate_with_hole_at_its_right_and_back__When_no_view_chosen__Then_each_quarter_shows_another_view(
        self,
    ):
        pixels = self._picture_of(_plate_with_hole_at_its_right_and_back())

        height, width, _ = pixels.shape
        upper, lower = pixels[: height // 2], pixels[height // 2 :]
        front, back = upper[:, : width // 2], upper[:, width // 2 :]
        top, bottom = lower[:, : width // 2], lower[:, width // 2 :]
        assert _place_of_hole(front) == "upper right"
        assert _place_of_hole(back) == "lower left"
        assert _place_of_hole(top) == "upper right"
        assert _place_of_hole(bottom) == "upper left"

    def test_Given_pocket_one_print_layer_deep__When_seen_from_top__Then_edge_whose_wall_faces_away_is_outlined(self):
        print_layer = 0.2
        pocket = Pos(0, 0, PLATE_THICKNESS / 2) * Box(PLATE_SIZE / 4, PLATE_SIZE / 4, print_layer * 2)

        pixels = self._picture_of(Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS) - pocket, "--view", "top")

        height, width, _ = pixels.shape
        from_pocket_toward_front = pixels[height // 2 : height * 3 // 4, width // 2].mean(axis=1)
        assert from_pocket_toward_front.min() < np.median(from_pocket_toward_front) / 2
