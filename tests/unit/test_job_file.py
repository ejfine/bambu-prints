import contextlib
import hashlib
import io
import json
import os
import random
import re
import runpy
import sys
import uuid
import zipfile
from collections.abc import Generator
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple
from typing import NotRequired
from typing import TypedDict

import pytest
import trimesh
from pytest_mock import MockerFixture

from tests.unit.project_fixtures import COLORS_IN_FILAMENTS_FILE
from tests.unit.project_fixtures import PLATE_FILE
from tests.unit.project_fixtures import SETTINGS_FILE
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import write_project
from tests.unit.project_fixtures import xml

type SlicerData = dict[str, object]

MODULE = "bambu_prints.job_file"
SECONDS_PER_MINUTE = 60
# Where the real Bambu Studio keeps the presets that this project prints with, inside the folder it is installed in.
# They are written out because the script has to ask the slicer for these very files.
P2S_MACHINE_PRESET = "resources/profiles/BBL/machine_full/Bambu Lab P2S 0.4 nozzle.json"
STANDARD_PROCESS_PRESET = "resources/profiles/BBL/process_full/0.20mm Standard @BBL P2S.json"
PLA_BASIC_FILAMENT_PRESET = "resources/profiles/BBL/filament_full/Bambu PLA Basic @BBL P2S.json"
PROJECT_SETTINGS_FILE = "Metadata/project_settings.config"  # where a Bambu Studio project keeps its settings, as JSON
PLATE_WHEN_NONE_GIVEN = "Textured PEI Plate"  # written out because instructions that call the script count on it
# How Bambu Studio writes that a project changed these two settings of its process preset: their names, sorted and
# joined by a semicolon, as the first entry of the project's list of changes.
PRINTING_BY_OBJECT_LISTED_AS_CHANGED = "enable_prime_tower;print_sequence"
ERROR_OF_A_RUN_THAT_WORKED = "Success."  # what the slicer, and so the stand-in, calls its error after such a run
# What the slicer has to be told to slice a project and change nothing about it: where to leave its files, to slice
# every plate, and to export what it sliced.
OPTIONS_THAT_LEAVE_A_PROJECT_AS_IT_IS = {"outputdir", "slice", "export-3mf"}
# Stands in for bambu-studio-cli, the command line of Bambu Studio, which the image that runs these tests does not
# have. It does what version 02.09.02.65 of the real one was seen to do, as far as the script relies on it:
# - It leaves a result.json, and the G-code of each plate it slices, in the folder given as --outputdir, or in the
#   folder it is run from when none is given. The file asked for with --export-3mf is written inside that folder,
#   whatever folder the name given for it starts with.
# - Model files become a project with the presets loaded for it: the printer and the process of --load-settings and
#   the filaments of --load-filaments. Without a filament color given, the project has a single green one, and without
#   a plate type, one that the P2S does not support. Each model is an object named after its file, printed in the
#   first filament unless --load-filament-ids says otherwise, and its mesh is in a file of its own that the object
#   points at. The project also holds files that the script has no use for, of which the stand-in writes one.
# - The project lists each plate with the objects on it. An object that there is no room for is on none of them, and
#   the run ends as if nothing were wrong.
# - Told to print by object, it places the objects in an order of its own, which for the stand-in is the reverse of the
#   order given. It goes on describing them in the order given.
# - An option named after a setting changes that setting. The project then holds the new value, and lists nothing as
#   changed.
# - It refuses filament numbers when the first file is a 3MF, a filament number beyond the filaments loaded, a
#   printer without a process and a file that is not there, each with the exit status of the real one, an error in
#   result.json, and a line written as output and another as errors.
# - A 3MF without its settings file ends it without a word.
# - A printer loaded for a project becomes the project's printer. With --estimate-mode it refuses one of the name that
#   the project's printer has already.
# - A plate of a project can have a print sequence of its own, which goes before the one in the project's settings.
# - When it slices, it prints a line about an invalid T command although nothing is wrong, and the file it exports
#   holds, for each plate, a note of whether the plate's parts are printed one after the other and, unless a test
#   says it has nothing to draw with, a picture.
# Some of what the real one does cannot show up in these tests. It reads the models it is given; the stand-in does not,
# so every mesh in its project is the same small one, and it keeps each model as it was given it in a file of its own
# beside them. It refuses an option or a plate it does not know; the stand-in passes over the one and takes any name
# for the other. It fails on two filaments of one color, and the stand-in does not.
# What a plate takes and holds is beyond a stand-in, so a test tells it, in a file beside its own program, which plates
# to report or how to fail at slicing, and which of the models have no room, by their positions. It puts all others on
# plate 1. In another file there it keeps every call: the arguments, the fingerprint of a project it was given, the
# pictures it drew, and the files in the project it exported.
STAND_IN_FOR_SLICER = """
import hashlib, json, os, pathlib, sys, uuid, zipfile
from xml.etree import ElementTree as ET

SETTINGS, OBJECTS = "Metadata/project_settings.config", "Metadata/model_settings.config"
CORE = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
PRODUCTION = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
MODEL = f'<model unit="millimeter" xmlns="{CORE}" xmlns:p="{PRODUCTION}">'
UNMOVED = "1 0 0 0 1 0 0 0 1 0 0 0"
CORNERS = ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1))
VERTICES = "".join(f'<vertex x="{x}" y="{y}" z="{z}"/>' for x, y, z in CORNERS)
SIDES = ((0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3))
TRIANGLES = "".join(f'<triangle v1="{v1}" v2="{v2}" v3="{v3}"/>' for v1, v2, v3 in SIDES)
MESH = f"<mesh><vertices>{VERTICES}</vertices><triangles>{TRIANGLES}</triangles></mesh>"
beside = pathlib.Path(__file__).parent
to_report = json.loads((beside / "to-report.json").read_text())
options = dict(argument[2:].partition("=")[::2] for argument in sys.argv[1:] if argument.startswith("--"))
given = [argument for argument in sys.argv[1:] if not argument.startswith("--")]
folder = options.get("outputdir", ".")
call = {"arguments": sys.argv[1:]}
sys.stdout.buffer.write(bytes.fromhex(to_report["bytes_written_first"]))


def end(exit_status, result):
    if result is not None:
        pathlib.Path(folder, "result.json").write_text(json.dumps(result))
    calls = json.loads((beside / "calls.json").read_text())
    (beside / "calls.json").write_text(json.dumps([*calls, call]))
    sys.exit(exit_status)


def refuse(return_code, error_string, explanation):
    print(explanation, file=sys.stderr)
    print(f"run found error, return {return_code}, exit...")
    end(return_code % 256, {"error_string": error_string, "return_code": return_code})


def presets(option):
    loaded = []
    for path in filter(None, options.get(option, "").split(";")):
        if not os.path.exists(path):
            refuse(-3, "The input files to the slicer are not found.", f"can not find setting file: {path}")
        loaded.append(json.loads(pathlib.Path(path).read_text()))
    return loaded


machines = [preset for preset in presets("load-settings") if preset["type"] == "machine"]
processes = [preset for preset in presets("load-settings") if preset["type"] == "process"]
filaments = presets("load-filaments")
for path in given:
    if not os.path.exists(path):
        refuse(-3, "The input files to the slicer are not found.", f"No such file: {path}")
if given[0].endswith(".3mf"):
    if "load-filament-ids" in options:
        refuse(-2, "Invalid parameters to the slicer.", "can not load 3mf when set loaded_filament_ids")
    call["fingerprint"] = hashlib.sha256(pathlib.Path(given[0]).read_bytes()).hexdigest()
    with zipfile.ZipFile(given[0]) as project:
        files = {name: project.read(name) for name in project.namelist()}
    if SETTINGS not in files:
        end(245, None)
    settings = json.loads(files[SETTINGS])
    if "estimate-mode" in options and settings["printer_settings_id"] in [machine["name"] for machine in machines]:
        explanation = "estimate_mode requires a machine switch via --load_settings"
        refuse(-2, "Invalid parameters to the slicer.", explanation)
else:
    if machines and not processes:
        refuse(-17, "The selected printer is not compatible with the process preset.", "process not compatible")
    numbers = options.get("load-filament-ids", ",".join("1" for _ in given)).split(",")
    for number in numbers:
        if int(number) > max(len(filaments), 1):
            refuse(-2, "Invalid parameters to the slicer.", f"invalid filament_id {number}, max {len(filaments)}")
    settings = {"curr_bed_type": "Cool Plate", "print_sequence": "by layer"}
    settings["filament_colour"] = ["#00AE42"]  # spellchecker:disable-line
    for process in processes:
        settings.update({key: value for key, value in process.items() if key not in ("type", "name")})
        settings["print_settings_id"] = process["name"]
    settings["filament_settings_id"] = [filament["name"] for filament in filaments]
    settings["different_settings_to_system"] = [""] * (len(filaments) + 2)
    objects, objects_on_plate, resources, items = "", "", "", []
    files = {}
    for position, (path, number) in enumerate(zip(given, numbers, strict=True), 1):
        mesh_id, object_id, mesh_file = 2 * position - 1, 2 * position, f"3D/Objects/object_{position}.model"
        name, filament = f'<metadata key="name" value="{os.path.basename(path)}"/>', f'<metadata key="extruder" value="{number}"/>'
        objects += f'<object id="{object_id}">{name}{filament}<part id="{mesh_id}" subtype="normal_part"/></object>'
        if position not in to_report["positions_without_room"]:
            objects_on_plate += f'<model_instance><metadata key="object_id" value="{object_id}"/></model_instance>'
        component = f'<component p:path="/{mesh_file}" objectid="{mesh_id}" transform="{UNMOVED}"/>'
        resources += f'<object id="{object_id}"><components>{component}</components></object>'
        items.append(f'<item objectid="{object_id}" transform="{UNMOVED}"/>')
        files[mesh_file] = f'{MODEL}<resources><object id="{mesh_id}">{MESH}</object></resources></model>'.encode()
        files[f"Metadata/given_{position}.stl"] = pathlib.Path(path).read_bytes()
    if options.get("print-sequence") == "by object":
        items.reverse()
    build = f"<build>{''.join(items)}</build>"
    files["3D/3dmodel.model"] = f"{MODEL}<resources>{resources}</resources>{build}</model>".encode()
    plate = f'<plate><metadata key="plater_id" value="1"/>{objects_on_plate}</plate>'
    files[OBJECTS] = f"<config>{objects}{plate}</config>".encode()
    files[f"Metadata/{uuid.uuid4()}.config"] = os.urandom(16)
for machine in machines:
    settings["printer_settings_id"] = machine["name"]
for option, value in options.items():
    setting = option.replace("-", "_")
    if setting in settings:
        settings[setting] = value.split(";") if isinstance(settings[setting], list) else value
files[SETTINGS] = json.dumps(settings, indent=4).encode()
result = {"error_string": to_report["error_of_a_run_with_status_0"], "return_code": 0}
if "slice" in options:
    failure = to_report["slicing_fails"]
    if failure is not None:
        print(failure["written_as_output"])
        print(failure["written_as_errors"], file=sys.stderr)
        end(failure["exit_status"], failure["result"])
    print("[2026-12-31 17:06:55.088999] [error]   [GCodeProcessor.cpp:6045 process_T] Invalid T command (T65535).")
    result["sliced_plates"] = [plate for plate in to_report["plates"] if options["slice"] in ("0", str(plate["id"]))]
    call["pictures"] = {}
    for plate in result["sliced_plates"]:
        pathlib.Path(folder, f"plate_{plate['id']}.gcode").write_text("")
        sequence = settings["print_sequence"]
        for described in ET.fromstring(files.get(OBJECTS, b"<config/>")).iterfind("plate"):
            own = {entry.get("key"): entry.get("value") for entry in described.iterfind("metadata")}
            if own["plater_id"] == str(plate["id"]):
                sequence = own.get("print_sequence", sequence)
        files[f"Metadata/plate_{plate['id']}.json"] = json.dumps({"is_seq_print": sequence == "by object"}).encode()
        if to_report["draws_pictures"]:
            files[f"Metadata/plate_{plate['id']}.png"] = os.urandom(16)
            call["pictures"][str(plate["id"])] = files[f"Metadata/plate_{plate['id']}.png"].hex()
if "export-3mf" in options:
    with zipfile.ZipFile(f"{folder}/{options['export-3mf']}", "w") as exported:
        for name, content in files.items():
            exported.writestr(name, content)
    call["exported"] = {name: content.hex() for name, content in files.items()}
end(0, result)
"""


