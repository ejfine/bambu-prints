import json
import random
import runpy
import sys
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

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

from tests.unit.project_fixtures import COLORS_IN_FILAMENTS_FILE
from tests.unit.project_fixtures import COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT
from tests.unit.project_fixtures import FILAMENTS_FILE
from tests.unit.project_fixtures import JOINTED_BAR_PROJECT
from tests.unit.project_fixtures import MESHES_FILE
from tests.unit.project_fixtures import PAINT_IN_PAINTED_BOX_PROJECT
from tests.unit.project_fixtures import PAINTED_BOX_PROJECT
from tests.unit.project_fixtures import PLATE_FILE
from tests.unit.project_fixtures import SETTINGS_FILE
from tests.unit.project_fixtures import TWO_BOXES_PROJECT
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import write_project
from tests.unit.project_fixtures import xml

MODULE = "bambu_prints.render_preview"
PLATE_SIZE = 40
PLATE_THICKNESS = 2  # thin enough that a view from any corner still looks straight through the hole
HOLE_RADIUS = 6
# The colors of the two filaments in the two-boxes project, #FF6A13 and #0A2989; project_fixtures says how it was made.
FIRST_FILAMENT_IN_TWO_BOXES_PROJECT = (255, 106, 19)
SECOND_FILAMENT_IN_TWO_BOXES_PROJECT = (10, 41, 137)
# The color of the one filament in the jointed-bar project, #00AE42, and a second one for tests that add a filament.
ONLY_FILAMENT_IN_JOINTED_BAR_PROJECT = (0, 174, 66)
SECOND_FILAMENT_ADDED_TO_JOINTED_BAR_PROJECT = (10, 41, 137)
SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN = 0.01
LIKENESS_THAT_TELLS_A_PALE_COLOR_FROM_WHITE = 0.999

type Color = tuple[int, int, int]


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


def _likeness_to(color: Color, pixels: np.ndarray) -> np.ndarray:
    """Say for each pixel how nearly it is the given color made lighter or darker, as light on a surface makes it.

    1 means exactly so. Black, which outlines are drawn in, comes out as 0, although it is the darkest shade of every
    color.
    """
    drawn = pixels[..., :3].astype(float)
    brightness = np.linalg.norm(drawn, axis=-1)
    return np.asarray((drawn @ np.array(color, dtype=float)) / (np.maximum(brightness, 1) * np.linalg.norm(color)))


def _is_shade_of(color: Color, pixels: np.ndarray) -> np.ndarray:
    as_alike_as_shading_leaves_a_filaments_color = 0.97
    return np.asarray(_likeness_to(color, pixels) > as_alike_as_shading_leaves_a_filaments_color)


def _pixel_is_shade_of(color: Color, pixel: np.ndarray) -> bool:
    return bool(_is_shade_of(color, pixel))


def _write_two_boxes_project_with_a_filament_named_by_the_part_of_its_tall_box(filament: int, *, path: Path) -> None:
    # the tall box is the last object in Bambu Studio's settings file, where a part can name a filament of its own
    files = files_of(TWO_BOXES_PROJECT)
    settings = xml(files[SETTINGS_FILE])
    [part_of_the_tall_box] = settings.findall("object")[-1].iterfind("part")
    _ = ET.SubElement(part_of_the_tall_box, "metadata", key="extruder", value=str(filament))
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)


def _write_painted_box_project(*, paint: str, filament_of_the_box: int, path: Path) -> None:
    # The paint is a code on two triangles in the project's file of meshes, and the box's filament is an entry in
    # Bambu Studio's settings file, which the kept project sets to the first filament.
    files = files_of(PAINTED_BOX_PROJECT)
    kept_paint = f'paint_color="{PAINT_IN_PAINTED_BOX_PROJECT}"'.encode()
    files[MESHES_FILE] = files[MESHES_FILE].replace(kept_paint, f'paint_color="{paint}"'.encode())
    filament_entry = f'key="extruder" value="{filament_of_the_box}"'.encode()
    files[SETTINGS_FILE] = files[SETTINGS_FILE].replace(b'key="extruder" value="1"', filament_entry)
    write_project(files, path=path)


