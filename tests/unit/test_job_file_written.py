import hashlib
import io
import json
import os
import random
import re
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple
from typing import TypedDict

import pytest
import trimesh

from tests.unit.project_fixtures import SETTINGS_FILE
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import xml
from tests.unit.slicer_stand_in import PLATE_WHEN_NONE_GIVEN
from tests.unit.slicer_stand_in import PROJECT_SETTINGS_FILE
from tests.unit.slicer_stand_in import PartGiven
from tests.unit.slicer_stand_in import PlateReported
from tests.unit.slicer_stand_in import WithSlicerStoodIn
from tests.unit.slicer_stand_in import colors_that_differ
from tests.unit.slicer_stand_in import plate_sliced
from tests.unit.slicer_stand_in import write_3mf_of_a_box

# How Bambu Studio writes that a project changed these two settings of its process preset: their names, sorted and
# joined by a semicolon, as the first entry of the project's list of changes.
PRINTING_BY_OBJECT_LISTED_AS_CHANGED = "enable_prime_tower;print_sequence"


# the settings of a project that these tests read, under the slicer's own names
class SettingsOfProject(TypedDict):
    print_sequence: str
    enable_prime_tower: str
    different_settings_to_system: list[str]
    filament_colour: list[str]  # spellchecker:disable-line
    filament_settings_id: list[str]
    curr_bed_type: str


class ObjectInProject(NamedTuple):
    name: str
    filament: int


def _model_given_to_slicer(project_path: Path, *, position: int) -> bytes:
    # the stand-in keeps each model as it was given it, where the real slicer keeps the mesh that it read from it
    return files_of(project_path)[f"Metadata/given_{position}.stl"]


def _mesh_of_stl(content: bytes) -> trimesh.Trimesh:
    mesh = trimesh.load_mesh(io.BytesIO(content), file_type="stl")
    assert isinstance(mesh, trimesh.Trimesh), "the slicer was given something that is not one mesh"
    return mesh


def _size_of(mesh: trimesh.Trimesh) -> list[float]:
    lengths: list[float] = (mesh.vertices.max(axis=0) - mesh.vertices.min(axis=0)).tolist()
    return lengths


def _size_of_stl(content: bytes) -> list[float]:
    return _size_of(_mesh_of_stl(content))


def _saved(picture: str | None) -> Path:
    assert picture is not None, "the script listed no picture for this plate"
    return Path(picture)


def _settings_of(project_path: Path) -> SettingsOfProject:
    settings: SettingsOfProject = json.loads(files_of(project_path)[PROJECT_SETTINGS_FILE])
    return settings


def _objects_of(project_path: Path) -> list[ObjectInProject]:
    # in the order the project describes them in, which for the real slicer too is the order it was given the models in
    objects: list[ObjectInProject] = []
    for described in xml(files_of(project_path)[SETTINGS_FILE]).iterfind("object"):
        [name] = [entry.attrib["value"] for entry in described.iterfind("metadata[@key='name']")]
        [filament] = [entry.attrib["value"] for entry in described.iterfind("metadata[@key='extruder']")]
        objects.append(ObjectInProject(name=name, filament=int(filament)))
    return objects