# What the script prints about one plate, as these tests read it back. The type checker cannot know the shape of JSON
# text, so the shape is stated where the text is parsed, and a test that reads a field the script did not print fails.
class FilamentReported(TypedDict):
    filament: int
    color: str
    grams: float


class PlateReported(TypedDict):
    plate: int
    printer: str
    print_sequence: str
    minutes: int
    filament_changes: int
    grams: float
    waste_grams: float
    filaments: list[FilamentReported]
    warning: str
    picture: NotRequired[str | None]  # listed only when a job file is written


# the settings of a project that these tests read, under the slicer's own names
class SettingsOfProject(TypedDict):
    print_sequence: str
    enable_prime_tower: str
    different_settings_to_system: list[str]
    filament_colour: list[str]  # spellchecker:disable-line
    filament_settings_id: list[str]
    curr_bed_type: str


# what a plate took of one filament, as the slicer's result.json describes it, under the slicer's own names
class FilamentUsed(TypedDict):
    id: int
    main_used_g: float
    total_used_g: float


class PartGiven(NamedTuple):
    model_path: Path
    color: str


class ObjectInProject(NamedTuple):
    name: str
    filament: int


@dataclass(frozen=True, kw_only=True)
class SlicerCall:
    arguments: list[str]
    fingerprint: str | None = None  # of the project it was given, when it was given one
    pictures: dict[str, str] | None = None  # what it drew of each plate, in hexadecimal, when it sliced
    exported: dict[str, str] | None = None  # each file in the project it exported, in hexadecimal, when it exported one

    @property
    def options(self) -> dict[str, str]:
        options: dict[str, str] = {}
        for argument in self.arguments:
            if argument.startswith("--"):
                name, _, value = argument.removeprefix("--").partition("=")
                options[name] = value
        return options


