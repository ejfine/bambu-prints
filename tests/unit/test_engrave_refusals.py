import re

import pytest
import trimesh

from tests.unit.engraving import DEPTH_WHEN_NONE_GIVEN
from tests.unit.engraving import FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP
from tests.unit.engraving import LETTER_HEIGHT_WHEN_NONE_GIVEN
from tests.unit.engraving import WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN
from tests.unit.engraving import RunsEngrave
from tests.unit.engraving import material_of
from tests.unit.engraving import only_part_in
from tests.unit.engraving import sizes_of
from tests.unit.font_fixtures import X_AS_ONE_BLOCK
from tests.unit.font_fixtures import write_font
from tests.unit.project_fixtures import JOINTED_BAR_PROJECT
from tests.unit.project_fixtures import PAINTED_BOX_PROJECT
from tests.unit.project_fixtures import write_jointed_bar_project_with_other_meshes

EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE = 2  # what Python's argument parser ends a run with when it refuses the arguments
ONE_PRINTED_LINE = 0.4  # millimeters, the width of the printer's nozzle; a wall needs two lines to hold
ONE_PRINT_LAYER = 0.2  # millimeters; a floor needs two layers to hold


class TestWhenTextCannotBeEngraved(RunsEngrave):
    def test_When_side_is_neither_top_nor_bottom__Then_refused(self):
        with pytest.raises(SystemExit, match=f"^{EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE}$"):
            self._engrave("H", project_path=PAINTED_BOX_PROJECT, side="left")

    def test_When_no_side_named__Then_refused(self):
        with pytest.raises(SystemExit, match=f"^{EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE}$"):
            self._engrave("H", project_path=PAINTED_BOX_PROJECT, side=None)

    def test_When_a_letter_lies_on_the_gap_between_two_pieces__Then_refused_by_name(self):
        place = f"--at={FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP},0"

        with pytest.raises(SystemExit, match=r"letter H in H\b.*\d%"):
            self._engrave("H", place, project_path=JOINTED_BAR_PROJECT)

    def test_When_a_letter_hangs_over_the_edge_of_the_part__Then_refused(self):
        width_of_box, _, _ = sizes_of(material_of(only_part_in(PAINTED_BOX_PROJECT)))

        with pytest.raises(SystemExit, match="letter H"):
            self._engrave("H", f"--at={width_of_box / 2},0", project_path=PAINTED_BOX_PROJECT)

    def test_When_a_letter_leaves_only_a_thin_wall_to_the_edge_of_the_part__Then_refused(self):
        width_of_box, _, _ = sizes_of(material_of(only_part_in(PAINTED_BOX_PROJECT)))
        to_the_edge = (width_of_box - WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN) / 2
        place = f"--at={to_the_edge - ONE_PRINTED_LINE},0"

        with pytest.raises(SystemExit, match="letter H"):
            self._engrave("H", place, project_path=PAINTED_BOX_PROJECT)

    def test_When_a_letter_leaves_only_a_thin_floor_over_a_hollow__Then_refused(self):
        under_the_floor = 2 - DEPTH_WHEN_NONE_GIVEN - ONE_PRINT_LAYER
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(bounds=((-30, -20, -2), (30, 20, 2))),
            slab=trimesh.creation.box(bounds=((-15, -10, -1), (15, 10, under_the_floor))),
            path=self.project_path,
        )

        with pytest.raises(SystemExit, match="letter H"):
            self._engrave("H", project_path=self.project_path)

    def test_When_a_letter_lies_partly_over_a_recess__Then_refused(self):
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(bounds=((-30, -20, -2), (30, 20, 2))),
            slab=trimesh.creation.box(bounds=((0, -10, 1), (15, 10, 3))),
            path=self.project_path,
        )

        with pytest.raises(SystemExit, match="letter H"):
            self._engrave("H", project_path=self.project_path)

    def test_When_a_letter_runs_onto_a_raised_rim__Then_refused(self):
        top_of_letter = LETTER_HEIGHT_WHEN_NONE_GIVEN / 2
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(bounds=((-30, -20, -2), (30, 20, 2))),
            slab=trimesh.creation.box(bounds=((-30, top_of_letter - 0.5, -2), (30, 20, 2.5))),
            path=self.project_path,
            kind_of_slab="normal_part",
        )

        with pytest.raises(SystemExit, match="letter H"):
            self._engrave("H", project_path=self.project_path)

    def test_Given_another_piece_close_over_the_surface__When_a_letter_lies_under_it__Then_refused_with_its_number(
        self,
    ):
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(bounds=((-30, -20, -2), (30, 20, 2))),
            slab=trimesh.creation.box(bounds=((-5, -5, 2.5), (5, 5, 5))),
            path=self.project_path,
            kind_of_slab="normal_part",
        )

        with pytest.raises(SystemExit, match=r"letter H in H.* piece 2"):
            self._engrave("H", project_path=self.project_path)

    def test_Given_surface_uneven_against_the_depth_asked_for__When_engraved__Then_refused_as_too_shallow(self):
        right_edge_of_letter = WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN / 2
        a_hair_higher_under_the_right_edge = trimesh.creation.box(
            bounds=((right_edge_of_letter - 0.1, -20, -2), (30, 20, 2.09))
        )
        write_jointed_bar_project_with_other_meshes(
            bar=trimesh.creation.box(bounds=((-30, -20, -2), (30, 20, 2))),
            slab=a_hair_higher_under_the_right_edge,
            path=self.project_path,
            kind_of_slab="normal_part",
        )

        with pytest.raises(SystemExit, match=r"letter H in H.*78%.*0\.4 mm"):
            self._engrave("H", "--depth", "0.4", project_path=self.project_path)

    def test_When_the_letters_of_a_word_lie_on_two_pieces__Then_refused_with_their_numbers(self):
        place = f"--at={FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP},0"

        with pytest.raises(SystemExit, match=r"word II .* pieces 1 and 2"):
            self._engrave("II", place, project_path=JOINTED_BAR_PROJECT)

    def test_Given_no_file_at_the_path_of_the_font__Then_refused_with_the_path(self):
        self.font_path.unlink()

        with pytest.raises(SystemExit, match=re.escape(str(self.font_path))):
            self._engrave("H", project_path=PAINTED_BOX_PROJECT)

    def test_Given_a_file_that_is_no_font__Then_refused_with_its_path(self):
        _ = self.font_path.write_text("only words")

        with pytest.raises(SystemExit, match=re.escape(str(self.font_path))):
            self._engrave("H", project_path=PAINTED_BOX_PROJECT)

    def test_Given_font_without_some_of_the_letters__Then_refused_with_all_it_lacks(self):
        with pytest.raises(SystemExit, match="E, Y"):
            self._engrave("HEY", project_path=PAINTED_BOX_PROJECT)

    def test_Given_font_without_the_capital_that_the_letter_height_is_measured_on__Then_refused(self):
        write_font(self.font_path, letters={"x": X_AS_ONE_BLOCK})

        with pytest.raises(SystemExit, match=r"no letter for H\b"):
            self._engrave("x", project_path=PAINTED_BOX_PROJECT)
