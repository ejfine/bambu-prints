import copy
import json
import math
import random
import runpy
import sys
import uuid
from pathlib import Path
from typing import Literal
from typing import TypedDict
from xml.etree import ElementTree as ET

import pytest
import trimesh
from build123d import Box
from build123d import Mesher
from build123d import Part
from build123d import Pos
from build123d import Shape
from pytest_mock import MockerFixture

from tests.unit.project_fixtures import JOINTED_BAR_PROJECT
from tests.unit.project_fixtures import MESHES_FILE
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

MODULE = "bambu_prints.check_model"
TENTH = 0.1  # of a millimeter, the smallest step in the sizes the script prints
UNDER_HALF_A_TENTH = 0.04
OVER_HALF_A_TENTH = 0.06
MILLIMETERS_PER_INCH = 25.4
LONGEST_SIDE = 99  # of the boxes built here, in millimeters; any length would do
GAP_TOO_SMALL_TO_SEE_IN_A_PICTURE = 0.2  # millimeters, the height of one print layer
SCRAP_SIDE = 0.05  # millimeters, the size of the scraps that a real downloaded toy carried in its mesh
BEND_OF_A_REAL_SCRAP = 0.0001  # millimeters out of flat, which makes such a scrap enclose 4e-8 cubic millimeters
BUILD_VOLUME = 256  # millimeters along each axis; written out because it is the P2S's, which this project designs for


class Size(TypedDict):
    x: float
    y: float
    z: float


# What the script prints about one part, as these tests read it back. Nothing can prove to the type checker that JSON
# text has a shape, so it is stated once, where the text is parsed. That is safe here because a test that reads a field
# the script did not print fails.
class PartChecked(TypedDict):
    name: str
    plate: int | None
    size_mm: Size | None
    size_inches: Size | None
    closed_solid: bool | None
    pieces: int
    fragments: int
    negative_parts: int
    smallest_gap_mm: float | None
    pieces_off_the_bottom: int | None
    fits_printer: bool | None


# What the two project fixtures hold, as far as these tests go; project_fixtures says how the projects were made.
SIZES_BY_NAME_IN_TWO_BOXES_PROJECT: dict[str, Size] = {
    "wide_box.stl_1": {"x": 40, "y": 30, "z": 10},
    "wide_box.stl_2": {"x": 40, "y": 30, "z": 10},
    "tall_box.stl": {"x": 15, "y": 15, "z": 40},
}
NAME_IN_JOINTED_BAR_PROJECT = "assemble_1"
BAR_IN_JOINTED_BAR_PROJECT: Size = {"x": 60, "y": 10, "z": 6}
BAR_AND_SLAB_IN_JOINTED_BAR_PROJECT: Size = {"x": 60, "y": 14, "z": 10}
HALVES_OF_THE_BAR_ONCE_CUT = 2
SLAB_THICKNESS_IN_JOINTED_BAR_PROJECT = 0.4
QUARTER_OF_THE_BAR = 15  # millimeters along it, which is as far from its middle as from its end
PLACES_OF_THE_SLAB_ONCE_PLACED_AGAIN = 2
# A placement the way 3MF writes one: three rows that turn, then the move. The first is the project's own; the second
# keeps its move and turns the object a quarter about z, which lays the bar along y.
PLACEMENT_IN_JOINTED_BAR_PROJECT = "1 0 0 0 1 0 0 0 1 127.99999 128 0"
PLACEMENT_TURNED_A_QUARTER_ABOUT_Z = "0 1 0 -1 0 0 0 0 1 127.99999 128 0"
BAR_TURNED_A_QUARTER_ABOUT_Z: Size = {"x": 10, "y": 60, "z": 6}


def _write_jointed_bar_project_with_its_slab_as(kind: str, *, path: Path) -> None:
    # only Bambu Studio's settings file says what kind each part is, so changing the word there changes the kind
    files = files_of(JOINTED_BAR_PROJECT)
    files[SETTINGS_FILE] = files[SETTINGS_FILE].replace(b'subtype="negative_part"', f'subtype="{kind}"'.encode())
    write_project(files, path=path)


def _write_jointed_bar_project_with_its_slab_placed_again(
    *, further_along_the_bar: float, path: Path, placement_on_the_plate: str = PLACEMENT_IN_JOINTED_BAR_PROJECT
) -> None:
    # A project names a mesh once for every place it is used, both among its object's components and among the parts
    # in Bambu Studio's settings file, so the last entry of each list, which is the slab's, is repeated here.
    files = files_of(JOINTED_BAR_PROJECT)
    plate = xml(files[PLATE_FILE])
    [item] = plate.iterfind("{*}build/{*}item")
    item.set("transform", placement_on_the_plate)
    [components] = plate.iterfind("{*}resources/{*}object/{*}components")
    slab_again = copy.deepcopy(components[-1])
    slab_again.set("transform", f"1 0 0 0 1 0 0 0 1 {further_along_the_bar} 0 0")
    components.append(slab_again)
    files[PLATE_FILE] = ET.tostring(plate)
    settings = xml(files[SETTINGS_FILE])
    [described] = settings.iterfind("object")
    described.append(copy.deepcopy(described.findall("part")[-1]))
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)


def _write_two_boxes_project_without_the_plates_in_its_settings(path: Path) -> None:
    # a project written by something other than Bambu Studio can leave the list of plates out of its settings file
    files = files_of(TWO_BOXES_PROJECT)
    settings = xml(files[SETTINGS_FILE])
    [only_plate] = settings.iterfind("plate")
    settings.remove(only_plate)
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)


