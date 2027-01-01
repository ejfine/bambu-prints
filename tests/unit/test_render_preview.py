import json
import random
import re
import runpy
import subprocess
import sys
import uuid
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import pytest
import pyvista as pv
import trimesh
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
from tests.unit.project_fixtures import PLATE_OF_THE_TALL_BOX_ONCE_MOVED
from tests.unit.project_fixtures import PLATE_OF_THE_WIDE_BOXES
from tests.unit.project_fixtures import SETTINGS_FILE
from tests.unit.project_fixtures import TWO_BOXES_PROJECT
from tests.unit.project_fixtures import box_with_a_triangle_missing_from_its_skin
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import with_a_stray_triangle_floating_above_it
from tests.unit.project_fixtures import write_jointed_bar_project_with_other_meshes
from tests.unit.project_fixtures import write_painted_box_project_with_a_color_for_its_first_filament_only
from tests.unit.project_fixtures import write_project
from tests.unit.project_fixtures import write_two_boxes_project_with_its_tall_box_on_a_second_plate
from tests.unit.project_fixtures import write_two_boxes_project_with_its_tall_box_only_a_modifier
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
FILAMENTS_OF_JOINTED_BAR_PROJECT_ONCE_A_SECOND_IS_ADDED = 2
SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN = 0.01
LIKENESS_THAT_TELLS_A_PALE_COLOR_FROM_WHITE = 0.999
# the word manifold3d's bindings print when Python ends while something still holds one of their objects
COMPLAINT_ABOUT_OBJECTS_STILL_HELD = "leaked"
EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE = 2  # what Python's argument parser ends a run with when it refuses the arguments
# The first filament is what Bambu Studio prints with where nothing names one, so a test that has something fall back
# to another filament puts that one elsewhere. Which of the others it is makes no difference.
A_FILAMENT_OTHER_THAN_THE_FIRST = 2
SECOND_FILAMENT = 2  # filaments are counted from 1
LAST_FILAMENT_A_PAINT_CODE_OF_TWO_SIGNS_NAMES = 3 + 0xF  # one hexadecimal digit that counts on from the third, then "C"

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


def _stand_in_colors() -> list[Color]:
    return [pv.Color(color).int_rgb for color in runpy.run_module(MODULE)["STAND_IN_COLORS"]]


def _two_colors_no_fixture_uses() -> list[Color]:
    # Pure hues: no color of a fixture and no stand-in color is a shade of one of them, and none of them is a shade of
    # another. Which two are picked, and in which order, makes no difference.
    return random.sample([(255, 0, 255), (0, 255, 255), (255, 0, 0)], k=2)


def _as_colors_option(colors: list[Color]) -> str:
    return ",".join(f"#{red:02X}{green:02X}{blue:02X}" for red, green, blue in colors)


def _write_two_boxes_project_with_a_filament_named_by_the_part_of_its_tall_box(filament: int, *, path: Path) -> None:
    # the tall box is the last object in Bambu Studio's settings file, where a part can name a filament of its own
    files = files_of(TWO_BOXES_PROJECT)
    settings = xml(files[SETTINGS_FILE])
    [part_of_the_tall_box] = settings.findall("object")[-1].iterfind("part")
    _ = ET.SubElement(part_of_the_tall_box, "metadata", key="extruder", value=str(filament))
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)


def _write_two_boxes_project_with_another_filament_named_by_its_tall_box(filament: int, *, path: Path) -> None:
    # the tall box is the last object in Bambu Studio's settings file, which the kept project sets to the second filament
    files = files_of(TWO_BOXES_PROJECT)
    settings = xml(files[SETTINGS_FILE])
    [filament_of_the_tall_box] = settings.findall("object")[-1].iterfind("metadata[@key='extruder']")
    filament_of_the_tall_box.set("value", str(filament))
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


def _paint_code_from_the_third_filament_on(filament: int) -> str:
    # a hexadecimal digit that counts on from the third filament, then "C": "0C" is the third and "1C" the fourth
    return f"{filament - 3:X}C"


def _write_painted_box_project_without_the_colors_of_its_filaments(
    *, paint: str, filament_of_the_box: int, path: Path
) -> None:
    _write_painted_box_project(paint=paint, filament_of_the_box=filament_of_the_box, path=path)
    files = files_of(path)
    del files[FILAMENTS_FILE]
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


