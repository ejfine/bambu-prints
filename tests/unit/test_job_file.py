import hashlib
import json
import random
import re
import uuid
import zipfile
from pathlib import Path

import pytest
import trimesh

from tests.unit.project_fixtures import COLORS_IN_FILAMENTS_FILE
from tests.unit.project_fixtures import PLATE_FILE
from tests.unit.project_fixtures import SETTINGS_FILE
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import write_project
from tests.unit.slicer_stand_in import ERROR_OF_A_RUN_THAT_WORKED
from tests.unit.slicer_stand_in import EXIT_STATUS_FOR_AN_EMPTY_LIST_OF_COLORS
from tests.unit.slicer_stand_in import P2S_MACHINE_PRESET
from tests.unit.slicer_stand_in import PLATE_WHEN_NONE_GIVEN
from tests.unit.slicer_stand_in import PROJECT_SETTINGS_FILE
from tests.unit.slicer_stand_in import SECONDS_PER_MINUTE
from tests.unit.slicer_stand_in import PartGiven
from tests.unit.slicer_stand_in import PlateReported
from tests.unit.slicer_stand_in import WithSlicerStoodIn
from tests.unit.slicer_stand_in import colors_that_differ
from tests.unit.slicer_stand_in import filament_used
from tests.unit.slicer_stand_in import plate_sliced
from tests.unit.slicer_stand_in import write_3mf_of_a_box

# What the slicer has to be told to slice a project and change nothing about it: where to leave its files, to slice
# every plate, and to export what it sliced.
OPTIONS_THAT_LEAVE_A_PROJECT_AS_IT_IS = {"outputdir", "slice", "export-3mf"}