def _write_jointed_bar_project_with_the_top_of_its_bar_painted_for_a_second_filament(path: Path) -> None:
    # The bar is the first mesh in the project's file of meshes, and its top is where its vertices are highest. The
    # project comes with one filament, so the second, which the paint code "8" stands for, is added to its colors.
    files = files_of(JOINTED_BAR_PROJECT)
    filaments = json.loads(files[FILAMENTS_FILE])
    red, green, blue = SECOND_FILAMENT_ADDED_TO_JOINTED_BAR_PROJECT
    filaments[COLORS_IN_FILAMENTS_FILE] = [*filaments[COLORS_IN_FILAMENTS_FILE], f"#{red:02X}{green:02X}{blue:02X}"]
    files[FILAMENTS_FILE] = json.dumps(filaments).encode()
    meshes = xml(files[MESHES_FILE])
    bar = next(meshes.iterfind(".//{*}mesh"))
    heights = [float(vertex.attrib["z"]) for vertex in bar.iterfind("{*}vertices/{*}vertex")]
    for triangle in bar.iterfind("{*}triangles/{*}triangle"):
        corners = [int(triangle.attrib[corner]) for corner in ("v1", "v2", "v3")]
        if min(heights[corner] for corner in corners) == max(heights):
            triangle.set("paint_color", "8")
    files[MESHES_FILE] = ET.tostring(meshes)
    write_project(files, path=path)


def _write_two_boxes_project_without_the_colors_of_its_filaments(path: Path) -> None:
    files = files_of(TWO_BOXES_PROJECT)
    del files[FILAMENTS_FILE]
    write_project(files, path=path)


def _write_painted_box_project_with_wholly_see_through_colors(path: Path) -> None:
    # after its six digits for red, green and blue, a color can carry two for how solid it is, "00" being not at all
    files = files_of(PAINTED_BOX_PROJECT)
    filaments = json.loads(files[FILAMENTS_FILE])
    filaments[COLORS_IN_FILAMENTS_FILE] = [f"{color}00" for color in filaments[COLORS_IN_FILAMENTS_FILE]]
    files[FILAMENTS_FILE] = json.dumps(filaments).encode()
    write_project(files, path=path)


def _write_painted_box_project_with_its_mesh_in_the_file_of_its_plate(path: Path) -> None:
    # Some projects keep every mesh in the file that lists the plate, where a component then names a mesh by its
    # number alone. The mesh goes in front of the object that uses it, and the file it came from is left out.
    files = files_of(PAINTED_BOX_PROJECT)
    plate = xml(files[PLATE_FILE])
    [resources] = plate.iterfind("{*}resources")
    [mesh_of_the_box] = xml(files.pop(MESHES_FILE)).iterfind("{*}resources/{*}object")
    resources.insert(0, mesh_of_the_box)
    [component] = plate.iterfind(".//{*}component")
    [path_attribute] = [name for name in component.attrib if name.endswith("}path")]
    del component.attrib[path_attribute]
    files[PLATE_FILE] = ET.tostring(plate)
    write_project(files, path=path)