def _write_two_boxes_project_with_its_tall_box_on_no_plate(path: Path) -> None:
    # the tall box is the last object that the two-boxes project's only plate lists, and here the plate lists it no more
    files = files_of(TWO_BOXES_PROJECT)
    settings = xml(files[SETTINGS_FILE])
    [only_plate] = settings.iterfind("plate")
    *_, tall_box = only_plate.findall("model_instance")
    only_plate.remove(tall_box)
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)


def _write_jointed_bar_project_with_a_stray_triangle_in_its_bar(path: Path) -> None:
    # The bar is the first mesh in the project's file of meshes. The triangle is flat, so it encloses nothing, and it
    # floats further along x than any part of the bar is long, so it would show in the bar's size.
    files = files_of(JOINTED_BAR_PROJECT)
    meshes = xml(files[MESHES_FILE])
    vertices, triangles = next(meshes.iterfind(".//{*}vertices")), next(meshes.iterfind(".//{*}triangles"))
    first_corner = len(vertices)
    for y, z in [("0", "0"), ("1", "0"), ("0", "1")]:
        _ = ET.SubElement(vertices, vertices[0].tag, x=str(BAR_IN_JOINTED_BAR_PROJECT["x"]), y=y, z=z)
    corners = {f"v{number + 1}": str(first_corner + number) for number in range(3)}
    _ = ET.SubElement(triangles, triangles[0].tag, corners)
    files[MESHES_FILE] = ET.tostring(meshes)
    write_project(files, path=path)


def _whole_sizes_that_all_differ() -> list[int]:
    # whole because both file types store whole millimeters exactly, and all different so that swapped axes show
    return random.sample(range(1, LONGEST_SIDE + 1), k=3)


def _as_size(sizes: list[int]) -> Size:
    x, y, z = sizes
    return {"x": x, "y": y, "z": z}


def _named_box(sizes: list[int], *, name: str, center_x: float = 0) -> Part:
    length, width, height = sizes
    box = Pos(center_x, 0, 0) * Box(length, width, height)
    box.label = name
    return box


def _write_3mf_that_places_a_box_on_its_side(sizes: list[int], *, path: Path) -> None:
    # Written with trimesh because build123d moves a part's shape to where it is placed before writing it, and a file
    # from a slicer stores the shape and its placement separately.
    quarter_turn_about_x = trimesh.transformations.rotation_matrix(math.pi / 2, (1, 0, 0))
    scene = trimesh.Scene()
    _ = scene.add_geometry(trimesh.creation.box(extents=sizes), transform=quarter_turn_about_x)
    _ = scene.export(path)


def _write_box_with_a_triangle_missing_from_its_skin(path: Path) -> None:
    # written with trimesh because build123d refuses to write a shape that is not closed
    _ = box_with_a_triangle_missing_from_its_skin(_whole_sizes_that_all_differ()).export(path)


def _write_box_with_stray_scraps(sizes: list[int], *, scraps: int, bend: float, path: Path) -> None:
    # Written with trimesh because build123d writes only solids. Each scrap is two triangles that share an edge and
    # nothing else, floating beyond the box, further along x than the longest box reaches. The bend lifts the scrap's
    # last corner out of the plane of the other three.
    box = trimesh.creation.box(extents=sizes)
    vertices = box.vertices.tolist()
    triangles = box.faces.tolist()
    for number in range(scraps):
        x = LONGEST_SIDE + number
        first = len(vertices)
        vertices += [[x, 0, 0], [x, SCRAP_SIDE, 0], [x, 0, SCRAP_SIDE], [x + bend, SCRAP_SIDE, SCRAP_SIDE]]
        triangles += [[first, first + 1, first + 2], [first + 1, first + 3, first + 2]]
    _ = trimesh.Trimesh(vertices=vertices, faces=triangles, process=False).export(path)


def _write_box_with_a_flap_lying_on_one_triangle_of_its_skin(sizes: list[int], *, path: Path) -> None:
    # Written with trimesh because build123d writes only solids. The flap is two more triangles on the three corners of
    # one triangle of the box's skin, one facing each way. Between them they enclose nothing, and each of the three
    # edges is now shared by four triangles. Which triangle of the skin the flap lies on makes no difference.
    box = trimesh.creation.box(extents=sizes)
    under_the_flap = random.choice(box.faces.tolist())
    flap = [under_the_flap, under_the_flap[::-1]]
    _ = trimesh.Trimesh(vertices=box.vertices, faces=[*box.faces.tolist(), *flap], process=False).export(path)


EDGES_OF_A_TRIANGLE = 3


def _write_box_with_a_line_along_each_edge_of_one_triangle_of_its_skin(sizes: list[int], *, path: Path) -> None:
    # Written with trimesh because build123d writes only solids. A line is a triangle that names one of its corners
    # twice: it has no area, and it names the edge between its two corners twice over, so that four triangles then
    # share that edge. Which triangle of the skin gets the lines makes no difference.
    box = trimesh.creation.box(extents=sizes)
    first, second, third = random.choice(box.faces.tolist())
    lines = [[first, first, second], [second, second, third], [third, third, first]]
    _ = trimesh.Trimesh(vertices=box.vertices, faces=[*box.faces.tolist(), *lines], process=False).export(path)


def _write_flat_triangle(path: Path) -> None:
    # written with trimesh because build123d writes only solids
    length, width, _ = _whole_sizes_that_all_differ()
    triangle = trimesh.Trimesh(vertices=[[0, 0, 0], [length, 0, 0], [0, width, 0]], faces=[[0, 1, 2]])
    _ = triangle.export(path)


CLOSED_BOX_AND_BOX_WITH_A_TRIANGLE_MISSING = 2