def _plate_and_inlay_with_their_tops_level() -> tuple[trimesh.Trimesh, trimesh.Trimesh]:
    # the inlay is sunk into the middle of the plate, which has no pocket for it, so the two overlap
    plate = trimesh.creation.box(extents=[PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS])
    inlay = trimesh.creation.box(extents=[PLATE_SIZE / 2, PLATE_SIZE / 2, PLATE_THICKNESS / 2])
    _ = inlay.apply_translation([0, 0, PLATE_THICKNESS / 4])
    return plate, inlay


def _write_project_of_two_normal_parts(
    *, first: trimesh.Trimesh, filament_of_first: int, second: trimesh.Trimesh, filament_of_second: int, path: Path
) -> None:
    # The jointed-bar project holds an object of two parts, the second of them negative and without a filament. It comes
    # with one filament, so a second is added to its colors.
    write_jointed_bar_project_with_other_meshes(bar=first, slab=second, path=path)
    files = files_of(path)
    filaments = json.loads(files[FILAMENTS_FILE])
    filaments[COLORS_IN_FILAMENTS_FILE] += [_as_colors_option([SECOND_FILAMENT_ADDED_TO_JOINTED_BAR_PROJECT])]
    files[FILAMENTS_FILE] = json.dumps(filaments).encode()
    settings = xml(files[SETTINGS_FILE])
    first_part, second_part = settings.iterfind("object/part")
    [filament_entry] = first_part.iterfind("metadata[@key='extruder']")
    filament_entry.set("value", str(filament_of_first))
    second_part.set("subtype", "normal_part")
    _ = ET.SubElement(second_part, "metadata", key="extruder", value=str(filament_of_second))
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)


def _have_the_object_of_a_project_of_two_normal_parts_name_a_filament(filament: int, *, path: Path) -> None:
    # the jointed-bar project's object names no filament of its own, so an entry for one is added to it
    files = files_of(path)
    settings = xml(files[SETTINGS_FILE])
    [described] = settings.iterfind("object")
    _ = ET.SubElement(described, "metadata", key="extruder", value=str(filament))
    files[SETTINGS_FILE] = ET.tostring(settings)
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


