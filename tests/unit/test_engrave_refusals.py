import copy
import re
import uuid
from xml.etree import ElementTree as ET

import pytest
import trimesh

from bambu_prints import model_as_printed
from tests.unit.engraving import DEPTH_WHEN_NONE_GIVEN
from tests.unit.engraving import FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP
from tests.unit.engraving import LETTER_HEIGHT_WHEN_NONE_GIVEN
from tests.unit.engraving import WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN
from tests.unit.engraving import RunsEngrave
from tests.unit.engraving import material_of
from tests.unit.engraving import only_part_in
from tests.unit.engraving import sizes_of
from tests.unit.font_fixtures import H_AS_ONE_BLOCK
from tests.unit.font_fixtures import X_AS_ONE_BLOCK
from tests.unit.font_fixtures import write_font
from tests.unit.project_fixtures import FILAMENTS_FILE
from tests.unit.project_fixtures import JOINTED_BAR_PROJECT
from tests.unit.project_fixtures import PAINTED_BOX_PROJECT
from tests.unit.project_fixtures import PLATE_FILE
from tests.unit.project_fixtures import SETTINGS_FILE
from tests.unit.project_fixtures import TWO_BOXES_PROJECT
from tests.unit.project_fixtures import box_with_a_triangle_missing_from_its_skin
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import write_jointed_bar_project_with_other_meshes
from tests.unit.project_fixtures import write_painted_box_project_with_a_bare_mesh_on_its_plate
from tests.unit.project_fixtures import write_project
from tests.unit.project_fixtures import write_two_boxes_project_with_its_tall_box_only_a_modifier
from tests.unit.project_fixtures import xml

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

    def test_Given_no_file_at_the_path_of_the_project__Then_refused_with_the_path(self):
        with pytest.raises(SystemExit, match=re.escape(str(self.project_path))):
            self._engrave("H", project_path=self.project_path)

    def test_Given_a_model_that_is_no_project__Then_refused_with_its_path(self):
        model_path = self.project_path.with_suffix(".stl")
        _ = trimesh.creation.box(extents=(40, 30, 10)).export(model_path)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            self._engrave("H", project_path=model_path)

    def test_Given_project_without_its_print_settings__Then_refused_with_what_is_missing(self):
        files = files_of(PAINTED_BOX_PROJECT)
        del files[FILAMENTS_FILE]
        write_project(files, path=self.project_path)

        with pytest.raises(SystemExit, match=FILAMENTS_FILE):
            self._engrave("H", project_path=self.project_path)

    def test_Given_project_that_is_sliced_already__Then_refused_as_sliced(self):
        files = files_of(PAINTED_BOX_PROJECT)
        files["Metadata/plate_1.gcode"] = b"G1 X10 Y10"
        write_project(files, path=self.project_path)

        with pytest.raises(SystemExit, match=f"{re.escape(str(self.project_path))} is already sliced"):
            self._engrave("H", project_path=self.project_path)

    def test_When_the_new_file_is_the_project_itself__Then_refused_with_its_path(self):
        write_project(files_of(PAINTED_BOX_PROJECT), path=self.project_path)
        self.project_path.with_name("folder").mkdir()
        self.engraved_path = self.project_path.parent / "folder" / ".." / self.project_path.name

        with pytest.raises(SystemExit, match=f"{re.escape(str(self.engraved_path))} is the project itself"):
            self._engrave("H", project_path=self.project_path)

    def test_Given_several_parts__When_none_is_named__Then_refused_with_their_names(self):
        names = [part.name for part in model_as_printed.read_parts(str(TWO_BOXES_PROJECT))]

        with pytest.raises(SystemExit, match=re.escape(", ".join(names))):
            self._engrave("H", project_path=TWO_BOXES_PROJECT)

    def test_When_the_part_named_is_not_in_the_project__Then_refused_with_the_name_and_those_there_are(self):
        unknown = str(uuid.uuid4())
        names = ", ".join(part.name for part in model_as_printed.read_parts(str(TWO_BOXES_PROJECT)))

        with pytest.raises(SystemExit, match=f"{unknown}.*{re.escape(names)}"):
            self._engrave("H", "--part", unknown, project_path=TWO_BOXES_PROJECT)

    def test_Given_two_parts_of_one_name__When_it_is_given__Then_refused_as_not_telling_which(self):
        name_of_both = str(uuid.uuid4())
        files = files_of(TWO_BOXES_PROJECT)
        settings = xml(files[SETTINGS_FILE])
        first, second, _ = settings.iterfind("object/metadata[@key='name']")
        first.set("value", name_of_both)
        second.set("value", name_of_both)
        files[SETTINGS_FILE] = ET.tostring(settings)
        write_project(files, path=self.project_path)

        with pytest.raises(SystemExit, match=f"parts are called {name_of_both}"):
            self._engrave("H", "--part", name_of_both, project_path=self.project_path)

    def test_Given_object_that_is_on_the_plate_twice__Then_refused_by_its_name(self):
        files = files_of(PAINTED_BOX_PROJECT)
        plate = xml(files[PLATE_FILE])
        [build] = plate.iterfind("{*}build")
        [item] = build
        build.append(copy.deepcopy(item))
        files[PLATE_FILE] = ET.tostring(plate)
        write_project(files, path=self.project_path)
        name = only_part_in(PAINTED_BOX_PROJECT).name

        with pytest.raises(SystemExit, match=f"{re.escape(name)} is on the plate more than once"):
            self._engrave("H", project_path=self.project_path)

    def test_Given_part_that_starts_below_the_plate__When_its_underside_is_to_be_engraved__Then_refused(self):
        _, _, lowest_point, _, _, _ = material_of(only_part_in(JOINTED_BAR_PROJECT)).bounding_box()

        with pytest.raises(SystemExit, match=rf"{-lowest_point:.1f} mm below the plate"):
            self._engrave("H", project_path=JOINTED_BAR_PROJECT, side="bottom")

    def test_Given_bare_mesh_on_the_plate__Then_refused_with_the_path_of_the_project(self):
        write_painted_box_project_with_a_bare_mesh_on_its_plate(self.project_path)

        with pytest.raises(SystemExit, match=rf"{re.escape(str(self.project_path))} .*bare mesh"):
            self._engrave("H", project_path=self.project_path)

    def test_Given_part_that_holds_nothing_printable__When_it_is_named__Then_refused_by_its_name(self):
        write_two_boxes_project_with_its_tall_box_only_a_modifier(self.project_path)
        *_, tall_box = [part.name for part in model_as_printed.read_parts(str(self.project_path))]

        with pytest.raises(SystemExit, match=f"{re.escape(tall_box)} holds nothing"):
            self._engrave("H", "--part", tall_box, project_path=self.project_path)

    def test_When_the_piece_named_is_more_than_there_are__Then_refused_with_how_many_there_are(self):
        pieces = len(only_part_in(JOINTED_BAR_PROJECT).pieces)

        with pytest.raises(SystemExit, match=f"no piece {pieces + 1}.* 1 to {pieces}"):
            self._engrave("H", "--piece", str(pieces + 1), project_path=JOINTED_BAR_PROJECT)

    def test_When_pieces_are_counted_from_zero__Then_refused(self):
        with pytest.raises(SystemExit, match="no piece 0"):
            self._engrave("H", "--piece", "0", project_path=JOINTED_BAR_PROJECT)

    def test_When_no_letter_lies_over_the_piece_that_the_place_is_measured_from__Then_refused_with_its_number(self):
        onto_the_other_piece = 2 * FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP

        with pytest.raises(SystemExit, match="beside piece 1"):
            self._engrave("H", f"--at={onto_the_other_piece},0", project_path=JOINTED_BAR_PROJECT)

    def test_Given_font_that_holds_several_weights__Then_refused_with_its_path(self):
        write_font(self.font_path, letters={"H": H_AS_ONE_BLOCK}, holds_several_weights=True)

        with pytest.raises(SystemExit, match=f"{re.escape(str(self.font_path))} holds several weights"):
            self._engrave("H", project_path=PAINTED_BOX_PROJECT)

    def test_When_text_is_only_spaces__Then_refused_as_having_no_letters(self):
        with pytest.raises(SystemExit, match="no letters"):
            self._engrave("  ", project_path=PAINTED_BOX_PROJECT)

    def test_Given_part_with_a_hole_in_its_skin__Then_refused_by_its_name(self):
        write_jointed_bar_project_with_other_meshes(
            bar=box_with_a_triangle_missing_from_its_skin((60, 40, 4)),
            slab=trimesh.creation.box(extents=(1, 1, 1)),
            path=self.project_path,
            kind_of_slab="modifier_part",
        )
        name = only_part_in(self.project_path).name

        with pytest.raises(SystemExit, match=f"{name} has a hole in its skin"):
            self._engrave("H", project_path=self.project_path)

    def test_When_the_depth_asked_for_is_nothing__Then_refused(self):
        with pytest.raises(SystemExit, match=f"^{EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE}$"):
            self._engrave("H", "--depth", "0", project_path=PAINTED_BOX_PROJECT)

    def test_When_the_letter_height_asked_for_is_below_zero__Then_refused(self):
        with pytest.raises(SystemExit, match=f"^{EXIT_STATUS_OF_A_REFUSED_COMMAND_LINE}$"):
            self._engrave("H", "--letter-height", "-6", project_path=PAINTED_BOX_PROJECT)