class TestWhenPartsRun(WithSlicerStoodIn):
    def test_Given_slicer_reports_a_plate_seconds_short_of_whole_minutes__Then_plate_listed_to_the_nearest_minute(self):
        minutes = random.randint(1, 600)
        under_half_a_minute = random.uniform(1, SECONDS_PER_MINUTE / 2 - 1)
        self._slicer_will_report(plate_sliced(total_predication=minutes * SECONDS_PER_MINUTE - under_half_a_minute))

        plates = self._parts_run(self._stl_part())

        assert plates[0]["minutes"] == minutes

    def test_Given_slicer_reports_a_plate_seconds_over_whole_minutes__Then_plate_listed_to_the_nearest_minute(self):
        minutes = random.randint(1, 600)
        under_half_a_minute = random.uniform(1, SECONDS_PER_MINUTE / 2 - 1)
        self._slicer_will_report(plate_sliced(total_predication=minutes * SECONDS_PER_MINUTE + under_half_a_minute))

        plates = self._parts_run(self._stl_part())

        assert plates[0]["minutes"] == minutes

    def test_Then_nothing_is_left_where_the_slicer_left_its_files_or_where_the_script_was_run_from(self):
        plates = self._parts_run(self._stl_part())

        assert len(plates) == 1  # so the slicer left its result somewhere, and the script read it there
        folders_slicer_left_files_in = self._folders_slicer_left_files_in()

        assert [folder for folder in folders_slicer_left_files_in if folder.exists()] == []
        assert list(self.folder_run_from.iterdir()) == []

    def test_Given_slicer_reports_a_plate_that_used_two_filaments__Then_plate_listed_with_the_grams_of_each_in_total_and_wasted(
        self,
    ):
        first, second = filament_used(1), filament_used(2)
        first_wasted = first["total_used_g"] - first["main_used_g"]
        second_wasted = second["total_used_g"] - second["main_used_g"]
        self._slicer_will_report(plate_sliced(filaments=[first, second]))

        plates = self._parts_run(self._stl_part(), self._stl_part())

        grams_by_filament = {used["filament"]: used["grams"] for used in plates[0]["filaments"]}

        assert grams_by_filament == {1: round(first["total_used_g"], 2), 2: round(second["total_used_g"], 2)}
        assert plates[0]["grams"] == round(first["total_used_g"] + second["total_used_g"], 2)
        assert plates[0]["waste_grams"] == round(first_wasted + second_wasted, 2)

    def test_Given_slicer_reports_two_plates__Then_each_listed_under_its_number_with_its_own_filament_changes_and_warning(
        self,
    ):
        first_changes, second_changes = random.sample(range(200), k=2)
        first_warning, second_warning = str(uuid.uuid4()), str(uuid.uuid4())
        self._slicer_will_report(
            plate_sliced(id=1, filament_change_times=first_changes, warning_message=first_warning),
            plate_sliced(id=2, filament_change_times=second_changes, warning_message=second_warning),
        )

        plates = self._parts_run(self._stl_part())

        assert [plate["plate"] for plate in plates] == [1, 2]
        assert [plate["filament_changes"] for plate in plates] == [first_changes, second_changes]
        assert [plate["warning"] for plate in plates] == [first_warning, second_warning]

    def test_Then_plate_listed_with_the_printer_that_the_preset_of_the_P2S_with_its_0_4_mm_nozzle_names(self):
        plates = self._parts_run(self._stl_part())

        assert plates[0]["printer"] == self.printer_name

    @pytest.mark.parametrize(
        "print_sequence",
        [
            pytest.param("by layer", id="every-part-built-up-together"),
            pytest.param("by object", id="one-part-after-the-other"),
        ],
    )
    def test_Given_process_preset_that_prints_in_a_sequence__Then_plate_listed_with_that_sequence(
        self, print_sequence: str
    ):
        self._process_preset_holds(print_sequence=print_sequence)

        plates = self._parts_run(self._stl_part())

        assert plates[0]["print_sequence"] == print_sequence

    def test_When_printing_by_object_asked_for__Then_plate_listed_as_printed_by_object(self):
        plates = self._parts_run(self._stl_part(), options=["--by-object"])

        assert plates[0]["print_sequence"] == "by object"

    def test_When_two_parts_given_different_colors__Then_filaments_listed_in_the_order_given_each_with_its_color(self):
        first_color, second_color = colors_that_differ(2)
        self._slicer_will_report(plate_sliced(filaments=[filament_used(1), filament_used(2)]))

        plates = self._parts_run(self._stl_part(first_color), self._stl_part(second_color))

        colors_by_filament = {used["filament"]: used["color"] for used in plates[0]["filaments"]}

        assert colors_by_filament == {1: first_color, 2: second_color}

    def test_Given_slicing_fails__Then_exits_with_the_slicers_exit_status_its_error_and_all_it_wrote(self):
        exit_status = random.randint(1, 255)
        error, written_as_output, written_as_errors = (str(uuid.uuid4()) for _ in range(3))
        self._slicing_will_fail(
            exit_status=exit_status,
            error=error,
            written_as_output=written_as_output,
            written_as_errors=written_as_errors,
        )

        with pytest.raises(SystemExit) as exit_info:  # noqa: PT011 # the message is checked below, part by part
            _ = self._parts_run(self._stl_part())

        message = str(exit_info.value.code)

        assert re.search(rf"\b{exit_status}\b", message) is not None
        assert error in message
        assert written_as_output in message
        assert written_as_errors in message

    def test_Given_slicer_ends_slicing_without_leaving_a_result__Then_exits_with_its_exit_status_and_all_it_wrote_and_not_with_the_result_of_the_run_before(
        self,
    ):
        exit_status = random.randint(1, 255)
        written_as_output, written_as_errors = str(uuid.uuid4()), str(uuid.uuid4())
        self._slicing_will_fail(
            exit_status=exit_status,
            error=None,
            written_as_output=written_as_output,
            written_as_errors=written_as_errors,
        )

        with pytest.raises(SystemExit) as exit_info:  # noqa: PT011 # the message is checked below, part by part
            _ = self._parts_run(self._stl_part())

        message = str(exit_info.value.code)

        assert re.search(rf"\b{exit_status}\b", message) is not None
        assert written_as_output in message
        assert written_as_errors in message
        assert ERROR_OF_A_RUN_THAT_WORKED not in message

    def test_Given_slicer_leaves_no_result_although_it_ends_with_status_0__Then_exits_with_all_it_wrote(self):
        written_as_output, written_as_errors = str(uuid.uuid4()), str(uuid.uuid4())
        self._slicing_will_fail(
            exit_status=0, error=None, written_as_output=written_as_output, written_as_errors=written_as_errors
        )

        with pytest.raises(SystemExit, match=written_as_output) as exit_info:
            _ = self._parts_run(self._stl_part())

        assert written_as_errors in str(exit_info.value.code)

    def test_Given_slicer_names_an_error_although_it_ends_with_status_0__Then_exits_with_that_error(self):
        error = str(uuid.uuid4())
        self._slicer_will_report(plate_sliced(), error=error)

        with pytest.raises(SystemExit, match=error):
            _ = self._parts_run(self._stl_part())

    def test_Given_slicer_writes_something_that_is_not_utf_8_on_a_run_that_worked__Then_plate_listed(self):
        self._slicer_will_report(plate_sliced(id=1), bytes_written_first=b"\xff")  # a byte that UTF-8 never uses

        plates = self._parts_run(self._stl_part())

        assert [plate["plate"] for plate in plates] == [1]

    def test_Then_slicer_asked_to_arrange_the_parts_when_it_lays_them_out_and_not_when_it_slices_them(self):
        _ = self._parts_run(self._stl_part(), self._stl_part())

        laying_out, slicing = self._slicer_calls()

        assert laying_out.options["arrange"] == "1"
        assert "slice" in slicing.options
        assert "arrange" not in slicing.options

    @pytest.mark.parametrize(
        "wrong_form",
        [
            pytest.param("{}", id="without-the-number-sign"),
            pytest.param("#{:.5}", id="a-digit-short"),
            pytest.param("#{}0", id="a-digit-long"),
            pytest.param("#{:.5}G", id="with-a-letter-that-is-no-hexadecimal-digit"),
        ],
    )
    def test_When_a_part_given_a_color_not_written_as_a_number_sign_and_six_hexadecimal_digits__Then_refused_by_that_color_and_slicer_never_run(
        self, wrong_form: str
    ):
        [color] = colors_that_differ(1)
        wrong_color = wrong_form.format(color.removeprefix("#"))

        with pytest.raises(SystemExit, match=re.escape(wrong_color)):
            _ = self._parts_run(self._stl_part(wrong_color))

        assert self._slicer_calls() == []

    def test_When_there_is_no_file_at_the_path_of_a_3mf_part__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_When_there_is_no_file_at_the_path_of_an_stl_part__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.stl"
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_When_a_folder_given_as_a_part__Then_refused_by_name_and_slicer_never_run(self):
        folder = self.folder / str(uuid.uuid4())
        folder.mkdir()
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(folder))):
            _ = self._parts_run(PartGiven(folder, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_that_is_not_a_zip_archive__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _ = model_path.write_text(str(uuid.uuid4()))
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_that_is_an_archive_without_a_model__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_project({str(uuid.uuid4()): uuid.uuid4().bytes}, path=model_path)
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_whose_model_breaks_off_inside_a_tag__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_project({PLATE_FILE: b"<model"}, path=model_path)
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_whose_compressed_model_is_damaged__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        with zipfile.ZipFile(model_path, "w", zipfile.ZIP_DEFLATED) as model_file:
            model_file.writestr(PLATE_FILE, str(uuid.uuid4()))
        archive = bytearray(model_path.read_bytes())
        # the compressed data starts right behind the file's name, and no compressed data can start with these bits
        archive[archive.index(PLATE_FILE.encode()) + len(PLATE_FILE)] = 0b111
        _ = model_path.write_bytes(archive)
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_part_whose_name_has_no_ending_to_tell_its_kind_by__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / str(uuid.uuid4())
        _ = model_path.write_text(str(uuid.uuid4()))
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_part_that_is_a_step_file__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.step"
        _ = model_path.write_text(str(uuid.uuid4()))
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_that_holds_no_more_than_a_flat_triangle__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        scene = trimesh.Scene()
        _ = scene.add_geometry(trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0]], faces=[[0, 1, 2]]))
        _ = scene.export(model_path)
        [color] = colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_slicer_has_no_room_for_the_second_of_two_parts__Then_refused_by_that_position_and_the_path_given_and_the_first_not_named_and_nothing_sliced_and_no_advice_to_print_by_layer(
        self,
    ):
        with_room, without_room = self._stl_part(), self._stl_part()
        self._slicer_will_report(plate_sliced(), positions_without_room=[2])

        with pytest.raises(SystemExit, match=rf"\b2\b.*{re.escape(str(without_room.model_path))}") as exit_info:
            _ = self._parts_run(with_room, without_room)

        message = str(exit_info.value.code)
        runs_that_sliced = [call for call in self._slicer_calls() if "slice" in call.options]

        assert with_room.model_path.stem not in message
        assert runs_that_sliced == []
        assert "by layer" not in message  # which is how they were to be printed already

    def test_Given_slicer_has_no_room_for_the_first_of_two_parts__When_printing_by_object_asked_for__Then_refused_by_that_position_and_the_path_given_with_advice_to_print_by_layer(
        self,
    ):
        without_room, with_room = self._stl_part(), self._stl_part()
        self._slicer_will_report(plate_sliced(), positions_without_room=[1])

        with pytest.raises(SystemExit, match=rf"\b1\b.*{re.escape(str(without_room.model_path))}") as exit_info:
            _ = self._parts_run(without_room, with_room, options=["--by-object"])

        assert "by layer" in str(exit_info.value.code)

    def test_Given_slicer_has_no_room_for_a_3mf_part__Then_refused_by_the_path_given(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_3mf_of_a_box(random.sample(range(1, 100), k=3), path=model_path)
        [color] = colors_that_differ(1)
        self._slicer_will_report(plate_sliced(), positions_without_room=[1])

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

    def test_Given_slicer_has_no_room_for_a_part_with_a_tab_in_its_file_name__Then_refused_by_the_name_read_from_the_slicers_project(
        self,
    ):
        # the slicer writes the tab into its project as it is, where reading XML makes a space of it
        first_word, second_word = str(uuid.uuid4()), str(uuid.uuid4())
        model_path = self.folder / f"{first_word}\t{second_word}.stl"
        _ = model_path.write_bytes(uuid.uuid4().bytes)
        [color] = colors_that_differ(1)
        self._slicer_will_report(plate_sliced(), positions_without_room=[1])

        with pytest.raises(SystemExit, match=rf"{first_word} {second_word}\.stl"):
            _ = self._parts_run(PartGiven(model_path, color))

    def test_Given_slicer_has_no_room_for_the_first_and_the_last_of_three_parts__Then_refused_by_the_positions_and_the_paths_of_both(
        self,
    ):
        first, second, last = self._stl_part(), self._stl_part(), self._stl_part()
        self._slicer_will_report(plate_sliced(), positions_without_room=[1, 3])
        both_named = rf"\b1\b.*{re.escape(str(first.model_path))}\n.*\b3\b.*{re.escape(str(last.model_path))}"

        with pytest.raises(SystemExit, match=both_named):
            _ = self._parts_run(first, second, last)

    def test_Given_slicer_has_no_room_for_two_parts_that_are_files_of_one_name_in_two_folders__Then_refused_by_the_positions_and_the_paths_of_both(
        self,
    ):
        first, second = self._stl_parts_of_one_name(2)
        self._slicer_will_report(plate_sliced(), positions_without_room=[1, 2])
        both_named = rf"\b1\b.*{re.escape(str(first.model_path))}\n.*\b2\b.*{re.escape(str(second.model_path))}"

        with pytest.raises(SystemExit, match=both_named):
            _ = self._parts_run(first, second)

    def test_Given_slicer_has_no_room_for_two_of_three_parts_that_are_files_of_one_name__Then_refused_by_no_more_than_how_many_and_that_name(
        self,
    ):
        parts = self._stl_parts_of_one_name(3)
        self._slicer_will_report(plate_sliced(), positions_without_room=[1, 3])
        how_many_and_the_name = rf":\n2 of the 3 .*{re.escape(parts[0].model_path.stem)}$"

        with pytest.raises(SystemExit, match=how_many_and_the_name):
            _ = self._parts_run(*parts)


class TestWhenProjectRun(WithSlicerStoodIn):
    def _project_made_for(
        self, printer: str, *, print_sequence: str = "by layer", colors: list[str] | None = None
    ) -> Path:
        # with no more in it than the settings that the stand-in and the script read from a project
        if colors is None:
            colors = colors_that_differ(1)
        settings = {"printer_settings_id": printer, "print_sequence": print_sequence, COLORS_IN_FILAMENTS_FILE: colors}
        project_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_project({PROJECT_SETTINGS_FILE: json.dumps(settings).encode()}, path=project_path)
        return project_path

    def _project_run(self, project_path: Path, *options: str) -> list[PlateReported]:
        return self._run("project", str(project_path), *options)

    def test_Given_project_made_for_another_printer__Then_that_very_file_sliced_with_nothing_about_it_changed_and_its_plate_listed_with_that_printer(
        self,
    ):
        printer = str(uuid.uuid4())
        project_path = self._project_made_for(printer)

        plates = self._project_run(project_path)

        [slicing] = self._slicer_calls()

        assert slicing.fingerprint == hashlib.sha256(project_path.read_bytes()).hexdigest()
        assert set(slicing.options) == OPTIONS_THAT_LEAVE_A_PROJECT_AS_IT_IS
        assert plates[0]["printer"] == printer

    def test_Given_project_that_prints_by_object__Then_its_plate_listed_as_printed_by_object(self):
        project_path = self._project_made_for(str(uuid.uuid4()), print_sequence="by object")

        plates = self._project_run(project_path)

        assert plates[0]["print_sequence"] == "by object"

    def test_Given_project_that_prints_by_layer_with_a_second_plate_that_prints_by_object__Then_each_plate_listed_with_its_own_sequence(
        self,
    ):
        project_path = self._project_made_for(str(uuid.uuid4()), print_sequence="by layer")
        plates_described = (
            '<config><plate><metadata key="plater_id" value="1"/></plate><plate><metadata key="plater_id" value="2"/>'
            '<metadata key="print_sequence" value="by object"/></plate></config>'
        )
        write_project(
            files_of(project_path) | {SETTINGS_FILE: plates_described.encode()},
            path=project_path,
        )
        self._slicer_will_report(plate_sliced(id=1), plate_sliced(id=2))

        plates = self._project_run(project_path)

        sequences_by_plate = {plate["plate"]: plate["print_sequence"] for plate in plates}

        assert sequences_by_plate == {1: "by layer", 2: "by object"}

    def test_Given_file_without_its_project_settings__Then_refused_by_name_with_advice_to_save_it_again_and_the_slicer_never_run(
        self,
    ):
        # what files written by other tools hold: a model and what Bambu Studio shows of it, here both left empty
        project_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_project({PLATE_FILE: b"", SETTINGS_FILE: b""}, path=project_path)

        with pytest.raises(SystemExit, match=re.escape(str(project_path))) as exit_info:
            _ = self._project_run(project_path)

        assert self._slicer_calls() == []
        assert "save it again" in str(exit_info.value.code)

    def test_Given_3mf_file_that_holds_a_model_and_nothing_of_Bambu_Studio__Then_refused_by_name_with_advice_to_give_it_as_a_part(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_3mf_of_a_box(random.sample(range(1, 100), k=3), path=model_path)

        with pytest.raises(SystemExit, match=rf"{re.escape(str(model_path))}.*\bparts --part\b"):
            _ = self._project_run(model_path)

    def test_Given_file_that_is_not_a_zip_archive__Then_refused_by_name_and_the_slicer_never_run(self):
        project_path = self.folder / f"{uuid.uuid4()}.3mf"
        _ = project_path.write_text(str(uuid.uuid4()))

        with pytest.raises(SystemExit, match=re.escape(str(project_path))):
            _ = self._project_run(project_path)

        assert self._slicer_calls() == []

    def test_When_there_is_no_file_at_the_path_given__Then_refused_by_name_and_the_slicer_never_run(self):
        project_path = self.folder / f"{uuid.uuid4()}.3mf"

        with pytest.raises(SystemExit, match=re.escape(str(project_path))):
            _ = self._project_run(project_path)

        assert self._slicer_calls() == []

    def test_When_a_folder_given__Then_refused_by_name_and_the_slicer_never_run(self):
        folder = self.folder / str(uuid.uuid4())
        folder.mkdir()

        with pytest.raises(SystemExit, match=re.escape(str(folder))):
            _ = self._project_run(folder)

        assert self._slicer_calls() == []

    def test_When_the_very_plate_that_a_switch_takes_by_itself_is_named_without_asking_for_the_switch__Then_refused_by_that_plate_and_slicer_never_run(
        self,
    ):
        project_path = self._project_made_for(str(uuid.uuid4()))

        with pytest.raises(SystemExit, match=re.escape(PLATE_WHEN_NONE_GIVEN)):
            _ = self._project_run(project_path, "--plate", PLATE_WHEN_NONE_GIVEN)

        assert self._slicer_calls() == []

    def test_Given_project_made_for_another_printer__When_switch_to_the_P2S_asked_for__Then_plate_listed_with_the_P2S_and_slicer_asked_to_use_the_plate_for_when_none_is_named(
        self,
    ):
        project_path = self._project_made_for(str(uuid.uuid4()))

        plates = self._project_run(project_path, "--switch-to-p2s")

        [slicing] = self._slicer_calls()

        assert plates[0]["printer"] == self.printer_name
        assert slicing.options.get("curr-bed-type") == PLATE_WHEN_NONE_GIVEN

    def test_Given_project_made_for_another_printer__When_switch_to_the_P2S_asked_for_with_a_plate_named__Then_slicer_asked_to_use_that_plate(
        self,
    ):
        plate = f"{uuid.uuid4()} plate"  # in two words, as the real names of plates are
        project_path = self._project_made_for(str(uuid.uuid4()))

        _ = self._project_run(project_path, "--switch-to-p2s", "--plate", plate)

        [slicing] = self._slicer_calls()

        assert slicing.options["curr-bed-type"] == plate

    def test_Given_project_of_several_colors_made_for_another_printer__When_switch_to_the_P2S_asked_for__Then_slicer_given_those_colors_in_their_order(
        self,
    ):
        colors = colors_that_differ(3)
        project_path = self._project_made_for(str(uuid.uuid4()), colors=colors)

        _ = self._project_run(project_path, "--switch-to-p2s")

        [slicing] = self._slicer_calls()

        assert slicing.options.get("filament-colour") == ";".join(colors)  # spellchecker:disable-line

    def test_Given_project_without_a_list_of_colors_made_for_another_printer__When_switch_to_the_P2S_asked_for__Then_sliced_without_giving_the_slicer_any_colors(
        self,
    ):
        project_path = self._project_made_for(str(uuid.uuid4()))
        settings = json.loads(files_of(project_path)[PROJECT_SETTINGS_FILE])
        del settings[COLORS_IN_FILAMENTS_FILE]
        write_project({PROJECT_SETTINGS_FILE: json.dumps(settings).encode()}, path=project_path)

        _ = self._project_run(project_path, "--switch-to-p2s")

        [slicing] = self._slicer_calls()

        assert "filament-colour" not in slicing.options  # spellchecker:disable-line

    def test_Given_project_with_an_empty_list_of_colors_made_for_another_printer__When_switch_to_the_P2S_asked_for__Then_exits_with_the_slicers_refusal_of_such_a_list(
        self,
    ):
        project_path = self._project_made_for(str(uuid.uuid4()), colors=[])

        with pytest.raises(SystemExit, match=rf"exit status {EXIT_STATUS_FOR_AN_EMPTY_LIST_OF_COLORS}\b"):
            _ = self._project_run(project_path, "--switch-to-p2s")

    def test_Given_project_made_for_the_P2S__When_switch_to_the_P2S_asked_for__Then_sliced_with_nothing_about_it_changed(
        self,
    ):
        name_of_p2s = Path(P2S_MACHINE_PRESET).stem  # a project names its printer as Bambu Studio names the preset
        self._install_preset(P2S_MACHINE_PRESET, type="machine", name=name_of_p2s)
        project_path = self._project_made_for(name_of_p2s)

        _ = self._project_run(project_path, "--switch-to-p2s")

        [slicing] = self._slicer_calls()

        assert set(slicing.options) == OPTIONS_THAT_LEAVE_A_PROJECT_AS_IT_IS

    def test_Given_project_made_for_the_P2S__When_switch_to_the_P2S_asked_for_with_a_plate_named__Then_refused_by_the_project_and_that_plate(
        self,
    ):
        plate = f"{uuid.uuid4()} plate"  # in two words, as the real names of plates are
        name_of_p2s = Path(P2S_MACHINE_PRESET).stem  # a project names its printer as Bambu Studio names the preset
        project_path = self._project_made_for(name_of_p2s)

        with pytest.raises(SystemExit, match=rf"{re.escape(str(project_path))}.*{re.escape(plate)}"):
            _ = self._project_run(project_path, "--switch-to-p2s", "--plate", plate)

    # the stand-in does nothing about these options, so what it was asked is all that can be seen here
    @pytest.mark.parametrize(
        "option",
        [
            pytest.param("uptodate", id="bring-the-presets-up-to-date"),
            pytest.param("switch-process", id="switch-the-process-with-the-printer"),
            pytest.param("estimate-mode", id="estimate-with-the-filaments-of-the-printer"),
        ],
    )
    def test_Given_project_made_for_another_printer__When_switch_to_the_P2S_asked_for__Then_slicer_asked_to(
        self, option: str
    ):
        project_path = self._project_made_for(str(uuid.uuid4()))

        _ = self._project_run(project_path, "--switch-to-p2s")

        [slicing] = self._slicer_calls()

        assert option in slicing.options