class TestWhenPreviewRendered:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path, mocker: MockerFixture):
        self.folder = tmp_path
        self.mocker = mocker

    def _picture_of(self, part: Part, *options: str, file_type: str = ".3mf") -> np.ndarray:
        model_path = self.folder / f"model{file_type}"
        mesher = Mesher()
        mesher.add_shape(part)
        mesher.write(model_path)
        return self._picture_of_model(model_path, *options)

    def _picture_of_model(self, model_path: Path, *options: str) -> np.ndarray:
        picture_path = self.folder / "picture.png"
        _ = self.mocker.patch.object(sys, "argv", [MODULE, str(model_path), str(picture_path), *options])
        _ = runpy.run_module(MODULE, run_name="__main__")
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

    def test_Given_bambu_studio_project_whose_bar_has_a_negative_slab_across_its_middle__When_seen_from_top__Then_bar_drawn_with_a_gap_through_its_middle_and_no_slab_sticking_out(
        self,
    ):
        pixels = self._picture_of_model(JOINTED_BAR_PROJECT, "--view", "top")

        _, width, _ = pixels.shape
        drawn = np.any(pixels != pixels[-1, -1], axis=2)
        rows_of_the_bar = np.flatnonzero(drawn[:, width // 4])
        assert len(rows_of_the_bar) > 0, "no bar in the picture"
        top_of_the_bar, bottom_of_the_bar = int(rows_of_the_bar[0]), int(rows_of_the_bar[-1])
        through_the_middle = drawn[:, width // 2]
        drawn_between_top_and_bottom = np.count_nonzero(through_the_middle[top_of_the_bar : bottom_of_the_bar + 1])

        assert np.count_nonzero(through_the_middle[:top_of_the_bar]) == 0
        assert np.count_nonzero(through_the_middle[bottom_of_the_bar + 1 :]) == 0
        assert drawn_between_top_and_bottom < bottom_of_the_bar + 1 - top_of_the_bar

    def test_Given_bambu_studio_project_whose_boxes_use_two_filaments__When_seen_from_top__Then_each_box_drawn_in_the_color_of_its_filament(
        self,
    ):
        pixels = self._picture_of_model(TWO_BOXES_PROJECT, "--view", "top")

        in_first_color = _is_shade_of(FIRST_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)
        in_second_color = _is_shade_of(SECOND_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)
        assert in_first_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        assert in_second_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        middle_column_of_first_color = np.median(np.nonzero(in_first_color)[1])
        middle_column_of_second_color = np.median(np.nonzero(in_second_color)[1])

        assert middle_column_of_second_color < middle_column_of_first_color

    def test_Given_bambu_studio_project_whose_tall_box_names_the_second_filament_and_has_a_part_that_names_the_first__When_seen_from_top__Then_nothing_drawn_in_the_color_of_the_second(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_with_a_filament_named_by_the_part_of_its_tall_box(1, path=model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        in_first_color = _is_shade_of(FIRST_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)
        assert in_first_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        in_second_color = _is_shade_of(SECOND_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)

        assert np.count_nonzero(in_second_color) == 0

    def test_Given_model_whose_file_says_nothing_about_colors__When_seen_from_top__Then_its_top_drawn_in_the_neutral_color(
        self,
    ):
        flat_box = Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS)

        pixels = self._picture_of(flat_box, "--view", "top", file_type=random.choice([".3mf", ".stl"]))

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]
        neutral_color = pv.Color(runpy.run_module(MODULE)["NEUTRAL_COLOR"]).int_rgb

        assert float(_likeness_to(neutral_color, middle_of_the_top)) > LIKENESS_THAT_TELLS_A_PALE_COLOR_FROM_WHITE

    @pytest.mark.parametrize(
        ("paint", "filament_of_the_box", "filament_painted"),
        [
            pytest.param("8", 1, 2, id="8-is-the-second-filament"),
            pytest.param("4", 2, 1, id="4-is-the-first-filament"),
            pytest.param("0C", 1, 3, id="0C-is-the-third-filament"),
            pytest.param("1C", 1, 4, id="1C-is-the-fourth-filament-counting-on-from-the-third"),
        ],
    )
    def test_Given_bambu_studio_project_whose_box_has_its_top_painted_with_the_code_of_another_filament__When_seen_from_top__Then_top_drawn_in_that_filaments_color_and_sides_in_the_color_of_the_boxes_own(
        self, paint: str, filament_of_the_box: int, filament_painted: int
    ):
        color_painted = COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT[filament_painted - 1]
        color_of_the_box = COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT[filament_of_the_box - 1]
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_painted_box_project(paint=paint, filament_of_the_box=filament_of_the_box, path=model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(color_painted, middle_of_the_top)
        assert _is_shade_of(color_of_the_box, pixels).mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN

    def test_Given_bambu_studio_project_whose_box_has_its_top_triangles_split_between_two_other_filaments__When_seen_from_top__Then_top_drawn_in_the_color_of_one_of_the_two(
        self,
    ):
        # Bambu Studio writes a split triangle from its last part back to how it is split: here two parts for the
        # third filament ("0C" each), two for the second ("8" each), then "3" for a triangle split along all its sides.
        split_between_second_and_third = "0C0C883"
        _, second_color, third_color, _ = COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_painted_box_project(paint=split_between_second_and_third, filament_of_the_box=1, path=model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]
        colors_it_is_a_shade_of = [
            color for color in (second_color, third_color) if _pixel_is_shade_of(color, middle_of_the_top)
        ]

        assert len(colors_it_is_a_shade_of) == 1

    def test_Given_bambu_studio_project_whose_box_has_its_top_triangles_split_between_paint_and_no_paint__When_seen_from_top__Then_top_drawn_in_the_painted_color_or_the_boxes_own(
        self,
    ):
        # as above, with three parts for the second filament ("8" each) after one part that is not painted ("0")
        split_between_second_and_unpainted = "08883"
        color_of_the_box, second_color, *_ = COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_painted_box_project(paint=split_between_second_and_unpainted, filament_of_the_box=1, path=model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]
        colors_it_is_a_shade_of = [
            color for color in (color_of_the_box, second_color) if _pixel_is_shade_of(color, middle_of_the_top)
        ]

        assert len(colors_it_is_a_shade_of) == 1

    def test_Given_bambu_studio_project_whose_bar_is_painted_on_top_for_a_second_filament_and_cut_by_a_negative_slab__When_seen_from_top__Then_top_of_a_half_drawn_in_the_second_color_and_sides_in_the_bars_own(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_jointed_bar_project_with_the_top_of_its_bar_painted_for_a_second_filament(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_left_half = pixels[height // 2, width // 4]
        in_own_color = _is_shade_of(ONLY_FILAMENT_IN_JOINTED_BAR_PROJECT, pixels)

        assert _pixel_is_shade_of(SECOND_FILAMENT_ADDED_TO_JOINTED_BAR_PROJECT, middle_of_the_left_half)
        assert in_own_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN

    def test_Given_bambu_studio_project_that_names_filaments_but_holds_no_colors_for_them__When_seen_from_top__Then_drawn_in_the_neutral_color(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_without_the_colors_of_its_filaments(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        drawn = pixels[np.any(pixels != pixels[-1, -1], axis=2)]
        assert len(drawn) > 0, "nothing in the picture"
        neutral_color = pv.Color(runpy.run_module(MODULE)["NEUTRAL_COLOR"]).int_rgb
        likeness_of_most_of_it = float(np.median(_likeness_to(neutral_color, drawn)))

        assert likeness_of_most_of_it > LIKENESS_THAT_TELLS_A_PALE_COLOR_FROM_WHITE

    def test_Given_bambu_studio_project_whose_filament_colors_say_they_are_wholly_see_through__When_seen_from_top__Then_box_drawn_solid_in_those_colors(
        self,
    ):
        color_of_the_box, color_painted, *_ = COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_painted_box_project_with_wholly_see_through_colors(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(color_painted, middle_of_the_top)
        assert _is_shade_of(color_of_the_box, pixels).mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN

    def test_Given_bambu_studio_project_that_keeps_its_painted_mesh_in_the_file_of_its_plate__When_seen_from_top__Then_top_drawn_in_the_painted_color_and_sides_in_the_boxes_own(
        self,
    ):
        color_of_the_box, color_painted, *_ = COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_painted_box_project_with_its_mesh_in_the_file_of_its_plate(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(color_painted, middle_of_the_top)
        assert _is_shade_of(color_of_the_box, pixels).mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
