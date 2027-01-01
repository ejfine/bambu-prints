import os
import runpy
import sys
import zipfile
from pathlib import Path

import manifold3d
import pytest
from pytest_mock import MockerFixture

from bambu_prints import model_as_printed
from tests.unit.font_fixtures import H_AS_ONE_BLOCK
from tests.unit.font_fixtures import TOP_OF_A_CAPITAL
from tests.unit.font_fixtures import WIDTH_OF_H
from tests.unit.font_fixtures import LetterDrawn
from tests.unit.font_fixtures import rectangle
from tests.unit.font_fixtures import write_font
from tests.unit.project_fixtures import JOINTED_BAR_PROJECT
from tests.unit.project_fixtures import MESHES_FILE
from tests.unit.project_fixtures import PAINTED_BOX_PROJECT
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import xml

MODULE = "bambu_prints.engrave"
# In millimeters, what the command promises for a text that is given neither.
LETTER_HEIGHT_WHEN_NONE_GIVEN = 6
DEPTH_WHEN_NONE_GIVEN = 0.8
REACH_OUT_OF_THE_PART = 1  # millimeters
# A curve that a TrueType font draws in the corner of a square cuts a 24th of the square's area off.
SHARE_OF_A_SQUARE_LEFT_BY_ROUNDING_ITS_CORNERS = 1 - 4 / 24


def _only_part_in(project_path: Path) -> model_as_printed.Part:
    [part] = model_as_printed.read_parts(str(project_path))
    return part


def _material_of(part: model_as_printed.Part) -> manifold3d.Manifold:
    solids = [model_as_printed.as_manifold(piece.mesh) for piece in part.pieces]
    return manifold3d.Manifold.batch_boolean(solids, manifold3d.OpType.Add)


def _middle_of(solid: manifold3d.Manifold) -> tuple[float, float]:
    left, front, _, right, back, _ = solid.bounding_box()
    return (left + right) / 2, (front + back) / 2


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


class TestWhenTextEngraved:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path, mocker: MockerFixture):
        self.engraved_path = tmp_path / "engraved.3mf"
        self.font_path = tmp_path / "font.ttf"
        write_font(self.font_path, letters={"H": H_AS_ONE_BLOCK})
        self.mocker = mocker

    def _engrave(self, text: str, *, project_path: Path) -> None:
        command_line = [MODULE, str(project_path), str(self.engraved_path), text, "--font", str(self.font_path)]
        _ = self.mocker.patch.object(sys, "argv", command_line)
        _ = runpy.run_module(MODULE, run_name="__main__")

    def _material_removed_from(self, project_path: Path) -> manifold3d.Manifold:
        return _material_of(_only_part_in(project_path)) - _material_of(_only_part_in(self.engraved_path))

    def test_Then_part_has_one_negative_part_more(self):
        negative_parts_before = _only_part_in(PAINTED_BOX_PROJECT).negative_parts

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        assert _only_part_in(self.engraved_path).negative_parts == negative_parts_before + 1

    def test_Then_letter_taken_out_of_the_part_as_deep_as_asked(self):
        width_of_letter = LETTER_HEIGHT_WHEN_NONE_GIVEN * WIDTH_OF_H / TOP_OF_A_CAPITAL
        volume_of_letter = width_of_letter * LETTER_HEIGHT_WHEN_NONE_GIVEN * DEPTH_WHEN_NONE_GIVEN

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        assert self._material_removed_from(PAINTED_BOX_PROJECT).volume() == pytest.approx(volume_of_letter)

    def test_Then_letter_in_the_middle_of_the_part(self):
        middle_of_part = _middle_of(_material_of(_only_part_in(PAINTED_BOX_PROJECT)))

        self._engrave("H", project_path=PAINTED_BOX_PROJECT)

        assert _middle_of(self._material_removed_from(PAINTED_BOX_PROJECT)) == pytest.approx(middle_of_part)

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
        write_font(self.font_path, letters={"O": LetterDrawn([square], advance=TOP_OF_A_CAPITAL, rounded=True)})
        volume_of_square = LETTER_HEIGHT_WHEN_NONE_GIVEN**2 * DEPTH_WHEN_NONE_GIVEN

        self._engrave("O", project_path=PAINTED_BOX_PROJECT)

        volume_of_letter = self._material_removed_from(PAINTED_BOX_PROJECT).volume()

        assert volume_of_letter / volume_of_square == pytest.approx(
            SHARE_OF_A_SQUARE_LEFT_BY_ROUNDING_ITS_CORNERS, abs=0.01
        )

    def test_Given_jointed_part__Then_its_joints_stay_cut(self):
        before = _only_part_in(JOINTED_BAR_PROJECT)

        self._engrave("H", project_path=JOINTED_BAR_PROJECT)

        after = _only_part_in(self.engraved_path)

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