def _write_painted_box_project_with_an_unpainted_flap_on_each_painted_triangle(path: Path) -> None:
    # A flap is two more triangles on the three corners of a triangle of the skin, one facing each way. Here they come
    # after all the triangles of the skin in the project's file of meshes.
    files = files_of(PAINTED_BOX_PROJECT)
    meshes = xml(files[MESHES_FILE])
    [triangles] = meshes.iterfind(".//{*}triangles")
    for painted in [triangle for triangle in triangles if "paint_color" in triangle.attrib]:
        first, second, third = painted.attrib["v1"], painted.attrib["v2"], painted.attrib["v3"]
        _ = ET.SubElement(triangles, painted.tag, v1=first, v2=second, v3=third)
        _ = ET.SubElement(triangles, painted.tag, v1=third, v2=second, v3=first)
    files[MESHES_FILE] = ET.tostring(meshes)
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

    def test_Given_bambu_studio_project_whose_box_is_its_only_piece__When_run_as_a_command_of_its_own__Then_picture_written_and_nothing_reported_as_still_held_when_it_ends(
        self,
    ):
        # A model in one piece is drawn from that piece's own mesh, where several are first copied into one.
        picture_path = self.folder / "picture.png"

        finished = subprocess.run(  # noqa: S603 # the command is this project's own module, given its own fixture
            [sys.executable, "-m", MODULE, str(PAINTED_BOX_PROJECT), str(picture_path)],
            capture_output=True,
            text=True,
            check=True,
        )

        assert picture_path.exists()
        assert COMPLAINT_ABOUT_OBJECTS_STILL_HELD not in finished.stderr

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

    def test_Given_bambu_studio_project_whose_boxes_use_two_filaments__When_seen_from_top_with_a_color_given_for_each_filament__Then_each_box_drawn_in_the_color_given_for_its_filament(
        self,
    ):
        given_for_first_filament, given_for_second_filament = _two_colors_no_fixture_uses()
        colors_option = _as_colors_option([given_for_first_filament, given_for_second_filament])

        pixels = self._picture_of_model(TWO_BOXES_PROJECT, "--view", "top", "--colors", colors_option)

        in_first_given_color = _is_shade_of(given_for_first_filament, pixels)
        in_second_given_color = _is_shade_of(given_for_second_filament, pixels)
        assert in_first_given_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        assert in_second_given_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        middle_column_of_first_given_color = np.median(np.nonzero(in_first_given_color)[1])
        middle_column_of_second_given_color = np.median(np.nonzero(in_second_given_color)[1])

        assert middle_column_of_second_given_color < middle_column_of_first_given_color

    def test_Given_bambu_studio_project_whose_boxes_use_two_filaments__When_seen_from_top_with_a_color_given_for_the_first_filament_only__Then_box_on_the_second_filament_drawn_in_the_files_color_for_it(
        self,
    ):
        given_for_first_filament, _ = _two_colors_no_fixture_uses()
        colors_option = _as_colors_option([given_for_first_filament])

        pixels = self._picture_of_model(TWO_BOXES_PROJECT, "--view", "top", "--colors", colors_option)

        in_given_color = _is_shade_of(given_for_first_filament, pixels)
        in_files_second_color = _is_shade_of(SECOND_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)
        assert in_given_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        assert in_files_second_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        middle_column_of_given_color = np.median(np.nonzero(in_given_color)[1])
        middle_column_of_files_second_color = np.median(np.nonzero(in_files_second_color)[1])

        assert middle_column_of_files_second_color < middle_column_of_given_color

    def test_Given_bambu_studio_project_whose_tall_box_is_on_a_second_plate__When_seen_from_top_with_the_second_plate_chosen__Then_tall_box_drawn_and_no_wide_box(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_two_boxes_project_with_its_tall_box_on_a_second_plate(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top", "--plate", str(PLATE_OF_THE_TALL_BOX_ONCE_MOVED))

        in_color_of_the_tall_box = _is_shade_of(SECOND_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)
        assert in_color_of_the_tall_box.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        in_color_of_the_wide_boxes = _is_shade_of(FIRST_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)

        assert np.count_nonzero(in_color_of_the_wide_boxes) == 0

    def test_Given_bambu_studio_project_whose_tall_box_is_on_a_second_plate__When_a_plate_chosen_that_holds_nothing__Then_refused_naming_that_plate_and_the_plates_that_hold_parts(
        self, capsys: pytest.CaptureFixture[str]
    ):
        plate_that_holds_nothing = PLATE_OF_THE_TALL_BOX_ONCE_MOVED + random.randint(1, 100)
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_two_boxes_project_with_its_tall_box_on_a_second_plate(model_path)

        with pytest.raises(SystemExit, match=f"^{EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE}$"):
            _ = self._picture_of_model(model_path, "--plate", str(plate_that_holds_nothing))

        said_on_stderr = capsys.readouterr().err
        plate_asked_for_then_those_with_parts = re.search(
            rf"\b{plate_that_holds_nothing}\b\D+\b{PLATE_OF_THE_WIDE_BOXES}\b\D+\b{PLATE_OF_THE_TALL_BOX_ONCE_MOVED}\b",
            said_on_stderr,
        )

        assert plate_asked_for_then_those_with_parts is not None

    def test_Given_model_that_is_not_a_bambu_studio_project__When_a_plate_chosen__Then_refused_saying_that_the_file_has_no_plates(
        self, capsys: pytest.CaptureFixture[str]
    ):
        flat_box = Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS)

        with pytest.raises(SystemExit, match=f"^{EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE}$"):
            _ = self._picture_of(
                flat_box, "--plate", str(random.randint(1, 100)), file_type=random.choice([".3mf", ".stl"])
            )

        said_on_stderr = capsys.readouterr().err
        said_of_a_file_without_plates = runpy.run_module(MODULE)["SAID_OF_A_FILE_WITHOUT_PLATES"]

        assert said_of_a_file_without_plates in said_on_stderr

    def test_Given_bambu_studio_project_whose_tall_box_is_only_a_modifier__When_seen_from_top__Then_wide_boxes_drawn(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_two_boxes_project_with_its_tall_box_only_a_modifier(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        in_color_of_the_wide_boxes = _is_shade_of(FIRST_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)

        assert in_color_of_the_wide_boxes.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN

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

    def test_Given_bambu_studio_project_whose_tall_box_names_the_second_filament_and_has_a_part_that_names_filament_zero__When_seen_from_top__Then_tall_box_drawn_in_the_color_of_the_second(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_with_a_filament_named_by_the_part_of_its_tall_box(0, path=model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        in_second_color = _is_shade_of(SECOND_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)

        assert in_second_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN

    def test_Given_bambu_studio_project_whose_tall_box_names_filament_zero__When_seen_from_top__Then_every_box_drawn_in_the_color_of_the_first(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_with_another_filament_named_by_its_tall_box(0, path=model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        in_first_color = _is_shade_of(FIRST_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)
        assert in_first_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        in_second_color = _is_shade_of(SECOND_FILAMENT_IN_TWO_BOXES_PROJECT, pixels)

        assert np.count_nonzero(in_second_color) == 0

    def test_Given_model_whose_file_says_nothing_about_colors__When_seen_from_top__Then_its_top_drawn_in_the_neutral_color_and_nothing_said_on_stderr(
        self, capsys: pytest.CaptureFixture[str]
    ):
        flat_box = Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS)

        pixels = self._picture_of(flat_box, "--view", "top", file_type=random.choice([".3mf", ".stl"]))

        said_on_stderr = capsys.readouterr().err
        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]
        neutral_color = pv.Color(runpy.run_module(MODULE)["NEUTRAL_COLOR"]).int_rgb

        assert float(_likeness_to(neutral_color, middle_of_the_top)) > LIKENESS_THAT_TELLS_A_PALE_COLOR_FROM_WHITE
        assert said_on_stderr == ""

    def test_Given_model_whose_file_says_nothing_about_colors__When_seen_from_top_with_two_colors_given__Then_its_top_drawn_in_the_first_given_color(
        self,
    ):
        first_given_color, second_given_color = _two_colors_no_fixture_uses()
        colors_option = _as_colors_option([first_given_color, second_given_color])
        flat_box = Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS)

        pixels = self._picture_of(
            flat_box, "--view", "top", "--colors", colors_option, file_type=random.choice([".3mf", ".stl"])
        )

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(first_given_color, middle_of_the_top)

    @pytest.mark.parametrize(
        "badly_written",
        [
            pytest.param("#FF6A1", id="a-digit-short"),
            pytest.param("magenta", id="a-name-as-long-as-a-well-written-color"),
            pytest.param("#FF6A1G", id="a-sign-that-is-no-hexadecimal-digit"),
            pytest.param("#FF6A1380", id="two-digits-more-as-for-how-see-through-it-is"),
        ],
    )
    def test_Given_any_model__When_its_colors_given_with_one_that_is_not_a_number_sign_and_six_hexadecimal_digits__Then_refused_saying_the_form_a_color_is_written_in(
        self, badly_written: str, capsys: pytest.CaptureFixture[str]
    ):
        flat_box = Box(PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS)

        with pytest.raises(SystemExit, match=f"^{EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE}$"):
            _ = self._picture_of(flat_box, "--colors", badly_written, file_type=random.choice([".3mf", ".stl"]))

        said_on_stderr = capsys.readouterr().err
        form_of_a_color = runpy.run_module(MODULE)["FORM_OF_A_COLOR"]

        assert form_of_a_color in said_on_stderr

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

    def test_Given_bambu_studio_project_whose_box_has_its_top_painted_for_a_filament_beyond_the_projects_filaments__When_seen_from_top__Then_top_drawn_in_the_color_of_the_boxes_own_filament(
        self,
    ):
        filaments_of_the_project = len(COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT)
        filament_beyond_them = random.randint(
            filaments_of_the_project + 1, LAST_FILAMENT_A_PAINT_CODE_OF_TWO_SIGNS_NAMES
        )
        color_of_the_box = COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT[A_FILAMENT_OTHER_THAN_THE_FIRST - 1]
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_painted_box_project(
            paint=_paint_code_from_the_third_filament_on(filament_beyond_them),
            filament_of_the_box=A_FILAMENT_OTHER_THAN_THE_FIRST,
            path=model_path,
        )

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(color_of_the_box, middle_of_the_top)

    def test_Given_bambu_studio_project_whose_box_names_a_filament_beyond_the_projects_filaments__When_seen_from_top_with_a_color_given_for_the_first_filament__Then_sides_of_the_box_drawn_in_the_given_color(
        self,
    ):
        # a color is given because the file's own first color is too like a stand-in color to tell the two apart
        given_for_first_filament, _ = _two_colors_no_fixture_uses()
        filaments_of_the_project = len(COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT)
        filament_beyond_them = filaments_of_the_project + random.randint(1, 100)
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_painted_box_project(
            paint=PAINT_IN_PAINTED_BOX_PROJECT, filament_of_the_box=filament_beyond_them, path=model_path
        )

        pixels = self._picture_of_model(
            model_path, "--view", "top", "--colors", _as_colors_option([given_for_first_filament])
        )

        in_given_color = _is_shade_of(given_for_first_filament, pixels)

        assert in_given_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN

    def test_Given_bambu_studio_project_whose_object_names_another_filament_than_the_first_and_whose_plate_is_one_of_two_parts_and_names_one_beyond_the_projects_filaments__When_seen_from_top_with_a_color_given_for_the_first_filament__Then_plate_drawn_in_the_given_color(
        self,
    ):
        # a color is given for the first filament so that no stand-in color can be taken for it
        given_for_first_filament, _ = _two_colors_no_fixture_uses()
        filament_beyond_the_projects = FILAMENTS_OF_JOINTED_BAR_PROJECT_ONCE_A_SECOND_IS_ADDED + random.randint(1, 100)
        plate, inlay = _plate_and_inlay_with_their_tops_level()
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_project_of_two_normal_parts(
            first=plate,
            filament_of_first=filament_beyond_the_projects,
            second=inlay,
            filament_of_second=A_FILAMENT_OTHER_THAN_THE_FIRST,
            path=model_path,
        )
        _have_the_object_of_a_project_of_two_normal_parts_name_a_filament(
            A_FILAMENT_OTHER_THAN_THE_FIRST, path=model_path
        )

        pixels = self._picture_of_model(
            model_path, "--view", "top", "--colors", _as_colors_option([given_for_first_filament])
        )

        in_given_color = _is_shade_of(given_for_first_filament, pixels)

        assert in_given_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN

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

    def test_Given_bambu_studio_project_whose_plate_has_a_later_part_on_a_second_filament_sunk_into_it_with_their_tops_level__When_seen_from_top__Then_middle_of_the_top_drawn_in_the_second_color_and_the_rest_in_the_plates_own(
        self,
    ):
        plate, inlay = _plate_and_inlay_with_their_tops_level()
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_project_of_two_normal_parts(
            first=plate, filament_of_first=1, second=inlay, filament_of_second=2, path=model_path
        )

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]
        in_own_color = _is_shade_of(ONLY_FILAMENT_IN_JOINTED_BAR_PROJECT, pixels)

        assert _pixel_is_shade_of(SECOND_FILAMENT_ADDED_TO_JOINTED_BAR_PROJECT, middle_of_the_top)
        assert in_own_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN

    def test_Given_bambu_studio_project_whose_plate_has_sunk_into_it_with_their_tops_level_a_later_part_on_a_second_filament_that_carries_a_stray_triangle__When_seen_from_top__Then_middle_of_the_top_drawn_in_the_second_color(
        self,
    ):
        plate, inlay = _plate_and_inlay_with_their_tops_level()
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_project_of_two_normal_parts(
            first=plate,
            filament_of_first=1,
            second=with_a_stray_triangle_floating_above_it(inlay),
            filament_of_second=2,
            path=model_path,
        )

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(SECOND_FILAMENT_ADDED_TO_JOINTED_BAR_PROJECT, middle_of_the_top)

    def test_Given_bambu_studio_project_whose_part_on_the_first_filament_has_a_triangle_missing_from_its_skin_with_a_later_part_on_a_second_filament_beside_it__When_seen_from_top__Then_each_drawn_in_the_color_of_its_filament(
        self,
    ):
        sizes = [PLATE_SIZE, PLATE_SIZE, PLATE_THICKNESS]
        beside_it = trimesh.creation.box(extents=sizes)
        _ = beside_it.apply_translation([2 * PLATE_SIZE, 0, 0])  # further along x, which is to the right from the top
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_project_of_two_normal_parts(
            first=box_with_a_triangle_missing_from_its_skin(sizes),
            filament_of_first=1,
            second=beside_it,
            filament_of_second=2,
            path=model_path,
        )

        pixels = self._picture_of_model(model_path, "--view", "top")

        in_first_color = _is_shade_of(ONLY_FILAMENT_IN_JOINTED_BAR_PROJECT, pixels)
        in_second_color = _is_shade_of(SECOND_FILAMENT_ADDED_TO_JOINTED_BAR_PROJECT, pixels)
        assert in_first_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        assert in_second_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        middle_column_of_first_color = np.median(np.nonzero(in_first_color)[1])
        middle_column_of_second_color = np.median(np.nonzero(in_second_color)[1])

        assert middle_column_of_first_color < middle_column_of_second_color

    def test_Given_bambu_studio_project_whose_plate_comes_after_the_part_on_a_second_filament_sunk_into_it__When_seen_from_top__Then_plate_drawn_and_nothing_in_the_second_color(
        self,
    ):
        plate, inlay = _plate_and_inlay_with_their_tops_level()
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_project_of_two_normal_parts(
            first=inlay, filament_of_first=2, second=plate, filament_of_second=1, path=model_path
        )

        pixels = self._picture_of_model(model_path, "--view", "top")

        in_color_of_the_plate = _is_shade_of(ONLY_FILAMENT_IN_JOINTED_BAR_PROJECT, pixels)
        assert in_color_of_the_plate.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        in_second_color = _is_shade_of(SECOND_FILAMENT_ADDED_TO_JOINTED_BAR_PROJECT, pixels)

        assert np.count_nonzero(in_second_color) == 0

    def test_Given_bambu_studio_project_that_names_filaments_but_holds_no_colors_for_them__When_seen_from_top__Then_each_box_drawn_in_the_stand_in_color_of_its_filament_with_one_line_said_on_stderr(
        self, capsys: pytest.CaptureFixture[str]
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_without_the_colors_of_its_filaments(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        lines_on_stderr = capsys.readouterr().err.splitlines()
        stand_in_for_first_filament, stand_in_for_second_filament, *_ = _stand_in_colors()
        in_first_stand_in = _is_shade_of(stand_in_for_first_filament, pixels)
        in_second_stand_in = _is_shade_of(stand_in_for_second_filament, pixels)
        assert in_first_stand_in.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        assert in_second_stand_in.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        middle_column_of_first_stand_in = np.median(np.nonzero(in_first_stand_in)[1])
        middle_column_of_second_stand_in = np.median(np.nonzero(in_second_stand_in)[1])

        assert middle_column_of_second_stand_in < middle_column_of_first_stand_in
        assert len(lines_on_stderr) == 1

    def test_Given_bambu_studio_project_that_names_filaments_but_holds_no_colors_for_them__When_seen_from_top_with_a_color_given_for_each_filament__Then_boxes_drawn_in_the_given_colors_and_nothing_said_on_stderr(
        self, capsys: pytest.CaptureFixture[str]
    ):
        given_for_first_filament, given_for_second_filament = _two_colors_no_fixture_uses()
        colors_option = _as_colors_option([given_for_first_filament, given_for_second_filament])
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_without_the_colors_of_its_filaments(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top", "--colors", colors_option)

        said_on_stderr = capsys.readouterr().err
        in_first_given_color = _is_shade_of(given_for_first_filament, pixels)
        in_second_given_color = _is_shade_of(given_for_second_filament, pixels)

        assert in_first_given_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        assert in_second_given_color.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        assert said_on_stderr == ""

    def test_Given_bambu_studio_project_that_names_filaments_but_holds_no_colors_for_them__When_seen_from_top_with_a_color_given_for_the_first_filament_only__Then_box_on_the_second_filament_drawn_in_the_second_stand_in_color_and_one_line_on_stderr_names_that_filament_alone(
        self, capsys: pytest.CaptureFixture[str]
    ):
        given_for_first_filament, _ = _two_colors_no_fixture_uses()
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_without_the_colors_of_its_filaments(model_path)

        pixels = self._picture_of_model(
            model_path, "--view", "top", "--colors", _as_colors_option([given_for_first_filament])
        )

        lines_on_stderr = capsys.readouterr().err.splitlines()
        assert len(lines_on_stderr) == 1
        filaments_named = [int(number) for number in re.findall(r"\d+", lines_on_stderr[0])]
        _, stand_in_for_second_filament, *_ = _stand_in_colors()
        in_second_stand_in = _is_shade_of(stand_in_for_second_filament, pixels)

        assert in_second_stand_in.mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        assert filaments_named == [SECOND_FILAMENT]

    def test_Given_bambu_studio_project_without_colors_whose_box_has_its_top_painted_for_the_filament_after_the_last_stand_in_color__When_seen_from_top__Then_top_drawn_in_the_first_stand_in_color(
        self,
    ):
        stand_ins = _stand_in_colors()
        filament_after_the_last_stand_in = len(stand_ins) + 1
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        # the box itself is on the second filament, so that only its paint can bring the first stand-in color to its top
        _write_painted_box_project_without_the_colors_of_its_filaments(
            paint=_paint_code_from_the_third_filament_on(filament_after_the_last_stand_in),
            filament_of_the_box=2,
            path=model_path,
        )

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(stand_ins[0], middle_of_the_top)

    def test_Given_bambu_studio_project_whose_box_is_painted_on_top_for_a_filament_it_has_no_color_for__When_seen_from_top__Then_top_drawn_in_that_filaments_stand_in_color_and_sides_in_the_files_with_one_line_said_on_stderr(
        self, capsys: pytest.CaptureFixture[str]
    ):
        color_of_the_first_filament, _ = _two_colors_no_fixture_uses()
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_painted_box_project_with_a_color_for_its_first_filament_only(
            _as_colors_option([color_of_the_first_filament]), path=model_path
        )

        pixels = self._picture_of_model(model_path, "--view", "top")

        lines_on_stderr = capsys.readouterr().err.splitlines()
        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]
        _, stand_in_for_second_filament, *_ = _stand_in_colors()

        assert _pixel_is_shade_of(stand_in_for_second_filament, middle_of_the_top)
        assert (
            _is_shade_of(color_of_the_first_filament, pixels).mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        )
        assert len(lines_on_stderr) == 1

    def test_Given_bambu_studio_project_whose_box_is_painted_on_top_for_a_filament_it_has_no_color_for__When_seen_from_top_with_a_color_given_for_that_filament__Then_top_drawn_in_the_given_color_and_nothing_said_on_stderr(
        self, capsys: pytest.CaptureFixture[str]
    ):
        color_of_the_first_filament, given_for_second_filament = _two_colors_no_fixture_uses()
        colors_option = _as_colors_option([color_of_the_first_filament, given_for_second_filament])
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_painted_box_project_with_a_color_for_its_first_filament_only(
            _as_colors_option([color_of_the_first_filament]), path=model_path
        )

        pixels = self._picture_of_model(model_path, "--view", "top", "--colors", colors_option)

        said_on_stderr = capsys.readouterr().err
        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(given_for_second_filament, middle_of_the_top)
        assert said_on_stderr == ""

    def test_Given_bambu_studio_project_whose_box_is_on_a_filament_with_its_color_left_blank__When_seen_from_top__Then_sides_of_the_box_drawn_in_that_filaments_stand_in_color(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_painted_box_project_with_a_color_for_its_first_filament_only("", path=model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        stand_in_for_first_filament, *_ = _stand_in_colors()

        assert (
            _is_shade_of(stand_in_for_first_filament, pixels).mean() > SMALLEST_SHARE_OF_A_PICTURE_THAT_COUNTS_AS_DRAWN
        )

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

    def test_Given_bambu_studio_project_whose_painted_top_has_unpainted_flaps_lying_on_it__When_seen_from_top__Then_top_drawn_in_the_painted_color(
        self,
    ):
        _, color_painted, *_ = COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_painted_box_project_with_an_unpainted_flap_on_each_painted_triangle(model_path)

        pixels = self._picture_of_model(model_path, "--view", "top")

        height, width, _ = pixels.shape
        middle_of_the_top = pixels[height // 2, width // 2]

        assert _pixel_is_shade_of(color_painted, middle_of_the_top)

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