def _colors_that_differ(count: int) -> list[str]:
    return [f"#{number:06X}" for number in random.sample(range(256**3), k=count)]


def _write_3mf_of_a_box(sizes: list[int], *, path: Path) -> None:
    scene = trimesh.Scene()
    _ = scene.add_geometry(trimesh.creation.box(extents=sizes))
    _ = scene.export(path)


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
    # In the order the project describes them in. The stand-in keeps the order it is given models in, which the real
    # slicer changes when it arranges them.
    objects: list[ObjectInProject] = []
    for described in xml(files_of(project_path)[SETTINGS_FILE]).iterfind("object"):
        [name] = [entry.attrib["value"] for entry in described.iterfind("metadata[@key='name']")]
        [filament] = [entry.attrib["value"] for entry in described.iterfind("metadata[@key='extruder']")]
        objects.append(ObjectInProject(name=name, filament=int(filament)))
    return objects


def _filament_used(number: int = 1) -> FilamentUsed:
    in_the_parts = random.uniform(1, 100)
    wasted = random.uniform(0.1, 10)
    return {"id": number, "main_used_g": in_the_parts, "total_used_g": in_the_parts + wasted}


def _plate_sliced(**changed: object) -> SlicerData:
    # a plate as the slicer's result.json describes it, under the slicer's own names
    return {
        "id": 1,
        "total_predication": random.uniform(SECONDS_PER_MINUTE, 10 * 60 * SECONDS_PER_MINUTE),
        "filament_change_times": random.randint(0, 200),
        "filaments": [_filament_used()],
        "warning_message": "",
    } | changed


