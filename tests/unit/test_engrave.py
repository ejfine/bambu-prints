import itertools
import math
import operator
import os
import random
import zipfile
from pathlib import Path
from typing import NamedTuple
from xml.etree import ElementTree as ET

import manifold3d
import pytest
import trimesh
from fontTools import ttLib

from bambu_prints import model_as_printed
from tests.unit.engraving import DEPTH_WHEN_NONE_GIVEN
from tests.unit.engraving import FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP
from tests.unit.engraving import LETTER_HEIGHT_WHEN_NONE_GIVEN
from tests.unit.engraving import WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN
from tests.unit.engraving import RunsEngrave
from tests.unit.engraving import material_of
from tests.unit.engraving import middle_of
from tests.unit.engraving import only_part_in
from tests.unit.engraving import sizes_of
from tests.unit.engraving import write_project_of_a_plate_a_hair_higher_right_of_its_middle
from tests.unit.font_fixtures import AREA_OF_T
from tests.unit.font_fixtures import H_AS_ONE_BLOCK
from tests.unit.font_fixtures import TOP_OF_A_CAPITAL
from tests.unit.font_fixtures import TOP_OF_A_LOW_LETTER
from tests.unit.font_fixtures import LetterDrawn
from tests.unit.font_fixtures import rectangle
from tests.unit.font_fixtures import write_font
from tests.unit.project_fixtures import JOINTED_BAR_PROJECT
from tests.unit.project_fixtures import MESHES_FILE
from tests.unit.project_fixtures import PAINTED_BOX_PROJECT
from tests.unit.project_fixtures import PLATE_FILE
from tests.unit.project_fixtures import SETTINGS_FILE
from tests.unit.project_fixtures import TWO_BOXES_PROJECT
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import write_jointed_bar_project_with_other_meshes
from tests.unit.project_fixtures import write_painted_box_project_placed
from tests.unit.project_fixtures import write_painted_box_project_with_its_mesh_in_the_build_file
from tests.unit.project_fixtures import write_project
from tests.unit.project_fixtures import xml

REACH_OUT_OF_THE_PART = 1  # millimeters
SMALLEST_GAP_BETWEEN_LETTERS = 0.8  # millimeters
PATH = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}path"
UUID = "{http://schemas.microsoft.com/3dmanufacturing/production/2015/06}UUID"
LEFT_WHERE_IT_IS = "1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"  # the way Bambu Studio's settings write a placement
# A curve that a TrueType font draws in the corner of a square cuts a 24th of the square's area off.
SHARE_OF_A_SQUARE_LEFT_BY_ROUNDING_ITS_CORNERS = 1 - 4 / 24


def _heights_in_the_last_mesh_of(project_path: Path) -> list[float]:
    *_, last_mesh = xml(files_of(project_path)[MESHES_FILE]).iterfind("{*}resources/{*}object/{*}mesh")
    return [float(vertex.attrib["z"]) for vertex in last_mesh.iterfind("{*}vertices/{*}vertex")]


def _only_gained_something(content: bytes, *, became: bytes) -> bool:
    same_at_start = len(os.path.commonprefix([content, became]))
    same_at_end = len(os.path.commonprefix([content[::-1], became[::-1]]))
    return same_at_start + same_at_end >= len(content)


def _compression_by_file_in(project_path: Path) -> dict[str, int]:
    with zipfile.ZipFile(project_path) as project:
        return {stored.filename: stored.compress_type for stored in project.infolist()}


def _numbers_of_the_objects_in(project_path: Path) -> list[str]:
    model_files = [content for name, content in files_of(project_path).items() if name.endswith(".model")]
    return [
        stored.attrib["id"] for content in model_files for stored in xml(content).iterfind("{*}resources/{*}object")
    ]


class MeshesListed(NamedTuple):
    in_the_object: list[str]
    in_the_settings: list[str]


def _meshes_listed_in(project_path: Path) -> MeshesListed:
    files = files_of(project_path)
    components = xml(files[PLATE_FILE]).iterfind("{*}resources/{*}object/{*}components/{*}component")
    parts = xml(files[SETTINGS_FILE]).iterfind("object/part")
    return MeshesListed(
        in_the_object=[component.attrib["objectid"] for component in components],
        in_the_settings=[part.attrib["id"] for part in parts],
    )