class TestWhenPartsRunWithJobFileToWrite(WithSlicerStoodIn):
    def _parts_run_to_write_job(self, *parts: PartGiven, options: Sequence[str] = ()) -> list[PlateReported]:
        self.job_folder = self.folder / "jobs"
        self.job_folder.mkdir()
        self.job_path = self.job_folder / f"{uuid.uuid4()}.3mf"
        return self._parts_run(*parts, options=["--write", str(self.job_path), *options])

    def test_Then_file_written_there_holds_all_that_the_slicer_exported_and_is_the_very_file_it_sliced(self):
        _ = self._parts_run_to_write_job(self._stl_part())

        assert self.job_path.is_file()
        laying_out, slicing = self._slicer_calls()
        assert laying_out.exported is not None
        # the settings are what the script changes, which other tests read
        files_exported = {
            name: bytes.fromhex(content)
            for name, content in laying_out.exported.items()
            if name != PROJECT_SETTINGS_FILE
        }
        files_written = files_of(self.job_path)
        del files_written[PROJECT_SETTINGS_FILE]

        assert files_written == files_exported
        assert slicing.fingerprint == hashlib.sha256(self.job_path.read_bytes()).hexdigest()

    def test_When_printing_by_object_asked_for__Then_job_file_prints_by_object_with_the_prime_tower_off_and_lists_both_as_changed_and_nothing_for_filament_and_printer(
        self,
    ):
        _ = self._parts_run_to_write_job(self._stl_part(), options=["--by-object"])

        settings = _settings_of(self.job_path)
        [changes_of_process, *changes_of_filament_and_printer] = settings["different_settings_to_system"]

        assert settings["print_sequence"] == "by object"
        assert settings["enable_prime_tower"] == "0"
        assert changes_of_process == PRINTING_BY_OBJECT_LISTED_AS_CHANGED
        assert changes_of_filament_and_printer == ["", ""]

    def test_When_two_parts_given__Then_slicer_given_them_in_that_order_and_job_file_holds_the_objects_it_made_of_them(
        self,
    ):
        first, second = self._stl_part(), self._stl_part()

        _ = self._parts_run_to_write_job(first, second)

        names_of_objects = [held.name for held in _objects_of(self.job_path)]

        assert names_of_objects == [first.model_path.name, second.model_path.name]

    def test_When_two_parts_given_different_colors__Then_job_file_prints_each_in_a_filament_of_its_own_in_that_color(
        self,
    ):
        first_color, second_color = colors_that_differ(2)

        _ = self._parts_run_to_write_job(self._stl_part(first_color), self._stl_part(second_color))

        filaments_of_objects = [held.filament for held in _objects_of(self.job_path)]
        settings = _settings_of(self.job_path)

        assert filaments_of_objects == [1, 2]
        assert settings["filament_colour"] == [first_color, second_color]  # spellchecker:disable-line
        assert settings["filament_settings_id"] == [self.filament_name, self.filament_name]

    def test_When_two_parts_given_one_color_and_a_part_between_them_another__Then_job_file_prints_the_two_in_one_filament(
        self,
    ):
        shared_color, other_color = colors_that_differ(2)
        parts = [self._stl_part(shared_color), self._stl_part(other_color), self._stl_part(shared_color)]

        _ = self._parts_run_to_write_job(*parts)

        filaments_of_objects = [held.filament for held in _objects_of(self.job_path)]
        settings = _settings_of(self.job_path)

        assert filaments_of_objects == [1, 2, 1]
        assert settings["filament_colour"] == [shared_color, other_color]  # spellchecker:disable-line

    def test_When_two_parts_given_one_color_in_upper_and_in_lower_case__Then_job_file_prints_both_in_one_filament_with_the_color_in_upper_case(
        self,
    ):
        color = f"#{random.randint(0xA00000, 0xFFFFFF):06X}"  # starts with a letter, which has two cases

        _ = self._parts_run_to_write_job(self._stl_part(color.lower()), self._stl_part(color))

        filaments_of_objects = [held.filament for held in _objects_of(self.job_path)]
        settings = _settings_of(self.job_path)

        assert filaments_of_objects == [1, 1]
        assert settings["filament_colour"] == [color]  # spellchecker:disable-line

    def test_Then_job_file_is_for_the_plate_used_when_none_is_given(self):
        _ = self._parts_run_to_write_job(self._stl_part())

        assert _settings_of(self.job_path)["curr_bed_type"] == PLATE_WHEN_NONE_GIVEN

    def test_When_plate_named__Then_job_file_is_for_that_plate(self):
        plate = f"{uuid.uuid4()} plate"  # in two words, as the real names of plates are

        _ = self._parts_run_to_write_job(self._stl_part(), options=["--plate", plate])

        assert _settings_of(self.job_path)["curr_bed_type"] == plate

    def test_Given_slicer_reports_two_plates__Then_its_picture_of_each_is_saved_beside_the_job_file_and_listed_with_the_plate(
        self,
    ):
        self._slicer_will_report(plate_sliced(id=1), plate_sliced(id=2))

        plates = self._parts_run_to_write_job(self._stl_part())

        first_picture, second_picture = [_saved(plate.get("picture")) for plate in plates]
        pictures_drawn = self._pictures_slicer_drew()

        assert first_picture == self.job_path.with_name(f"{self.job_path.stem}-plate-1.png")
        assert second_picture == self.job_path.with_name(f"{self.job_path.stem}-plate-2.png")
        assert first_picture.read_bytes() == pictures_drawn[1]
        assert second_picture.read_bytes() == pictures_drawn[2]

    def test_Given_slicing_fails__Then_nothing_is_written_in_the_folder_the_job_file_was_to_go_in(self):
        self._slicing_will_fail(
            exit_status=random.randint(1, 255),
            error=str(uuid.uuid4()),
            written_as_output=str(uuid.uuid4()),
            written_as_errors=str(uuid.uuid4()),
        )

        with pytest.raises(SystemExit) as exit_info:  # noqa: PT011 # its message is another test's; here it only has one
            _ = self._parts_run_to_write_job(self._stl_part())

        assert isinstance(exit_info.value.code, str)
        projects_given_to_slice = [call.fingerprint for call in self._slicer_calls() if "slice" in call.options]

        assert len(projects_given_to_slice) == 1  # so there was a job file to write by the time slicing failed
        assert list(self.job_folder.iterdir()) == []

    def test_Given_slicer_has_no_room_for_a_part__Then_refused_and_nothing_is_written_in_the_folder_the_job_file_was_to_go_in(
        self,
    ):
        with_room, without_room = self._stl_part(), self._stl_part()
        self._slicer_will_report(plate_sliced(), positions_without_room=[2])

        with pytest.raises(SystemExit, match=re.escape(str(without_room.model_path))):
            _ = self._parts_run_to_write_job(with_room, without_room)

        assert list(self.job_folder.iterdir()) == []

    def test_Given_folder_for_the_job_file_and_its_parent_do_not_exist_yet__Then_folder_made_and_job_file_and_picture_written_in_it(
        self,
    ):
        job_path = self.folder / str(uuid.uuid4()) / str(uuid.uuid4()) / f"{uuid.uuid4()}.3mf"

        plates = self._parts_run(self._stl_part(), options=["--write", str(job_path)])

        picture_path = _saved(plates[0].get("picture"))

        assert job_path.is_file()
        assert picture_path.is_file()
        assert picture_path.parent == job_path.parent

    def test_When_the_first_part_is_a_3mf_model__Then_job_file_holds_it_under_its_name_in_its_shape_and_in_the_filament_of_its_color(
        self,
    ):
        # whole millimeters, which both file types store exactly, and all different, so that swapped axes would show
        sizes = random.sample(range(1, 100), k=3)
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_3mf_of_a_box(sizes, path=model_path)
        color_of_3mf, color_of_stl = colors_that_differ(2)

        _ = self._parts_run_to_write_job(PartGiven(model_path, color_of_3mf), self._stl_part(color_of_stl))

        held, after_it = _objects_of(self.job_path)
        size_given_to_slicer = _size_of_stl(_model_given_to_slicer(self.job_path, position=1))

        assert Path(held.name).stem == model_path.stem
        assert size_given_to_slicer == sizes
        assert [held.filament, after_it.filament] == [1, 2]

    def test_When_a_3mf_part_holds_an_object_of_two_bodies_and_another_of_one__Then_job_file_holds_all_three_bodies(
        self,
    ):
        # nine lengths that all differ, so that no body can be taken for another
        lengths = random.sample(range(1, 100), k=9)
        sizes_of_bodies = [lengths[:3], lengths[3:6], lengths[6:]]
        # far enough apart along one axis that no two of them touch
        first, second, third = (
            trimesh.creation.box(extents=sizes, transform=trimesh.transformations.translation_matrix([place, 0, 0]))
            for sizes, place in zip(sizes_of_bodies, [0, 200, 400], strict=True)
        )
        scene = trimesh.Scene()
        _ = scene.add_geometry(first + second)
        _ = scene.add_geometry(third)
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _ = scene.export(model_path)
        [color] = colors_that_differ(1)

        _ = self._parts_run_to_write_job(PartGiven(model_path, color))

        given_to_slicer = _mesh_of_stl(_model_given_to_slicer(self.job_path, position=1))
        sizes_given = [_size_of(body) for body in given_to_slicer.split()]

        assert sorted(sizes_given) == sorted(sizes_of_bodies)

    def test_When_two_3mf_parts_are_files_of_one_name_in_two_folders__Then_job_file_holds_each_in_its_own_shape(self):
        # six lengths that all differ, so that no shape can be taken for the other
        lengths = random.sample(range(1, 100), k=6)
        first_sizes, second_sizes = lengths[:3], lengths[3:]
        name = f"{uuid.uuid4()}.3mf"
        first_path, second_path = self.folder / "first" / name, self.folder / "second" / name
        first_path.parent.mkdir()
        second_path.parent.mkdir()
        write_3mf_of_a_box(first_sizes, path=first_path)
        write_3mf_of_a_box(second_sizes, path=second_path)
        [color] = colors_that_differ(1)

        _ = self._parts_run_to_write_job(PartGiven(first_path, color), PartGiven(second_path, color))

        first_size_given = _size_of_stl(_model_given_to_slicer(self.job_path, position=1))
        second_size_given = _size_of_stl(_model_given_to_slicer(self.job_path, position=2))

        assert first_size_given == first_sizes
        assert second_size_given == second_sizes

    def test_Given_slicer_drew_no_picture_of_the_plate__Then_job_file_still_written_and_plate_listed_without_a_picture(
        self,
    ):
        self._slicer_will_report(plate_sliced(), draws_pictures=False)

        plates = self._parts_run_to_write_job(self._stl_part())

        names_in_folder = [path.name for path in self.job_folder.iterdir()]

        assert names_in_folder == [self.job_path.name]
        assert "picture" in plates[0]
        assert plates[0].get("picture") is None

    def test_When_job_file_to_write_is_a_parts_own_file_by_a_relative_path__Then_refused_by_name_with_the_part_unchanged_and_slicer_never_run(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_3mf_of_a_box(random.sample(range(1, 100), k=3), path=model_path)
        model = model_path.read_bytes()
        [color] = colors_that_differ(1)
        same_file = os.path.relpath(model_path, self.folder_run_from)

        with pytest.raises(SystemExit, match=re.escape(same_file)) as exit_info:
            _ = self._parts_run(PartGiven(model_path, color), options=["--write", same_file])

        # advice for an earlier job file, not for a part of this one
        assert "move" not in str(exit_info.value.code).lower()
        assert model_path.read_bytes() == model
        assert self._slicer_calls() == []

    def test_Given_job_file_already_there__Then_refused_by_name_with_advice_to_move_it_and_it_is_unchanged_and_slicer_never_run(
        self,
    ):
        job_path = self.folder / f"{uuid.uuid4()}.3mf"
        job = uuid.uuid4().bytes
        _ = job_path.write_bytes(job)

        with pytest.raises(SystemExit, match=re.escape(str(job_path))) as exit_info:
            _ = self._parts_run(self._stl_part(), options=["--write", str(job_path)])

        assert "move" in str(exit_info.value.code).lower()
        assert job_path.read_bytes() == job
        assert self._slicer_calls() == []

    def test_Given_pictures_of_two_plates_of_an_earlier_job_file_of_that_name__Then_refused_by_both_their_names_with_advice_to_move_them_and_slicer_never_run(
        self,
    ):
        job_path = self.folder / f"{uuid.uuid4()}.3mf"
        # with two digits, and beyond the one plate that the stand-in reports, so that the new job would not replace it
        number_of_last_plate = random.randint(10, 36)
        first_picture_path = job_path.with_name(f"{job_path.stem}-plate-1.png")
        last_picture_path = job_path.with_name(f"{job_path.stem}-plate-{number_of_last_plate}.png")
        _ = first_picture_path.write_bytes(uuid.uuid4().bytes)
        _ = last_picture_path.write_bytes(uuid.uuid4().bytes)

        with pytest.raises(SystemExit, match=re.escape(str(first_picture_path))) as exit_info:
            _ = self._parts_run(self._stl_part(), options=["--write", str(job_path)])

        message = str(exit_info.value.code)

        assert str(last_picture_path) in message
        assert "move" in message.lower()
        assert self._slicer_calls() == []

    def test_When_job_file_to_write_is_a_folder__Then_refused_by_name_and_slicer_never_run(self):
        folder = self.folder / str(uuid.uuid4())
        folder.mkdir()

        with pytest.raises(SystemExit, match=re.escape(str(folder))) as exit_info:
            _ = self._parts_run(self._stl_part(), options=["--write", str(folder)])

        # advice for an earlier job file, not for the folder that the job file was meant to go in
        assert "move" not in str(exit_info.value.code).lower()
        assert self._slicer_calls() == []

    def test_When_job_file_to_write_is_in_a_folder_that_is_a_file__Then_refused_by_the_name_of_that_file_and_slicer_never_run(
        self,
    ):
        file_in_the_way = self.folder / str(uuid.uuid4())
        _ = file_in_the_way.write_bytes(uuid.uuid4().bytes)
        job_path = file_in_the_way / f"{uuid.uuid4()}.3mf"

        with pytest.raises(SystemExit, match=rf"{re.escape(str(file_in_the_way))} is a file"):
            _ = self._parts_run(self._stl_part(), options=["--write", str(job_path)])

        assert self._slicer_calls() == []

    def test_When_job_file_to_write_is_two_folders_down_from_a_file__Then_refused_by_the_name_of_that_file(self):
        file_in_the_way = self.folder / str(uuid.uuid4())
        _ = file_in_the_way.write_bytes(uuid.uuid4().bytes)
        job_path = file_in_the_way / str(uuid.uuid4()) / f"{uuid.uuid4()}.3mf"

        with pytest.raises(SystemExit, match=rf"{re.escape(str(file_in_the_way))} is a file"):
            _ = self._parts_run(self._stl_part(), options=["--write", str(job_path)])

    def test_When_job_file_to_write_is_named_without_the_ending_of_a_project__Then_refused_by_name_and_slicer_never_run(
        self,
    ):
        job_path = self.folder / str(uuid.uuid4())

        with pytest.raises(SystemExit, match=re.escape(str(job_path))):
            _ = self._parts_run(self._stl_part(), options=["--write", str(job_path)])

        assert self._slicer_calls() == []