class _WithSlicerStoodIn:
    @pytest.fixture(autouse=True)
    def _setup(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        capfd: pytest.CaptureFixture[str],
    ) -> Generator[None]:
        self.mocker = mocker
        self.capfd = capfd
        self.folder = tmp_path / "files"
        self.folder.mkdir()
        slicer_path = tmp_path / "programs" / "bambu-studio-cli"
        slicer_path.parent.mkdir()
        _ = slicer_path.write_text(f"#!{sys.executable}{STAND_IN_FOR_SLICER}")
        slicer_path.chmod(0o755)
        monkeypatch.setenv("PATH", str(slicer_path.parent))
        self.what_slicer_reports_path = slicer_path.with_name("to-report.json")
        self.slicer_calls_path = slicer_path.with_name("calls.json")
        _ = self.slicer_calls_path.write_text("[]")
        self._slicer_will_report(_plate_sliced())
        self.studio_folder = tmp_path / "bambustudio"
        monkeypatch.setenv("BAMBU_STUDIO_DIR", str(self.studio_folder))
        self.printer_name, self.process_name, self.filament_name = (str(uuid.uuid4()) for _ in range(3))
        self._install_preset(P2S_MACHINE_PRESET, type="machine", name=self.printer_name)
        self._install_preset(PLA_BASIC_FILAMENT_PRESET, type="filament", name=self.filament_name)
        # the two settings are the ones this project changes, at the values the real preset has, beside any other one
        self.process_settings = {
            "print_sequence": "by layer",
            "enable_prime_tower": "1",
            str(uuid.uuid4()): str(uuid.uuid4()),
        }
        self._process_preset_holds()
        self.folder_run_from = tmp_path / "run-from"
        self.folder_run_from.mkdir()
        with contextlib.chdir(self.folder_run_from):
            yield

    def _install_preset(self, where: str, **preset: str) -> None:
        path = self.studio_folder / where
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(json.dumps(preset))

    def _process_preset_holds(self, **settings: str) -> None:
        self.process_settings |= settings
        self._install_preset(STANDARD_PROCESS_PRESET, type="process", name=self.process_name, **self.process_settings)

    def _slicer_will_report(
        self,
        *plates: SlicerData,
        positions_without_room: Sequence[int] = (),
        draws_pictures: bool = True,
        bytes_written_first: bytes = b"",
        error: str = ERROR_OF_A_RUN_THAT_WORKED,
    ) -> None:
        to_report = {
            "plates": plates,
            "positions_without_room": positions_without_room,
            "draws_pictures": draws_pictures,
            "bytes_written_first": bytes_written_first.hex(),
            "error_of_a_run_with_status_0": error,
            "slicing_fails": None,
        }
        _ = self.what_slicer_reports_path.write_text(json.dumps(to_report))

    def _slicing_will_fail(
        self, *, exit_status: int, error: str | None, written_as_output: str, written_as_errors: str
    ) -> None:
        result = None
        if error is not None:
            result = {"error_string": error, "return_code": exit_status - 256}
        failure = {
            "exit_status": exit_status,
            "result": result,
            "written_as_output": written_as_output,
            "written_as_errors": written_as_errors,
        }
        to_report: SlicerData = {
            "plates": [],
            "positions_without_room": [],
            "draws_pictures": True,
            "bytes_written_first": "",
            "error_of_a_run_with_status_0": ERROR_OF_A_RUN_THAT_WORKED,
            "slicing_fails": failure,
        }
        _ = self.what_slicer_reports_path.write_text(json.dumps(to_report))

    def _slicer_calls(self) -> list[SlicerCall]:
        return [SlicerCall(**call) for call in json.loads(self.slicer_calls_path.read_text())]

    def _pictures_slicer_drew(self) -> dict[int, bytes]:
        [pictures] = [call.pictures for call in self._slicer_calls() if call.pictures is not None]
        return {int(plate): bytes.fromhex(picture) for plate, picture in pictures.items()}

    def _folders_slicer_left_files_in(self) -> list[Path]:
        # like the real slicer, the stand-in leaves them where it is run from when it is given no folder for them
        return [Path(call.options.get("outputdir", self.folder_run_from)) for call in self._slicer_calls()]

    def _stl_part(self, color: str | None = None) -> PartGiven:
        if color is None:
            [color] = _colors_that_differ(1)
        # an STL goes to the slicer as it is and nothing else reads it, so any content does for the stand-in
        model_path = self.folder / f"{uuid.uuid4()}.stl"
        _ = model_path.write_bytes(uuid.uuid4().bytes)
        return PartGiven(model_path, color)

    def _stl_parts_of_one_name(self, count: int) -> list[PartGiven]:
        name = f"{uuid.uuid4()}.stl"
        parts: list[PartGiven] = []
        for color in _colors_that_differ(count):
            model_path = self.folder / str(uuid.uuid4()) / name
            model_path.parent.mkdir()
            _ = model_path.write_bytes(uuid.uuid4().bytes)
            parts.append(PartGiven(model_path, color))
        return parts

    def _run(self, *arguments: str) -> list[PlateReported]:
        _ = self.mocker.patch.object(sys, "argv", [MODULE, *arguments])
        _ = runpy.run_module(MODULE, run_name="__main__")
        plates: list[PlateReported] = json.loads(self.capfd.readouterr().out)
        return plates

    def _parts_run(self, *parts: PartGiven, options: Sequence[str] = ()) -> list[PlateReported]:
        arguments = ["parts", *options]
        for part in parts:
            arguments += ["--part", str(part.model_path), part.color]
        return self._run(*arguments)


