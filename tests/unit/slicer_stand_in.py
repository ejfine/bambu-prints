import contextlib
import json
import random
import runpy
import sys
import uuid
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
ERROR_OF_A_RUN_THAT_WORKED = "Success."  # what the slicer, and so the stand-in, calls its error after such a run
EXIT_STATUS_FOR_AN_EMPTY_LIST_OF_COLORS = 156  # what the slicer, and so the stand-in, ends with when it slices one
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
# - A 3MF without its settings file ends it without a word. One whose settings have no list of filament colors gets a
#   single green one. One whose list is there but empty is refused when it is sliced.
# - An option with nothing after its equals sign takes the next argument for its value, which is then not read as an
#   option.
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
options, given, unread = {}, [], sys.argv[1:]
while unread:
    argument = unread.pop(0)
    if argument.startswith("--"):
        option, _, value = argument[2:].partition("=")
        options[option] = unread.pop(0) if argument.endswith("=") else value
    else:
        given.append(argument)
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
    settings = {"filament_colour": ["#00AE42"]} | json.loads(files[SETTINGS])  # spellchecker:disable-line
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
    if settings["filament_colour"] == []:  # spellchecker:disable-line
        refuse(-100, "Failed slicing the model.", "found slicing or export error for partplate 1")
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


# what a plate took of one filament, as the slicer's result.json describes it, under the slicer's own names
class FilamentUsed(TypedDict):
    id: int
    main_used_g: float
    total_used_g: float


class PartGiven(NamedTuple):
    model_path: Path
    color: str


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


def colors_that_differ(count: int) -> list[str]:
    return [f"#{number:06X}" for number in random.sample(range(256**3), k=count)]


def write_3mf_of_a_box(sizes: list[int], *, path: Path) -> None:
    scene = trimesh.Scene()
    _ = scene.add_geometry(trimesh.creation.box(extents=sizes))
    _ = scene.export(path)


def filament_used(number: int = 1) -> FilamentUsed:
    in_the_parts = random.uniform(1, 100)
    wasted = random.uniform(0.1, 10)
    return {"id": number, "main_used_g": in_the_parts, "total_used_g": in_the_parts + wasted}


def plate_sliced(**changed: object) -> SlicerData:
    # a plate as the slicer's result.json describes it, under the slicer's own names
    return {
        "id": 1,
        "total_predication": random.uniform(SECONDS_PER_MINUTE, 10 * 60 * SECONDS_PER_MINUTE),
        "filament_change_times": random.randint(0, 200),
        "filaments": [filament_used()],
        "warning_message": "",
    } | changed


class WithSlicerStoodIn:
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
        self._slicer_will_report(plate_sliced())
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
            [color] = colors_that_differ(1)
        # an STL goes to the slicer as it is and nothing else reads it, so any content does for the stand-in
        model_path = self.folder / f"{uuid.uuid4()}.stl"
        _ = model_path.write_bytes(uuid.uuid4().bytes)
        return PartGiven(model_path, color)

    def _stl_parts_of_one_name(self, count: int) -> list[PartGiven]:
        name = f"{uuid.uuid4()}.stl"
        parts: list[PartGiven] = []
        for color in colors_that_differ(count):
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
