import runpy
import sys
from pathlib import Path

import manifold3d
import pytest
import trimesh
from pytest_mock import MockerFixture

from bambu_prints import model_as_printed
from tests.unit.font_fixtures import H_AS_ONE_BLOCK
from tests.unit.font_fixtures import I_FAR_FROM_ITS_NEIGHBORS
from tests.unit.font_fixtures import L_AS_TWO_BLOCKS
from tests.unit.font_fixtures import M_TOUCHING_ITS_NEIGHBORS
from tests.unit.font_fixtures import SPACE
from tests.unit.font_fixtures import T_AS_TWO_CROSSING_STROKES
from tests.unit.font_fixtures import TOP_OF_A_CAPITAL
from tests.unit.font_fixtures import WIDTH_OF_H
from tests.unit.font_fixtures import X_AS_ONE_BLOCK
from tests.unit.font_fixtures import write_font
from tests.unit.project_fixtures import write_jointed_bar_project_with_other_meshes

MODULE = "bambu_prints.engrave"
# In millimeters, what the command promises for a text that is given neither.
LETTER_HEIGHT_WHEN_NONE_GIVEN = 6
DEPTH_WHEN_NONE_GIVEN = 0.8
WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN = LETTER_HEIGHT_WHEN_NONE_GIVEN * WIDTH_OF_H / TOP_OF_A_CAPITAL
FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP = 15.1  # millimeters


def only_part_in(project_path: Path) -> model_as_printed.Part:
    [part] = model_as_printed.read_parts(str(project_path))
    return part


def material_of(part: model_as_printed.Part) -> manifold3d.Manifold:
    solids = [model_as_printed.as_manifold(piece.mesh) for piece in part.pieces]
    return manifold3d.Manifold.batch_boolean(solids, manifold3d.OpType.Add)


def middle_of(solid: manifold3d.Manifold) -> tuple[float, float]:
    left, front, _, right, back, _ = solid.bounding_box()
    return (left + right) / 2, (front + back) / 2


def sizes_of(solid: manifold3d.Manifold) -> tuple[float, float, float]:
    left, front, bottom, right, back, top = solid.bounding_box()
    return right - left, back - front, top - bottom


def write_project_of_a_plate_a_hair_higher_right_of_its_middle(path: Path, *, higher_by: float) -> None:
    write_jointed_bar_project_with_other_meshes(
        bar=trimesh.creation.box(bounds=((-30, -20, -2), (30, 20, 2))),
        slab=trimesh.creation.box(bounds=((0, -20, -2), (30, 20, 2 + higher_by))),
        path=path,
        kind_of_slab="normal_part",
    )


class RunsEngrave:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path, mocker: MockerFixture, capsys: pytest.CaptureFixture[str]):
        self.engraved_path = tmp_path / "engraved.3mf"
        self.font_path = tmp_path / "font.ttf"
        letters = {
            " ": SPACE,
            "H": H_AS_ONE_BLOCK,
            "I": I_FAR_FROM_ITS_NEIGHBORS,
            "L": L_AS_TWO_BLOCKS,
            "M": M_TOUCHING_ITS_NEIGHBORS,
            "T": T_AS_TWO_CROSSING_STROKES,
            "x": X_AS_ONE_BLOCK,
        }
        write_font(self.font_path, letters=letters)
        self.project_path = tmp_path / "project.3mf"  # for tests that change one of the fixtures first
        self.mocker = mocker
        self.capsys = capsys

    def _engrave(
        self, text: str, *options: str, project_path: Path, side: str | None = "top", names_a_font: bool = True
    ) -> None:
        command_line = [MODULE, str(project_path), str(self.engraved_path), text, *options]
        if names_a_font:
            command_line += ["--font", str(self.font_path)]
        if side is not None:
            command_line += ["--side", side]
        _ = self.mocker.patch.object(sys, "argv", command_line)
        _ = runpy.run_module(MODULE, run_name="__main__")

    def _material_removed_from(self, project_path: Path) -> manifold3d.Manifold:
        return material_of(only_part_in(project_path)) - material_of(only_part_in(self.engraved_path))