class TestWhenPartsRun(_WithSlicerStoodIn):
    def test_Given_slicer_reports_a_plate_seconds_short_of_whole_minutes__Then_plate_listed_to_the_nearest_minute(self):
        minutes = random.randint(1, 600)
        under_half_a_minute = random.uniform(1, SECONDS_PER_MINUTE / 2 - 1)
        self._slicer_will_report(_plate_sliced(total_predication=minutes * SECONDS_PER_MINUTE - under_half_a_minute))

        plates = self._parts_run(self._stl_part())

        assert plates[0]["minutes"] == minutes

    def test_Given_slicer_reports_a_plate_seconds_over_whole_minutes__Then_plate_listed_to_the_nearest_minute(self):
        minutes = random.randint(1, 600)
        under_half_a_minute = random.uniform(1, SECONDS_PER_MINUTE / 2 - 1)
        self._slicer_will_report(_plate_sliced(total_predication=minutes * SECONDS_PER_MINUTE + under_half_a_minute))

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
        first, second = _filament_used(1), _filament_used(2)
        first_wasted = first["total_used_g"] - first["main_used_g"]
        second_wasted = second["total_used_g"] - second["main_used_g"]
        self._slicer_will_report(_plate_sliced(filaments=[first, second]))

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
            _plate_sliced(id=1, filament_change_times=first_changes, warning_message=first_warning),
            _plate_sliced(id=2, filament_change_times=second_changes, warning_message=second_warning),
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
        first_color, second_color = _colors_that_differ(2)
        self._slicer_will_report(_plate_sliced(filaments=[_filament_used(1), _filament_used(2)]))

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
        self._slicer_will_report(_plate_sliced(), error=error)

        with pytest.raises(SystemExit, match=error):
            _ = self._parts_run(self._stl_part())

    def test_Given_slicer_writes_something_that_is_not_utf_8_on_a_run_that_worked__Then_plate_listed(self):
        self._slicer_will_report(_plate_sliced(id=1), bytes_written_first=b"\xff")  # a byte that UTF-8 never uses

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
        [color] = _colors_that_differ(1)
        wrong_color = wrong_form.format(color.removeprefix("#"))

        with pytest.raises(SystemExit, match=re.escape(wrong_color)):
            _ = self._parts_run(self._stl_part(wrong_color))

        assert self._slicer_calls() == []

    def test_When_there_is_no_file_at_the_path_of_a_3mf_part__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_When_there_is_no_file_at_the_path_of_an_stl_part__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.stl"
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_When_a_folder_given_as_a_part__Then_refused_by_name_and_slicer_never_run(self):
        folder = self.folder / str(uuid.uuid4())
        folder.mkdir()
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(folder))):
            _ = self._parts_run(PartGiven(folder, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_that_is_not_a_zip_archive__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _ = model_path.write_text(str(uuid.uuid4()))
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_that_is_an_archive_without_a_model__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_project({str(uuid.uuid4()): uuid.uuid4().bytes}, path=model_path)
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_whose_model_breaks_off_inside_a_tag__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        write_project({PLATE_FILE: b"<model"}, path=model_path)
        [color] = _colors_that_differ(1)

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
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_part_whose_name_has_no_ending_to_tell_its_kind_by__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / str(uuid.uuid4())
        _ = model_path.write_text(str(uuid.uuid4()))
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_part_that_is_a_step_file__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.step"
        _ = model_path.write_text(str(uuid.uuid4()))
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_3mf_part_that_holds_no_more_than_a_flat_triangle__Then_refused_by_name_and_slicer_never_run(self):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        scene = trimesh.Scene()
        _ = scene.add_geometry(trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0]], faces=[[0, 1, 2]]))
        _ = scene.export(model_path)
        [color] = _colors_that_differ(1)

        with pytest.raises(SystemExit, match=re.escape(str(model_path))):
            _ = self._parts_run(PartGiven(model_path, color))

        assert self._slicer_calls() == []

    def test_Given_slicer_has_no_room_for_the_second_of_two_parts__Then_refused_by_that_position_and_the_path_given_and_the_first_not_named_and_nothing_sliced_and_no_advice_to_print_by_layer(
        self,
    ):
        with_room, without_room = self._stl_part(), self._stl_part()
        self._slicer_will_report(_plate_sliced(), positions_without_room=[2])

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
        self._slicer_will_report(_plate_sliced(), positions_without_room=[1])

        with pytest.raises(SystemExit, match=rf"\b1\b.*{re.escape(str(without_room.model_path))}") as exit_info:
            _ = self._parts_run(without_room, with_room, options=["--by-object"])

        assert "by layer" in str(exit_info.value.code)

    def test_Given_slicer_has_no_room_for_the_first_and_the_last_of_three_parts__Then_refused_by_the_positions_and_the_paths_of_both(
        self,
    ):
        first, second, last = self._stl_part(), self._stl_part(), self._stl_part()
        self._slicer_will_report(_plate_sliced(), positions_without_room=[1, 3])
        both_named = rf"\b1\b.*{re.escape(str(first.model_path))}\n.*\b3\b.*{re.escape(str(last.model_path))}"

        with pytest.raises(SystemExit, match=both_named):
            _ = self._parts_run(first, second, last)

    def test_Given_slicer_has_no_room_for_two_parts_that_are_files_of_one_name_in_two_folders__Then_refused_by_the_positions_and_the_paths_of_both(
        self,
    ):
        first, second = self._stl_parts_of_one_name(2)
        self._slicer_will_report(_plate_sliced(), positions_without_room=[1, 2])
        both_named = rf"\b1\b.*{re.escape(str(first.model_path))}\n.*\b2\b.*{re.escape(str(second.model_path))}"

        with pytest.raises(SystemExit, match=both_named):
            _ = self._parts_run(first, second)

    def test_Given_slicer_has_no_room_for_two_of_three_parts_that_are_files_of_one_name__Then_refused_by_no_more_than_how_many_and_that_name(
        self,
    ):
        parts = self._stl_parts_of_one_name(3)
        self._slicer_will_report(_plate_sliced(), positions_without_room=[1, 3])
        how_many_and_the_name = rf":\n2 of the 3 .*{re.escape(parts[0].model_path.stem)}$"

        with pytest.raises(SystemExit, match=how_many_and_the_name):
            _ = self._parts_run(*parts)