def _write_closed_box_beside_a_box_with_a_triangle_missing(path: Path) -> None:
    # written with trimesh because build123d refuses to write a shape that is not closed
    closed = trimesh.creation.box(extents=_whole_sizes_that_all_differ())
    whole = trimesh.creation.box(extents=_whole_sizes_that_all_differ())
    all_but_one_triangle = random.sample(whole.faces.tolist(), k=len(whole.faces) - 1)
    opened = trimesh.Trimesh(vertices=whole.vertices, faces=all_but_one_triangle)
    _ = opened.apply_translation([LONGEST_SIDE + 1, 0, 0])  # too far along x to touch
    _ = (closed + opened).export(path)


BOX_AND_BOX_WITH_A_TRIANGLE_FACING_THE_WRONG_WAY = 2


def _write_box_beside_a_box_with_a_triangle_facing_the_wrong_way(path: Path) -> None:
    # Written with trimesh because build123d writes only sound solids. A triangle faces the side from which its corners
    # run counterclockwise, so naming them the other way around turns it. Which triangle is turned makes no difference.
    sound = trimesh.creation.box(extents=_whole_sizes_that_all_differ())
    box = trimesh.creation.box(extents=_whole_sizes_that_all_differ())
    turned, *others = random.sample(box.faces.tolist(), k=len(box.faces))
    with_one_turned = trimesh.Trimesh(vertices=box.vertices, faces=[turned[::-1], *others], process=False)
    _ = with_one_turned.apply_translation([LONGEST_SIDE + 1, 0, 0])  # too far along x to touch
    _ = (sound + with_one_turned).export(path)


def _write_block_with_a_smaller_block_sitting_on_its_top(path: Path) -> None:
    # Written with trimesh because build123d fuses solids that touch into one body before it writes them, and what is
    # wanted is what a downloaded model can hold: one mesh in which two closed bodies meet face to face. The upper
    # block is smaller so that the two share no corner and no edge.
    side = random.randint(2, LONGEST_SIDE)
    smaller_side = random.randint(1, side - 1)
    block = trimesh.creation.box(extents=[side, side, side])
    smaller_block = trimesh.creation.box(extents=[smaller_side, smaller_side, smaller_side])
    _ = smaller_block.apply_translation([0, 0, side / 2 + smaller_side / 2])
    _ = (block + smaller_block).export(path)