def _settings_of_the_last_part_in(project_path: Path) -> ET.Element:
    *_, last_part = xml(files_of(project_path)[SETTINGS_FILE]).iterfind("object/part")
    return last_part


def _last_id_of(kind: str, *, file: bytes) -> str:
    *_, last = xml(file).iterfind(f"{{*}}resources/{{*}}object/{kind}")
    return last.attrib[UUID]


def _id_after(previous: str) -> str:
    # Bambu Studio counts on in the first eight hexadecimal digits and keeps the rest
    return f"{int(previous[:8], 16) + 1:08x}{previous[8:]}"


def _bar_is_left_of_the_middle(letter_l: manifold3d.Manifold) -> bool:
    middle, _ = middle_of(letter_l)
    left_half = letter_l.trim_by_plane((-1, 0, 0), -middle)
    return left_half.volume() > letter_l.volume() / 2


class TestWhenTextEngraved(RunsEngrave):
    def test_Then_part_has_one_negative_part_more(self):
        negative_parts_before = only_part_in(PAINTED_BOX_PROJECT).negative_parts

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        assert only_part_in(self.engraved_path).negative_parts == negative_parts_before + 1

    def test_Then_letter_taken_out_of_the_part_as_deep_as_asked(self):
        volume_of_letter = WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN * LETTER_HEIGHT_WHEN_NONE_GIVEN * DEPTH_WHEN_NONE_GIVEN

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        assert self._material_removed_from(PAINTED_BOX_PROJECT).volume() == pytest.approx(volume_of_letter)

    def test_Then_letter_in_the_middle_of_the_part(self):
        middle_of_part = middle_of(material_of(only_part_in(PAINTED_BOX_PROJECT)))

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        assert middle_of(self._material_removed_from(PAINTED_BOX_PROJECT)) == pytest.approx(middle_of_part)

    def test_Then_negative_part_reaches_out_of_the_surface(self):
        top_of_box = max(_heights_in_the_last_mesh_of(PAINTED_BOX_PROJECT))

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        top_of_negative_part = max(_heights_in_the_last_mesh_of(self.engraved_path))

        assert top_of_negative_part - top_of_box == pytest.approx(REACH_OUT_OF_THE_PART)

    def test_When_text_has_several_letters__Then_each_is_as_far_from_the_next_as_the_font_says(self):
        advance = LETTER_HEIGHT_WHEN_NONE_GIVEN * H_AS_ONE_BLOCK.advance / TOP_OF_A_CAPITAL

        self._engrave("HHH", project_path=PAINTED_BOX_PROJECT)

        letters = self._material_removed_from(PAINTED_BOX_PROJECT).decompose()
        left_edges = sorted(letter.bounding_box()[0] for letter in letters)

        assert left_edges == pytest.approx([left_edges[0], left_edges[0] + advance, left_edges[0] + 2 * advance])

    def test_Given_letter_drawn_with_curves__Then_letter_taken_out_is_as_round(self):
        square = rectangle(left=0, bottom=0, right=TOP_OF_A_CAPITAL, top=TOP_OF_A_CAPITAL)
        letter_o = LetterDrawn([square], advance=TOP_OF_A_CAPITAL, rounded=True)
        write_font(self.font_path, letters={"H": H_AS_ONE_BLOCK, "O": letter_o})
        volume_of_square = LETTER_HEIGHT_WHEN_NONE_GIVEN**2 * DEPTH_WHEN_NONE_GIVEN

        self._engrave("O", project_path=PAINTED_BOX_PROJECT)

        volume_of_letter = self._material_removed_from(PAINTED_BOX_PROJECT).volume()

        assert volume_of_letter / volume_of_square == pytest.approx(
            SHARE_OF_A_SQUARE_LEFT_BY_ROUNDING_ITS_CORNERS, abs=0.01
        )

    def test_Given_jointed_part__Then_its_joints_stay_cut(self):
        before = only_part_in(JOINTED_BAR_PROJECT)

        self._engrave("H", project_path=JOINTED_BAR_PROJECT)

        after = only_part_in(self.engraved_path)

        assert (len(after.pieces), after.negative_parts) == (len(before.pieces), before.negative_parts + 1)

    def test_Then_nothing_that_was_in_the_project_is_changed_or_lost(self):
        before = files_of(PAINTED_BOX_PROJECT)

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        after = files_of(self.engraved_path)

        assert after != before
        assert [name for name in before if not _only_gained_something(before[name], became=after.get(name, b""))] == []

    def test_Then_every_file_in_the_project_is_compressed_as_before(self):
        # Bambu Studio compressed some of the files in this project and stored the others as they are
        self._engrave("H", project_path=JOINTED_BAR_PROJECT)

        assert _compression_by_file_in(self.engraved_path) == _compression_by_file_in(JOINTED_BAR_PROJECT)

    def test_Given_mesh_that_nothing_on_the_plate_uses__Then_number_of_the_new_mesh_is_not_its_number(self):
        files = files_of(PAINTED_BOX_PROJECT)
        [object_on_the_plate] = xml(files[PLATE_FILE]).iterfind("{*}resources/{*}object")
        next_number = int(object_on_the_plate.attrib["id"]) + 1
        unused_mesh = xml(files[MESHES_FILE])
        [stored] = unused_mesh.iterfind("{*}resources/{*}object")
        stored.set("id", str(next_number))
        files["3D/Objects/object_2.model"] = ET.tostring(unused_mesh)
        write_project(files, path=self.project_path)

        self._engrave("H", project_path=self.project_path)

        numbers = _numbers_of_the_objects_in(self.engraved_path)

        assert len(numbers) == len(_numbers_of_the_objects_in(self.project_path)) + 1
        assert sorted(numbers) == sorted(set(numbers))

    def test_Then_negative_part_is_listed_last(self):
        before = _meshes_listed_in(JOINTED_BAR_PROJECT)

        self._engrave("H", project_path=JOINTED_BAR_PROJECT)

        *_, new_mesh = _numbers_of_the_objects_in(self.engraved_path)

        assert _meshes_listed_in(self.engraved_path) == MeshesListed(
            in_the_object=[*before.in_the_object, new_mesh], in_the_settings=[*before.in_the_settings, new_mesh]
        )

    def test_Then_negative_part_has_a_name_that_does_not_repeat_the_text(self):
        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        entries = _settings_of_the_last_part_in(self.engraved_path).iterfind("metadata")

        assert {entry.attrib["key"]: entry.attrib["value"] for entry in entries} == {
            "name": "engraving",
            "matrix": LEFT_WHERE_IT_IS,
        }

    def test_Then_mesh_of_the_negative_part_is_described_like_any_other(self):
        # both are blocks of as many triangles
        [of_the_box] = _settings_of_the_last_part_in(PAINTED_BOX_PROJECT).iterfind("mesh_stat")

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        described = _settings_of_the_last_part_in(self.engraved_path).iterfind("mesh_stat")

        assert [mesh.attrib for mesh in described] == [of_the_box.attrib]

    def test_Then_negative_part_has_the_id_after_the_last_part_of_the_object(self):
        component = "{*}components/{*}component"
        id_before = _last_id_of(component, file=files_of(JOINTED_BAR_PROJECT)[PLATE_FILE])

        self._engrave("H", project_path=JOINTED_BAR_PROJECT)

        new_id = _last_id_of(component, file=files_of(self.engraved_path)[PLATE_FILE])

        assert new_id == _id_after(id_before)

    def test_Then_mesh_of_the_negative_part_has_the_id_after_the_last_mesh(self):
        id_before = _last_id_of(".", file=files_of(JOINTED_BAR_PROJECT)[MESHES_FILE])

        self._engrave("H", project_path=JOINTED_BAR_PROJECT)

        new_id = _last_id_of(".", file=files_of(self.engraved_path)[MESHES_FILE])

        assert new_id == _id_after(id_before)

    def test_Given_two_parts_that_share_a_mesh__When_one_of_them_named__Then_only_that_one_engraved(self):
        before = model_as_printed.read_parts(str(TWO_BOXES_PROJECT))
        _, second_of_the_wide_boxes, _ = [part.name for part in before]

        self._engrave("H", "--part", second_of_the_wide_boxes, project_path=TWO_BOXES_PROJECT)

        after = model_as_printed.read_parts(str(self.engraved_path))

        assert [part.negative_parts - was.negative_parts for part, was in zip(after, before, strict=True)] == [0, 1, 0]

    def test_Given_parts_with_their_meshes_in_files_of_their_own__Then_mesh_added_to_the_file_of_the_named_part(self):
        *_, tall_box = [part.name for part in model_as_printed.read_parts(str(TWO_BOXES_PROJECT))]
        files_before = files_of(TWO_BOXES_PROJECT)
        *_, component = xml(files_before[PLATE_FILE]).iterfind("{*}resources/{*}object/{*}components/{*}component")
        file_of_the_tall_box = component.attrib[PATH].removeprefix("/")

        self._engrave("H", "--part", tall_box, project_path=TWO_BOXES_PROJECT)

        files_after = files_of(self.engraved_path)

        assert {name for name in files_after if files_after[name] != files_before[name]} == {
            PLATE_FILE,
            SETTINGS_FILE,
            file_of_the_tall_box,
        }

    def test_Given_several_objects__Then_negative_part_has_the_id_after_the_last_part_of_its_own(self):
        first_part, *_ = [part.name for part in model_as_printed.read_parts(str(TWO_BOXES_PROJECT))]
        first_object, *_ = xml(files_of(TWO_BOXES_PROJECT)[PLATE_FILE]).iterfind("{*}resources/{*}object")
        [only_component] = first_object.iterfind("{*}components/{*}component")

        self._engrave("H", "--part", first_part, project_path=TWO_BOXES_PROJECT)

        first_object, *_ = xml(files_of(self.engraved_path)[PLATE_FILE]).iterfind("{*}resources/{*}object")
        *_, new_component = first_object.iterfind("{*}components/{*}component")

        assert new_component.attrib[UUID] == _id_after(only_component.attrib[UUID])

    def test_Given_object_scaled_and_turned__Then_letter_upright_and_as_large_as_asked(self):
        scale = random.uniform(1.1, 2)
        turn = math.radians(random.uniform(10, 80))
        along, across = scale * math.cos(turn), scale * math.sin(turn)
        placement = [along, across, 0, -across, along, 0, 0, 0, scale, 128, 128, 5 * scale]
        write_painted_box_project_placed(placement, path=self.project_path)

        self._engrave("H", project_path=self.project_path)

        assert sizes_of(self._material_removed_from(self.project_path)) == pytest.approx(
            (WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN, LETTER_HEIGHT_WHEN_NONE_GIVEN, DEPTH_WHEN_NONE_GIVEN)
        )

    def test_Given_object_mirrored__Then_letter_is_not(self):
        mirrored_in_x = [-1, 0, 0, 0, 1, 0, 0, 0, 1, 128, 128, 5]
        write_painted_box_project_placed(mirrored_in_x, path=self.project_path)

        self._engrave("L", project_path=self.project_path)

        assert _bar_is_left_of_the_middle(self._material_removed_from(self.project_path))

    def test_When_underside_asked_for__Then_letter_taken_out_from_below(self):
        _, _, bottom_of_box, _, _, _ = material_of(only_part_in(PAINTED_BOX_PROJECT)).bounding_box()

        self._engrave("H", project_path=PAINTED_BOX_PROJECT, side="bottom")

        _, _, lowest, _, _, highest = self._material_removed_from(PAINTED_BOX_PROJECT).bounding_box()

        assert (lowest, highest) == pytest.approx((bottom_of_box, bottom_of_box + DEPTH_WHEN_NONE_GIVEN))

    def test_When_underside_asked_for__Then_letter_reads_from_below(self):
        self._engrave("L", project_path=PAINTED_BOX_PROJECT, side="bottom")

        seen_from_above = self._material_removed_from(PAINTED_BOX_PROJECT)
        seen_from_below = seen_from_above.mirror((1, 0, 0))

        assert _bar_is_left_of_the_middle(seen_from_below)

    def test_Given_pieces_of_one_size__Then_letter_in_the_middle_of_the_one_furthest_to_the_left(self):
        pieces = [model_as_printed.as_manifold(piece.mesh) for piece in only_part_in(JOINTED_BAR_PROJECT).pieces]
        middle_of_left_piece, _ = sorted(middle_of(piece) for piece in pieces)

        self._engrave("H", project_path=JOINTED_BAR_PROJECT)

        assert middle_of(self._material_removed_from(JOINTED_BAR_PROJECT)) == pytest.approx(middle_of_left_piece)

    def test_Given_pieces_of_several_sizes__Then_letter_in_the_middle_of_the_largest(self):
        bar = trimesh.creation.box(extents=(60, 10, 6))
        cut_left_of_its_middle = trimesh.creation.box(extents=(1, 20, 20))
        cut_left_of_its_middle.apply_translation((-10, 0, 0))
        write_jointed_bar_project_with_other_meshes(bar=bar, slab=cut_left_of_its_middle, path=self.project_path)
        pieces = [model_as_printed.as_manifold(piece.mesh) for piece in only_part_in(self.project_path).pieces]
        _, largest = sorted(pieces, key=manifold3d.Manifold.volume)

        self._engrave("H", project_path=self.project_path)

        assert middle_of(self._material_removed_from(self.project_path)) == pytest.approx(middle_of(largest))

    def test_Given_pieces_of_one_size_one_behind_the_other__Then_letter_in_the_middle_of_the_front_one(self):
        # A project's numbers are rounded, so pieces in a row seldom start at exactly the same x. Here the one behind
        # starts a few thousandths of a millimeter further left.
        turned_by_a_hair = trimesh.transformations.rotation_matrix(0.0001, (0, 0, 1))
        bar = trimesh.creation.box(extents=(10, 60, 6), transform=turned_by_a_hair)
        cut_across_its_middle = trimesh.creation.box(extents=(20, 1, 20), transform=turned_by_a_hair)
        write_jointed_bar_project_with_other_meshes(bar=bar, slab=cut_across_its_middle, path=self.project_path)
        pieces = [model_as_printed.as_manifold(piece.mesh) for piece in only_part_in(self.project_path).pieces]
        middle_of_front_piece, _ = sorted((middle_of(piece) for piece in pieces), key=operator.itemgetter(1))

        self._engrave("H", project_path=self.project_path)

        assert middle_of(self._material_removed_from(self.project_path)) == pytest.approx(middle_of_front_piece)

    def test_When_a_piece_is_named_by_its_number__Then_letter_in_the_middle_of_it(self):
        pieces = [model_as_printed.as_manifold(piece.mesh) for piece in only_part_in(JOINTED_BAR_PROJECT).pieces]
        _, middle_of_right_piece = sorted(middle_of(piece) for piece in pieces)

        self._engrave("H", "--piece", "2", project_path=JOINTED_BAR_PROJECT)

        assert middle_of(self._material_removed_from(JOINTED_BAR_PROJECT)) == pytest.approx(middle_of_right_piece)

    def test_When_a_place_is_asked_for__Then_letter_that_far_from_the_middle(self):
        to_the_right, to_the_back = random.uniform(-5, 5), random.uniform(-5, 5)
        middle_x, middle_y = middle_of(material_of(only_part_in(PAINTED_BOX_PROJECT)))

        self._engrave("H", f"--at={to_the_right},{to_the_back}", project_path=PAINTED_BOX_PROJECT)

        assert middle_of(self._material_removed_from(PAINTED_BOX_PROJECT)) == pytest.approx(
            (middle_x + to_the_right, middle_y + to_the_back)
        )

    def test_When_a_place_on_the_underside_is_asked_for__Then_measured_as_seen_from_below(self):
        to_the_right, to_the_back = random.uniform(1, 5), random.uniform(1, 5)
        middle_x, middle_y = middle_of(material_of(only_part_in(PAINTED_BOX_PROJECT)))

        self._engrave("H", f"--at={to_the_right},{to_the_back}", project_path=PAINTED_BOX_PROJECT, side="bottom")

        assert middle_of(self._material_removed_from(PAINTED_BOX_PROJECT)) == pytest.approx(
            (middle_x - to_the_right, middle_y + to_the_back)
        )

    def test_When_an_angle_is_asked_for__Then_letter_turned_to_the_left_by_it(self):
        angle = random.uniform(10, 80)

        self._engrave("H", "--angle", str(angle), project_path=PAINTED_BOX_PROJECT)

        turned_back = self._material_removed_from(PAINTED_BOX_PROJECT).rotate((0, 0, -angle))

        assert sizes_of(turned_back) == pytest.approx(
            (WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN, LETTER_HEIGHT_WHEN_NONE_GIVEN, DEPTH_WHEN_NONE_GIVEN)
        )

    def test_When_an_angle_on_the_underside_is_asked_for__Then_letter_turned_to_the_left_as_seen_from_below(self):
        angle = random.uniform(10, 80)

        self._engrave("H", "--angle", str(angle), project_path=PAINTED_BOX_PROJECT, side="bottom")

        seen_from_below = self._material_removed_from(PAINTED_BOX_PROJECT).mirror((1, 0, 0))

        assert sizes_of(seen_from_below.rotate((0, 0, -angle))) == pytest.approx(
            (WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN, LETTER_HEIGHT_WHEN_NONE_GIVEN, DEPTH_WHEN_NONE_GIVEN)
        )

    def test_When_a_place_and_an_angle_are_asked_for__Then_place_not_turned_along_with_the_letter(self):
        to_the_right = random.uniform(1, 5)
        middle_x, middle_y = middle_of(material_of(only_part_in(PAINTED_BOX_PROJECT)))

        self._engrave("H", "--angle", "90", f"--at={to_the_right},0", project_path=PAINTED_BOX_PROJECT)

        assert middle_of(self._material_removed_from(PAINTED_BOX_PROJECT)) == pytest.approx(
            (middle_x + to_the_right, middle_y)
        )

    def test_Given_piece_that_is_higher_beside_the_text__Then_letter_taken_out_of_the_surface_under_it(self):
        height_of_plate = 4
        plate = trimesh.creation.box(extents=(60, 40, height_of_plate))
        tower = trimesh.creation.box(extents=(10, 10, 20))
        tower.apply_translation((20, 0, 0))
        write_jointed_bar_project_with_other_meshes(
            bar=plate, slab=tower, path=self.project_path, kind_of_slab="normal_part"
        )

        self._engrave("H", project_path=self.project_path)

        _, _, lowest, _, _, highest = self._material_removed_from(self.project_path).bounding_box()

        assert (lowest, highest) == pytest.approx((height_of_plate / 2 - DEPTH_WHEN_NONE_GIVEN, height_of_plate / 2))

    def test_Given_meshes_in_the_same_file_as_the_objects__Then_letter_taken_out(self):
        write_painted_box_project_with_its_mesh_in_the_build_file(self.project_path)

        self._engrave("H", project_path=self.project_path)

        assert sizes_of(self._material_removed_from(self.project_path)) == pytest.approx(
            (WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN, LETTER_HEIGHT_WHEN_NONE_GIVEN, DEPTH_WHEN_NONE_GIVEN)
        )

    def test_Given_meshes_in_the_same_file_as_the_objects__Then_new_mesh_comes_before_the_object_that_uses_it(self):
        write_painted_box_project_with_its_mesh_in_the_build_file(self.project_path)
        mesh_of_the_box, object_on_the_plate = _numbers_of_the_objects_in(self.project_path)

        self._engrave("H", project_path=self.project_path)

        first, _, last = _numbers_of_the_objects_in(self.engraved_path)

        assert (first, last) == (mesh_of_the_box, object_on_the_plate)

    def test_Given_surface_rough_by_less_than_half_a_print_layer__Then_letter_taken_out_all_the_same(self):
        write_project_of_a_plate_a_hair_higher_right_of_its_middle(self.project_path, higher_by=0.09)

        self._engrave("H", project_path=self.project_path)

        _, _, depth = sizes_of(self._material_removed_from(self.project_path))

        assert depth == pytest.approx(DEPTH_WHEN_NONE_GIVEN)

    def test_When_a_depth_is_asked_for__Then_letter_that_deep(self):
        depth = random.uniform(0.3, 2)

        self._engrave("H", "--depth", str(depth), project_path=PAINTED_BOX_PROJECT)

        _, _, depth_of_letter = sizes_of(self._material_removed_from(PAINTED_BOX_PROJECT))

        assert depth_of_letter == pytest.approx(depth)

    def test_When_a_phrase_has_its_word_break_on_a_joint__Then_engraved_across_the_pieces(self):
        place = f"--at={FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP},0"
        letters_in_the_phrase = 2

        self._engrave("I I", place, project_path=JOINTED_BAR_PROJECT)

        assert len(self._material_removed_from(JOINTED_BAR_PROJECT).decompose()) == letters_in_the_phrase

    def test_When_words_may_span_pieces__Then_word_engraved_across_a_joint(self):
        place = f"--at={FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP},0"
        word = "II"

        self._engrave(word, place, "--words-may-span-pieces", project_path=JOINTED_BAR_PROJECT)

        assert len(self._material_removed_from(JOINTED_BAR_PROJECT).decompose()) == len(word)

    def test_When_no_font_is_named__Then_letters_are_those_of_the_font_that_the_devcontainer_installs(self):
        # The font is put in the place of the installed one, which is not there where these tests run in CI.
        opened = self.mocker.patch.object(ttLib, ttLib.TTFont.__name__, return_value=ttLib.TTFont(self.font_path))

        self._engrave("H", project_path=PAINTED_BOX_PROJECT, names_a_font=False)

        opened.assert_called_once_with(Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"))

    def test_When_text_has_only_low_letters__Then_they_are_as_much_lower_than_a_capital_as_in_the_font(self):
        self._engrave("x", project_path=PAINTED_BOX_PROJECT)

        _, height, _ = sizes_of(self._material_removed_from(PAINTED_BOX_PROJECT))

        assert height == pytest.approx(LETTER_HEIGHT_WHEN_NONE_GIVEN * TOP_OF_A_LOW_LETTER / TOP_OF_A_CAPITAL)

    def test_When_a_letter_height_is_asked_for__Then_capital_that_high(self):
        letter_height = random.uniform(3, 12)

        self._engrave("H", "--letter-height", str(letter_height), project_path=PAINTED_BOX_PROJECT)

        _, height, _ = sizes_of(self._material_removed_from(PAINTED_BOX_PROJECT))

        assert height == pytest.approx(letter_height)

    def test_Given_letters_that_touch_in_the_font__Then_a_wall_left_between_them(self):
        self._engrave("MM", project_path=PAINTED_BOX_PROJECT)

        letters = self._material_removed_from(PAINTED_BOX_PROJECT).decompose()
        gaps = [one.min_gap(other, LETTER_HEIGHT_WHEN_NONE_GIVEN) for one, other in itertools.pairwise(letters)]

        assert gaps == [pytest.approx(SMALLEST_GAP_BETWEEN_LETTERS, abs=0.01)]

    def test_Given_part_a_hair_below_the_plate__Then_its_underside_engraved_all_the_same(self):
        half_the_height_of_the_box = 5
        a_hair = 0.001  # millimeters, as rounded numbers in a project put it there
        placement = [1, 0, 0, 0, 1, 0, 0, 0, 1, 128, 128, half_the_height_of_the_box - a_hair]
        write_painted_box_project_placed(placement, path=self.project_path)

        self._engrave("H", project_path=self.project_path, side="bottom")

        assert sizes_of(self._material_removed_from(self.project_path)) == pytest.approx(
            (WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN, LETTER_HEIGHT_WHEN_NONE_GIVEN, DEPTH_WHEN_NONE_GIVEN)
        )

    def test_Given_letter_whose_strokes_cross__Then_it_is_cut_once_where_they_do(self):
        area_of_letter = AREA_OF_T * (LETTER_HEIGHT_WHEN_NONE_GIVEN / TOP_OF_A_CAPITAL) ** 2

        self._engrave("T", project_path=PAINTED_BOX_PROJECT)

        volume_of_letter = self._material_removed_from(PAINTED_BOX_PROJECT).volume()

        assert volume_of_letter == pytest.approx(area_of_letter * DEPTH_WHEN_NONE_GIVEN)