class TestWhenPartsRunWithJobFileToWrite(_WithSlicerStoodIn):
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
        first_color, second_color = _colors_that_differ(2)

        _ = self._parts_run_to_write_job(self._stl_part(first_color), self._stl_part(second_color))

        filaments_of_objects = [held.filament for held in _objects_of(self.job_path)]
        settings = _settings_of(self.job_path)

        assert filaments_of_objects == [1, 2]
        assert settings["filament_colour"] == [first_color, second_color]  # spellchecker:disable-line
        assert settings["filament_settings_id"] == [self.filament_name, self.filament_name]

    def test_When_two_parts_given_one_color_and_a_part_between_them_another__Then_job_file_prints_the_two_in_one_filament(
        self,
    ):
        shared_color, other_color = _colors_that_differ(2)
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
        self._slicer_will_report(_plate_sliced(id=1), _plate_sliced(id=2))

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
        self._slicer_will_report(_plate_sliced(), positions_without_room=[2])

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
        _write_3mf_of_a_box(sizes, path=model_path)
        color_of_3mf, color_of_stl = _colors_that_differ(2)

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
        [color] = _colors_that_differ(1)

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
        _write_3mf_of_a_box(first_sizes, path=first_path)
        _write_3mf_of_a_box(second_sizes, path=second_path)
        [color] = _colors_that_differ(1)

        _ = self._parts_run_to_write_job(PartGiven(first_path, color), PartGiven(second_path, color))

        first_size_given = _size_of_stl(_model_given_to_slicer(self.job_path, position=1))
        second_size_given = _size_of_stl(_model_given_to_slicer(self.job_path, position=2))

        assert first_size_given == first_sizes
        assert second_size_given == second_sizes

    def test_Given_slicer_drew_no_picture_of_the_plate__Then_job_file_still_written_and_plate_listed_without_a_picture(
        self,
    ):
        self._slicer_will_report(_plate_sliced(), draws_pictures=False)

        plates = self._parts_run_to_write_job(self._stl_part())

        names_in_folder = [path.name for path in self.job_folder.iterdir()]

        assert names_in_folder == [self.job_path.name]
        assert "picture" in plates[0]
        assert plates[0].get("picture") is None

    def test_When_job_file_to_write_is_a_parts_own_file_by_a_relative_path__Then_refused_by_name_with_the_part_unchanged_and_slicer_never_run(
        self,
    ):
        model_path = self.folder / f"{uuid.uuid4()}.3mf"
        _write_3mf_of_a_box(random.sample(range(1, 100), k=3), path=model_path)
        model = model_path.read_bytes()
        [color] = _colors_that_differ(1)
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


class TestWhenProjectRun(_WithSlicerStoodIn):
    def _project_made_for(self, printer: str, *, print_sequence: str = "by layer") -> Path:
        # with no more in it than the settings that the stand-in and the script read from a project
        [color] = _colors_that_differ(1)
        settings = {"printer_settings_id": printer, "print_sequence": print_sequence, COLORS_IN_FILAMENTS_FILE: [color]}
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
        self._slicer_will_report(_plate_sliced(id=1), _plate_sliced(id=2))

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
        _write_3mf_of_a_box(random.sample(range(1, 100), k=3), path=model_path)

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

    def test_Given_project_made_for_the_P2S__When_switch_to_the_P2S_asked_for__Then_sliced_with_nothing_about_it_changed(
        self,
    ):
        name_of_p2s = Path(P2S_MACHINE_PRESET).stem  # a project names its printer as Bambu Studio names the preset
        self._install_preset(P2S_MACHINE_PRESET, type="machine", name=name_of_p2s)
        project_path = self._project_made_for(name_of_p2s)

        _ = self._project_run(project_path, "--switch-to-p2s")

        [slicing] = self._slicer_calls()

        assert set(slicing.options) == OPTIONS_THAT_LEAVE_A_PROJECT_AS_IT_IS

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