def _write_block_with_two_smaller_blocks_on_its_top_that_meet_along_one_edge(path: Path) -> None:
    # Written with trimesh for the same reason as the block with one smaller block on its top. The two smaller blocks
    # stand corner to corner well inside the top of the block under them: they share one upright edge and nothing else.
    smaller_side = random.randint(1, LONGEST_SIDE // 4)
    side = 4 * smaller_side
    height_of_the_smaller_blocks = side / 2 + smaller_side / 2
    block = trimesh.creation.box(extents=[side, side, side])
    toward_one_corner = trimesh.creation.box(extents=[smaller_side, smaller_side, smaller_side])
    _ = toward_one_corner.apply_translation([-smaller_side / 2, -smaller_side / 2, height_of_the_smaller_blocks])
    toward_the_opposite_corner = trimesh.creation.box(extents=[smaller_side, smaller_side, smaller_side])
    _ = toward_the_opposite_corner.apply_translation([smaller_side / 2, smaller_side / 2, height_of_the_smaller_blocks])
    _ = (block + toward_one_corner + toward_the_opposite_corner).export(path)


HOLLOW_BALL_AND_THE_LOOSE_BALL_INSIDE_IT = 2


def _write_hollow_ball_with_a_loose_ball_inside(path: Path) -> None:
    # Written with trimesh because a mesh says that a body is hollow with a second skin that faces inward, and
    # build123d writes whole solids. The hollow is well inside the ball and the loose ball well inside the hollow, so
    # that no two of the three skins touch, however coarsely the balls are made up of triangles.
    radius = random.randint(10, LONGEST_SIDE // 2)
    ball = trimesh.creation.icosphere(radius=radius)
    hollow = trimesh.creation.icosphere(radius=radius * 0.8)
    _ = hollow.invert()
    loose_ball = trimesh.creation.icosphere(radius=radius * 0.5)
    _ = (ball + hollow + loose_ball).export(path)


def _hollow_cube(*, side: int, side_of_the_hollow: int) -> trimesh.Trimesh:
    # a mesh says that a body is hollow with a second skin that faces inward
    hollow = trimesh.creation.box(extents=[side_of_the_hollow] * 3)
    _ = hollow.invert()
    return trimesh.creation.box(extents=[side] * 3) + hollow


def _any_box() -> Part:
    length, width, height = _whole_sizes_that_all_differ()
    return Box(length, width, height)


def _any_file_type() -> str:
    return random.choice([".stl", ".3mf"])


class TestWhenModelChecked:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]):
        self.mocker = mocker
        self.capsys = capsys
        self.folder = tmp_path

    def _model_of(self, *parts: Shape, file_type: str) -> Path:
        model_path = self.folder / f"{uuid.uuid4()}{file_type}"
        mesher = Mesher()
        mesher.add_shape(parts)
        mesher.write(model_path)
        return model_path

    def _check(self, model_path: Path) -> list[PartChecked]:
        _ = self.mocker.patch.object(sys, "argv", [MODULE, str(model_path)])
        _ = runpy.run_module(MODULE, run_name="__main__")
        parts: list[PartChecked] = json.loads(self.capsys.readouterr().out)
        return parts

    @pytest.mark.parametrize(
        "file_type",
        [
            pytest.param(".stl", id="stl-read-as-a-single-mesh"),
            pytest.param(".3mf", id="3mf-read-as-a-list-of-objects"),
        ],
    )
    def test_Given_box__Then_one_part_listed_at_its_size_in_millimeters_along_each_axis_as_a_single_closed_piece(
        self, file_type: str
    ):
        length, width, height = _whole_sizes_that_all_differ()
        model_path = self._model_of(Box(length, width, height), file_type=file_type)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["size_mm"] == {"x": length, "y": width, "z": height}
        assert parts[0]["closed_solid"] is True
        assert parts[0]["pieces"] == 1

    def test_Given_box_with_sizes_between_tenths_of_a_millimeter__Then_sizes_listed_to_the_nearest_tenth(self):
        whole = random.randint(1, LONGEST_SIDE)
        box = Box(whole + UNDER_HALF_A_TENTH, whole + OVER_HALF_A_TENTH, whole)
        model_path = self._model_of(box, file_type=_any_file_type())

        parts = self._check(model_path)

        assert parts[0]["size_mm"] == {"x": whole, "y": whole + TENTH, "z": whole}

    def test_Given_box_with_sizes_between_hundredths_of_an_inch__Then_sizes_in_inches_listed_to_the_nearest_hundredth(
        self,
    ):
        # in inches these are 0.3937, which rounds down, 3.937, which rounds up, and exactly 1
        box = Box(10, 100, MILLIMETERS_PER_INCH)
        model_path = self._model_of(box, file_type=_any_file_type())

        parts = self._check(model_path)

        assert parts[0]["size_inches"] == {"x": 0.39, "y": 3.94, "z": 1}

    def test_Given_stl_which_holds_no_names__Then_its_part_named_after_the_file(self):
        model_path = self._model_of(_any_box(), file_type=".stl")

        parts = self._check(model_path)

        assert parts[0]["name"] == model_path.name

    def test_Given_model_that_is_not_a_bambu_studio_project__Then_its_part_listed_as_on_no_plate(self):
        model_path = self._model_of(_any_box(), file_type=_any_file_type())

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["plate"] is None

    def test_Given_3mf_holding_two_named_parts_apart_from_each_other__Then_each_listed_under_its_name_with_its_own_size(
        self,
    ):
        first_name, second_name = str(uuid.uuid4()), str(uuid.uuid4())
        first_sizes, second_sizes = _whole_sizes_that_all_differ(), _whole_sizes_that_all_differ()
        first = _named_box(first_sizes, name=first_name)
        second = _named_box(second_sizes, name=second_name, center_x=LONGEST_SIDE + 1)  # too far along x to touch
        model_path = self._model_of(first, second, file_type=".3mf")

        parts = self._check(model_path)

        sizes_by_name = {part["name"]: part["size_mm"] for part in parts}

        assert sizes_by_name == {first_name: _as_size(first_sizes), second_name: _as_size(second_sizes)}

    def test_Given_3mf_that_stores_its_part_upright_and_places_it_on_its_side__Then_size_listed_as_placed(self):
        length, width, height = _whole_sizes_that_all_differ()
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_3mf_that_places_a_box_on_its_side([length, width, height], path=model_path)

        parts = self._check(model_path)

        assert parts[0]["size_mm"] == {"x": length, "y": height, "z": width}

    def test_Given_box_with_a_triangle_missing_from_its_skin__Then_listed_as_one_piece_that_is_not_a_closed_solid(self):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_box_with_a_triangle_missing_from_its_skin(model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is False

    def test_Given_named_part_with_a_detail_floating_a_print_layer_above_the_inside_of_its_top__Then_one_part_listed_as_two_pieces_with_one_off_the_bottom(
        self,
    ):
        block_side = random.randint(2, LONGEST_SIDE)
        detail_side = random.randint(1, block_side - 1)  # smaller, so no corner of the detail is nearest to the block
        height_of_detail_center = block_side / 2 + GAP_TOO_SMALL_TO_SEE_IN_A_PICTURE + detail_side / 2
        block = Box(block_side, block_side, block_side)
        detail = Pos(0, 0, height_of_detail_center) * Box(detail_side, detail_side, detail_side)
        solids_that_do_not_touch = [block, detail]
        part = block + detail
        part.label = str(uuid.uuid4())  # build123d writes solids that do not touch as one part only when it is named
        model_path = self._model_of(part, file_type=_any_file_type())

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == len(solids_that_do_not_touch)
        assert parts[0]["pieces_off_the_bottom"] == 1

    def test_Given_named_part_of_two_blocks_apart_with_one_starting_under_half_a_tenth_of_a_millimeter_higher__Then_two_pieces_listed_and_none_off_the_bottom(
        self,
    ):
        side = random.randint(1, LONGEST_SIDE)
        too_far_along_x_to_touch = LONGEST_SIDE + 1
        part = Box(side, side, side) + Pos(too_far_along_x_to_touch, 0, UNDER_HALF_A_TENTH) * Box(side, side, side)
        part.label = str(uuid.uuid4())  # build123d writes solids that do not touch as one part only when it is named
        model_path = self._model_of(part, file_type=_any_file_type())

        parts = self._check(model_path)

        assert parts[0]["pieces"] == len(part.solids())
        assert parts[0]["pieces_off_the_bottom"] == 0

    def test_Given_named_part_of_two_blocks_apart_with_one_starting_over_half_a_tenth_of_a_millimeter_higher__Then_two_pieces_listed_and_one_off_the_bottom(
        self,
    ):
        side = random.randint(1, LONGEST_SIDE)
        too_far_along_x_to_touch = LONGEST_SIDE + 1
        part = Box(side, side, side) + Pos(too_far_along_x_to_touch, 0, OVER_HALF_A_TENTH) * Box(side, side, side)
        part.label = str(uuid.uuid4())  # build123d writes solids that do not touch as one part only when it is named
        model_path = self._model_of(part, file_type=_any_file_type())

        parts = self._check(model_path)

        assert parts[0]["pieces"] == len(part.solids())
        assert parts[0]["pieces_off_the_bottom"] == 1

    def test_Given_model_in_one_piece__Then_no_smallest_gap_listed_and_no_piece_off_the_bottom(self):
        model_path = self._model_of(_any_box(), file_type=_any_file_type())

        parts = self._check(model_path)

        assert parts[0]["pieces"] == 1
        assert parts[0]["smallest_gap_mm"] is None
        assert parts[0]["pieces_off_the_bottom"] == 0

    def test_Given_mesh_of_a_block_with_a_smaller_block_sitting_on_its_top_as_a_body_of_its_own__Then_one_part_listed_as_one_piece(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_block_with_a_smaller_block_sitting_on_its_top(model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 1

    def test_Given_mesh_of_a_block_with_two_smaller_blocks_on_its_top_that_meet_along_one_edge__Then_one_part_listed_as_one_closed_piece(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_block_with_two_smaller_blocks_on_its_top_that_meet_along_one_edge(model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is True

    def test_Given_mesh_of_a_hollow_ball_with_a_loose_ball_inside_its_hollow__Then_one_part_listed_as_two_pieces(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_hollow_ball_with_a_loose_ball_inside(model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == HOLLOW_BALL_AND_THE_LOOSE_BALL_INSIDE_IT

    def test_Given_cube_exactly_as_big_as_the_build_volume__Then_listed_as_fitting_the_printer(self):
        cube = Box(BUILD_VOLUME, BUILD_VOLUME, BUILD_VOLUME)
        model_path = self._model_of(cube, file_type=_any_file_type())

        parts = self._check(model_path)

        assert parts[0]["size_mm"] == {"x": BUILD_VOLUME, "y": BUILD_VOLUME, "z": BUILD_VOLUME}
        assert parts[0]["fits_printer"] is True

    @pytest.mark.parametrize(
        "axis_over_the_limit",
        [
            pytest.param("x", id="too-long-along-x"),
            pytest.param("y", id="too-long-along-y"),
            pytest.param("z", id="too-long-along-z"),
        ],
    )
    def test_Given_box_a_tenth_of_a_millimeter_over_the_build_volume_along_one_axis__Then_listed_as_not_fitting(
        self, axis_over_the_limit: Literal["x", "y", "z"]
    ):
        sizes = dict.fromkeys("xyz", BUILD_VOLUME) | {axis_over_the_limit: BUILD_VOLUME + TENTH}
        model_path = self._model_of(Box(sizes["x"], sizes["y"], sizes["z"]), file_type=_any_file_type())

        parts = self._check(model_path)

        assert parts[0]["size_mm"] == sizes
        assert parts[0]["fits_printer"] is False

    def test_Given_cube_over_the_build_volume_by_less_than_half_a_tenth__Then_listed_at_the_build_volume_and_as_fitting(
        self,
    ):
        side = BUILD_VOLUME + UNDER_HALF_A_TENTH
        model_path = self._model_of(Box(side, side, side), file_type=_any_file_type())

        parts = self._check(model_path)

        assert parts[0]["size_mm"] == {"x": BUILD_VOLUME, "y": BUILD_VOLUME, "z": BUILD_VOLUME}
        assert parts[0]["fits_printer"] is True

    def test_Given_bambu_studio_project_holding_one_box_twice_and_another_once__Then_each_listed_under_the_name_bambu_studio_shows_as_one_closed_piece_of_its_own_size(
        self,
    ):
        parts = self._check(TWO_BOXES_PROJECT)

        sizes_by_name = {part["name"]: part["size_mm"] for part in parts}

        assert len(parts) == len(SIZES_BY_NAME_IN_TWO_BOXES_PROJECT)
        assert sizes_by_name == SIZES_BY_NAME_IN_TWO_BOXES_PROJECT
        assert [part for part in parts if part["closed_solid"] is not True] == []
        assert [part for part in parts if part["pieces"] != 1] == []

    def test_Given_bambu_studio_project_whose_tall_box_is_only_a_modifier__Then_wide_boxes_listed_at_their_size_and_tall_box_in_no_pieces_with_nothing_measured(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_two_boxes_project_with_its_tall_box_only_a_modifier(model_path)

        parts = self._check(model_path)

        parts_by_name = {part["name"]: part for part in parts}

        assert parts_by_name["wide_box.stl_1"]["size_mm"] == SIZES_BY_NAME_IN_TWO_BOXES_PROJECT["wide_box.stl_1"]
        assert parts_by_name["wide_box.stl_2"]["size_mm"] == SIZES_BY_NAME_IN_TWO_BOXES_PROJECT["wide_box.stl_2"]
        assert parts_by_name["tall_box.stl"] == {
            "name": "tall_box.stl",
            "plate": PLATE_OF_THE_WIDE_BOXES,
            "size_mm": None,
            "size_inches": None,
            "closed_solid": None,
            "pieces": 0,
            "fragments": 0,
            "negative_parts": 0,
            "smallest_gap_mm": None,
            "pieces_off_the_bottom": None,
            "fits_printer": None,
        }

    def test_Given_bambu_studio_project_whose_box_is_painted_for_a_filament_the_project_has_no_color_for__Then_box_listed_as_one_closed_piece(
        self,
    ):
        any_color = f"#{random.randrange(0x1000000):06X}"
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_painted_box_project_with_a_color_for_its_first_filament_only(any_color, path=model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is True

    def test_Given_bambu_studio_project_that_holds_text_that_is_no_color_for_its_filament__Then_box_listed_as_one_closed_piece(
        self,
    ):
        text_that_is_no_color = "none"  # anything that is not a number sign and hexadecimal digits would do
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_painted_box_project_with_a_color_for_its_first_filament_only(text_that_is_no_color, path=model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is True

    def test_Given_bambu_studio_project_whose_tall_box_is_on_a_second_plate__Then_each_box_listed_with_the_plate_it_is_on(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_two_boxes_project_with_its_tall_box_on_a_second_plate(model_path)

        parts = self._check(model_path)

        plates_by_name = {part["name"]: part["plate"] for part in parts}

        assert plates_by_name == {
            "wide_box.stl_1": PLATE_OF_THE_WIDE_BOXES,
            "wide_box.stl_2": PLATE_OF_THE_WIDE_BOXES,
            "tall_box.stl": PLATE_OF_THE_TALL_BOX_ONCE_MOVED,
        }

    def test_Given_bambu_studio_project_whose_plate_lists_its_wide_boxes_and_not_its_tall_box__Then_tall_box_listed_as_on_no_plate_and_wide_boxes_on_theirs(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_with_its_tall_box_on_no_plate(model_path)

        parts = self._check(model_path)

        plates_by_name = {part["name"]: part["plate"] for part in parts}

        assert plates_by_name == {
            "wide_box.stl_1": PLATE_OF_THE_WIDE_BOXES,
            "wide_box.stl_2": PLATE_OF_THE_WIDE_BOXES,
            "tall_box.stl": None,
        }

    def test_Given_bambu_studio_project_whose_settings_list_no_plates__Then_its_parts_listed_as_on_no_plate(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_two_boxes_project_without_the_plates_in_its_settings(model_path)

        parts = self._check(model_path)

        assert len(parts) == len(SIZES_BY_NAME_IN_TWO_BOXES_PROJECT)
        assert [part for part in parts if part["plate"] is not None] == []

    def test_Given_bambu_studio_project_whose_object_is_a_bar_with_a_negative_part_across_it__Then_one_part_listed_at_the_bars_size_cut_by_one_negative_part_into_two_closed_pieces_its_thickness_apart(
        self,
    ):
        parts = self._check(JOINTED_BAR_PROJECT)

        assert len(parts) == 1
        assert parts[0]["name"] == NAME_IN_JOINTED_BAR_PROJECT
        assert parts[0]["size_mm"] == BAR_IN_JOINTED_BAR_PROJECT
        assert parts[0]["pieces"] == HALVES_OF_THE_BAR_ONCE_CUT
        assert parts[0]["closed_solid"] is True
        assert parts[0]["negative_parts"] == 1
        assert parts[0]["smallest_gap_mm"] == SLAB_THICKNESS_IN_JOINTED_BAR_PROJECT

    @pytest.mark.parametrize(
        "kind",
        [
            pytest.param("modifier_part", id="modifier-only-changes-settings-where-it-is"),
            pytest.param("support_blocker", id="support-blocker-only-keeps-supports-away"),
            pytest.param("support_enforcer", id="support-enforcer-only-asks-for-supports"),
        ],
    )
    def test_Given_bambu_studio_project_whose_bar_is_crossed_by_a_part_neither_normal_nor_negative__Then_bar_listed_alone_and_whole(
        self, kind: str
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_jointed_bar_project_with_its_slab_as(kind, path=model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["size_mm"] == BAR_IN_JOINTED_BAR_PROJECT
        assert parts[0]["pieces"] == 1
        assert parts[0]["negative_parts"] == 0

    def test_Given_bambu_studio_project_whose_object_is_made_of_two_normal_parts_that_overlap__Then_one_part_listed_in_one_piece_at_the_size_of_both_together(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_jointed_bar_project_with_its_slab_as("normal_part", path=model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["name"] == NAME_IN_JOINTED_BAR_PROJECT
        assert parts[0]["size_mm"] == BAR_AND_SLAB_IN_JOINTED_BAR_PROJECT
        assert parts[0]["negative_parts"] == 0
        assert parts[0]["pieces"] == 1

    def test_Given_bambu_studio_project_whose_bar_lies_wholly_inside_its_negative_part__Then_one_part_listed_in_no_pieces_cut_by_one_negative_part(
        self,
    ):
        sizes = _whole_sizes_that_all_differ()
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(extents=sizes),
            slab=trimesh.creation.box(extents=[size + 1 for size in sizes]),
            path=model_path,
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 0
        assert parts[0]["negative_parts"] == 1

    def test_Given_bambu_studio_project_whose_bar_has_a_triangle_missing_from_its_skin_and_a_negative_part_across_it__Then_bar_listed_uncut_and_not_as_a_closed_solid(
        self,
    ):
        sizes = _whole_sizes_that_all_differ()
        sticking_out_on_every_side = LONGEST_SIDE + 1
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=box_with_a_triangle_missing_from_its_skin(sizes),
            slab=trimesh.creation.box(extents=[sizes[0] / 2, sticking_out_on_every_side, sticking_out_on_every_side]),
            path=model_path,
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["size_mm"] == _as_size(sizes)
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is False

    def test_Given_bambu_studio_project_whose_bar_has_a_negative_part_across_it_with_a_triangle_missing_from_its_skin__Then_bar_listed_uncut_and_not_as_a_closed_solid(
        self,
    ):
        sizes = _whole_sizes_that_all_differ()
        sticking_out_on_every_side = LONGEST_SIDE + 1
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(extents=sizes),
            slab=box_with_a_triangle_missing_from_its_skin(
                [sizes[0] / 2, sticking_out_on_every_side, sticking_out_on_every_side]
            ),
            path=model_path,
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["size_mm"] == _as_size(sizes)
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is False

    def test_Given_bambu_studio_project_whose_bar_has_across_it_a_negative_part_that_carries_a_stray_triangle__Then_bar_listed_cut_in_two_pieces(
        self,
    ):
        sizes = _whole_sizes_that_all_differ()
        sticking_out_on_every_side = LONGEST_SIDE + 1
        ends_of_the_bar_left_by_a_cut_across_its_middle = 2
        negative_part = trimesh.creation.box(
            extents=[sizes[0] / 2, sticking_out_on_every_side, sticking_out_on_every_side]
        )
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(extents=sizes),
            slab=with_a_stray_triangle_floating_above_it(negative_part),
            path=model_path,
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == ends_of_the_bar_left_by_a_cut_across_its_middle

    def test_Given_bambu_studio_project_whose_bar_runs_through_a_hollow_negative_part__Then_bar_listed_in_three_pieces(
        self,
    ):
        # The bar is thinner than the hollow is wide and longer than the negative part, so the wall on either side of
        # the hollow cuts through it and the stretch inside the hollow is left.
        thickness = random.randint(1, LONGEST_SIDE // 8)
        ends_of_the_bar_and_its_stretch_inside_the_hollow = 3
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(extents=[8 * thickness, thickness, thickness]),
            slab=_hollow_cube(side=4 * thickness, side_of_the_hollow=2 * thickness),
            path=model_path,
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == ends_of_the_bar_and_its_stretch_inside_the_hollow

    def test_Given_bambu_studio_project_whose_bar_has_a_triangle_missing_from_its_skin_and_a_later_normal_part_across_it__Then_one_part_listed_as_two_pieces_not_a_closed_solid(
        self,
    ):
        sizes = _whole_sizes_that_all_differ()
        sticking_out_on_every_side = LONGEST_SIDE + 1
        bar_and_the_part_across_it = [
            box_with_a_triangle_missing_from_its_skin(sizes),
            trimesh.creation.box(extents=[sizes[0] / 2, sticking_out_on_every_side, sticking_out_on_every_side]),
        ]
        bar, part_across_it = bar_and_the_part_across_it
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=bar, slab=part_across_it, kind_of_slab="normal_part", path=model_path
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == len(bar_and_the_part_across_it)
        assert parts[0]["closed_solid"] is False

    def test_Given_bambu_studio_project_whose_bar_has_beside_it_a_later_normal_part_with_a_triangle_missing_from_its_skin__Then_one_part_listed_as_two_pieces_not_a_closed_solid(
        self,
    ):
        beside_the_bar = box_with_a_triangle_missing_from_its_skin(_whole_sizes_that_all_differ())
        _ = beside_the_bar.apply_translation([LONGEST_SIDE + 1, 0, 0])  # too far along x to touch
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(extents=_whole_sizes_that_all_differ()),
            slab=beside_the_bar,
            kind_of_slab="normal_part",
            path=model_path,
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == CLOSED_BOX_AND_BOX_WITH_A_TRIANGLE_MISSING
        assert parts[0]["closed_solid"] is False

    def test_Given_bambu_studio_project_whose_hollow_box_has_a_negative_part_wholly_inside_its_hollow__Then_one_part_listed_in_one_piece(
        self,
    ):
        side_of_the_negative_part = random.randint(1, LONGEST_SIDE)
        side_of_the_hollow = side_of_the_negative_part + random.randint(1, LONGEST_SIDE)
        side = side_of_the_hollow + random.randint(1, LONGEST_SIDE)
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=_hollow_cube(side=side, side_of_the_hollow=side_of_the_hollow),
            slab=trimesh.creation.box(extents=[side_of_the_negative_part] * 3),
            path=model_path,
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["negative_parts"] == 1
        assert parts[0]["pieces"] == 1

    def test_Given_bambu_studio_project_whose_box_lies_loose_inside_the_hollow_of_a_later_hollow_part__Then_one_part_listed_as_two_pieces(
        self,
    ):
        side_of_the_box = random.randint(1, LONGEST_SIDE)
        side_of_the_hollow = side_of_the_box + random.randint(1, LONGEST_SIDE)
        side = side_of_the_hollow + random.randint(1, LONGEST_SIDE)
        box_and_the_hollow_part_around_it = [
            trimesh.creation.box(extents=[side_of_the_box] * 3),
            _hollow_cube(side=side, side_of_the_hollow=side_of_the_hollow),
        ]
        box, hollow_part = box_and_the_hollow_part_around_it
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_jointed_bar_project_with_other_meshes(
            bar=box, slab=hollow_part, kind_of_slab="normal_part", path=model_path
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == len(box_and_the_hollow_part_around_it)

    def test_Given_bambu_studio_project_that_places_one_negative_mesh_twice_across_its_bar__Then_bar_listed_in_three_pieces_cut_by_two_negative_parts(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_jointed_bar_project_with_its_slab_placed_again(further_along_the_bar=QUARTER_OF_THE_BAR, path=model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["negative_parts"] == PLACES_OF_THE_SLAB_ONCE_PLACED_AGAIN
        assert parts[0]["pieces"] == PLACES_OF_THE_SLAB_ONCE_PLACED_AGAIN + 1

    @pytest.mark.parametrize(
        "bend",
        [
            pytest.param(0, id="flat-so-enclosing-nothing-wherever-it-lies"),
            pytest.param(BEND_OF_A_REAL_SCRAP, id="bent-by-a-hair-so-enclosing-next-to-nothing"),
        ],
    )
    def test_Given_box_with_stray_scraps_floating_beside_it__Then_listed_as_one_closed_piece_the_size_of_the_box_with_the_scraps_counted_as_fragments(
        self, bend: float
    ):
        sizes = _whole_sizes_that_all_differ()
        scraps = random.randint(1, 5)
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_box_with_stray_scraps(sizes, scraps=scraps, bend=bend, path=model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is True
        assert parts[0]["size_mm"] == _as_size(sizes)
        assert parts[0]["fragments"] == scraps

    def test_Given_model_that_holds_no_more_than_a_flat_triangle__Then_one_part_listed_in_no_pieces_with_one_fragment(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_flat_triangle(model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 0
        assert parts[0]["fragments"] == 1

    def test_Given_box_with_a_flap_lying_on_one_triangle_of_its_skin__Then_listed_as_one_closed_piece_with_the_flap_counted_as_one_fragment(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_box_with_a_flap_lying_on_one_triangle_of_its_skin(_whole_sizes_that_all_differ(), path=model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is True
        assert parts[0]["fragments"] == 1

    def test_Given_box_with_a_line_along_each_edge_of_one_triangle_of_its_skin__Then_listed_as_one_closed_piece_with_the_lines_counted_as_fragments(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_box_with_a_line_along_each_edge_of_one_triangle_of_its_skin(
            _whole_sizes_that_all_differ(), path=model_path
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == 1
        assert parts[0]["closed_solid"] is True
        assert parts[0]["fragments"] == EDGES_OF_A_TRIANGLE

    def test_Given_bambu_studio_project_whose_bar_carries_a_stray_triangle_in_its_mesh__Then_bar_listed_at_its_own_size_cut_in_two_closed_pieces_with_one_fragment(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_jointed_bar_project_with_a_stray_triangle_in_its_bar(model_path)

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["size_mm"] == BAR_IN_JOINTED_BAR_PROJECT
        assert parts[0]["pieces"] == HALVES_OF_THE_BAR_ONCE_CUT
        assert parts[0]["closed_solid"] is True
        assert parts[0]["fragments"] == 1

    def test_Given_named_part_of_three_blocks_in_a_row_with_its_narrower_gap_between_the_last_two__Then_listed_as_three_pieces_with_the_narrower_gap_as_the_smallest(
        self,
    ):
        side = random.randint(1, LONGEST_SIDE)
        narrower_gap = random.randint(10, 50) / 100  # any whole hundredths would do, which is what gaps are listed to
        wider_gap = narrower_gap + random.randint(10, 50) / 100
        blocks = [
            Box(side, side, side),
            Pos(side + wider_gap, 0, 0) * Box(side, side, side),
            Pos(2 * side + wider_gap + narrower_gap, 0, 0) * Box(side, side, side),
        ]
        part = blocks[0] + blocks[1] + blocks[2]
        part.label = str(uuid.uuid4())  # build123d writes solids that do not touch as one part only when it is named
        model_path = self._model_of(part, file_type=_any_file_type())

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["pieces"] == len(blocks)
        assert parts[0]["smallest_gap_mm"] == narrower_gap

    def test_Given_named_part_of_two_blocks_several_millimeters_apart__Then_that_distance_listed_as_the_smallest_gap(
        self,
    ):
        side = random.randint(1, LONGEST_SIDE)
        distance = random.randint(2, LONGEST_SIDE)  # whole millimeters, more than the gap of any joint
        part = Box(side, side, side) + Pos(side + distance, 0, 0) * Box(side, side, side)
        part.label = str(uuid.uuid4())  # build123d writes solids that do not touch as one part only when it is named
        model_path = self._model_of(part, file_type=_any_file_type())

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["smallest_gap_mm"] == distance

    def test_Given_two_boxes_apart_in_one_mesh_with_a_triangle_missing_from_the_skin_of_one__Then_listed_as_two_pieces_not_a_closed_solid_and_with_no_smallest_gap(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_closed_box_beside_a_box_with_a_triangle_missing(model_path)

        parts = self._check(model_path)

        assert parts[0]["pieces"] == CLOSED_BOX_AND_BOX_WITH_A_TRIANGLE_MISSING
        assert parts[0]["closed_solid"] is False
        assert parts[0]["smallest_gap_mm"] is None

    def test_Given_two_boxes_apart_in_one_mesh_with_a_triangle_of_one_facing_the_wrong_way__Then_listed_as_two_pieces_not_a_closed_solid_and_with_no_smallest_gap(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}{_any_file_type()}"
        _write_box_beside_a_box_with_a_triangle_facing_the_wrong_way(model_path)

        parts = self._check(model_path)

        assert parts[0]["pieces"] == BOX_AND_BOX_WITH_A_TRIANGLE_FACING_THE_WRONG_WAY
        assert parts[0]["closed_solid"] is False
        assert parts[0]["smallest_gap_mm"] is None

    def test_Given_bambu_studio_project_that_turns_on_its_plate_a_bar_with_a_second_negative_part_further_along_it__Then_bar_listed_turned_and_cut_in_three(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_jointed_bar_project_with_its_slab_placed_again(
            further_along_the_bar=QUARTER_OF_THE_BAR,
            placement_on_the_plate=PLACEMENT_TURNED_A_QUARTER_ABOUT_Z,
            path=model_path,
        )

        parts = self._check(model_path)

        assert len(parts) == 1
        assert parts[0]["size_mm"] == BAR_TURNED_A_QUARTER_ABOUT_Z
        assert parts[0]["negative_parts"] == PLACES_OF_THE_SLAB_ONCE_PLACED_AGAIN
        assert parts[0]["pieces"] == PLACES_OF_THE_SLAB_ONCE_PLACED_AGAIN + 1
