"""Work out what a print job takes on the Bambu Lab P2S, and write the file that Bambu Studio opens for it.

`uv run python -m bambu_prints.job_file parts --part MODEL '#RRGGBB' [--part MODEL '#RRGGBB' ...]` has the slicer lay
out parts that are not a job yet, and prints what each plate takes. A part is a model file, 3MF or STL, with the color
of its filament, written as a number sign and six hexadecimal digits, like '#FF6A13'. The quotes are for the shell,
which takes an unquoted number sign for the start of a comment and drops the rest of the line. Parts given the same
color, in upper or lower case, share a filament, and the filaments are numbered in the order their colors first appear.
Every filament is Bambu PLA Basic, and the process is 0.20 mm Standard. A 3MF part is read as model_as_printed reads it
and becomes one object, named after its file. Parts that do not fit on one plate together are spread over several. A
part that the slicer finds no room for on any plate has the job refused before any slicing, with the place of that part
among those given and its file.

- `--by-object` prints the parts one after the other, with the prime tower off, instead of layer by layer. The slicer
  then chooses their order itself: in every trial it printed the lowest part first, whatever order they were given in.
  It also keeps the parts far apart, so a wide part that has room by layer can have none by object: a square of 160 mm
  had none as soon as a small cube was printed with it.
- `--plate NAME` names the build plate when it is not the Textured PEI Plate.
- `--write JOB.3mf` also saves the job as a project for Bambu Studio to open, and the slicer's picture of each plate
  beside it, as JOB-plate-1.png. The numbers printed are then those of that very file, and nothing is saved when the
  slicer cannot slice it. Nothing is ever replaced: while an earlier JOB.3mf or a picture of one of its plates is
  there, the job is refused before any slicing, with the names of the files to move aside first.

`uv run python -m bambu_prints.job_file project PROJECT.3mf` slices a project as it is, such as a download or one saved
from Bambu Studio, for the printer it was made for. `--switch-to-p2s` slices it for the P2S instead, with the P2S's
own process and filaments, keeping the settings that the project lists as changed. The purge between filaments is worked
out again for the P2S, as Bambu Studio does when the printer changes, so the grams are those the desktop will show. Only
with the switch can `--plate NAME` name the build plate, which is the Textured PEI Plate otherwise. A project that is
for the P2S already is not switched: it is sliced as it is, on its own plate, and naming one with `--plate` is refused.
A file that is not a complete project is refused, with what to do about it, and so is a model without a project around
it, which belongs to `parts`.

Each prints a JSON list with one entry for every plate, and every plate is a print job of its own. An entry holds:

- "plate": the plate's number.
- "printer": the printer it was sliced for, which for a project sliced as it is may not be the P2S.
- "print_sequence": "by layer" or "by object", Bambu Studio's names for building all parts up together and for
  printing them one after the other.
- "minutes": how long it prints, start-up included, which is the total that Bambu Studio shows.
- "filament_changes": how often the printer changes filament.
- "grams": the filament it takes in all.
- "waste_grams": how much of that is purged when the filament changes or built into the prime tower. Supports are not
  in it, although they are thrown away too, because the slicer counts them with the parts.
- "filaments": for each filament the plate uses, its number in the project, its color and its grams.
- "warning": what the slicer warns of, which is nothing for most plates.
- "picture": where the picture of the plate was saved, when a job file is written. It is null when the slicer drew
  none, as it does when it has no display to draw on.

The slicer is `bambu-studio-cli`, the command line of Bambu Studio itself.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path
from typing import TypedDict
from typing import cast

from bambu_prints import model_as_printed

SECONDS_PER_MINUTE = 60
# The presets that parts are laid out with, and a project is switched to, under the names Bambu Studio gives them.
MACHINE = "Bambu Lab P2S 0.4 nozzle"
PROCESS = "0.20mm Standard @BBL P2S"
FILAMENT = "Bambu PLA Basic @BBL P2S"
PLATE_WHEN_NONE_GIVEN = "Textured PEI Plate"
# A job that prints its parts one after the other cannot have a prime tower, so the tower goes with the change.
SETTINGS_TO_PRINT_BY_OBJECT = {"print_sequence": "by object", "enable_prime_tower": "0"}
PROJECT_SETTINGS = "Metadata/project_settings.config"
SLICED_FILE = "sliced.gcode.3mf"


# The classes from here to _ProjectSettings describe the parts of the slicer's files that this script uses, under the
# slicer's own names for them.
class _FilamentUsed(TypedDict):
    id: int
    total_used_g: float
    main_used_g: float


class _PlateSliced(TypedDict):
    id: int
    total_predication: float
    filament_change_times: int
    filaments: list[_FilamentUsed]
    warning_message: str


class _Result(TypedDict):
    sliced_plates: list[_PlateSliced]


class _HowRunEnded(TypedDict):
    error_string: str


class _HowPlateWasSliced(TypedDict):
    is_seq_print: bool


class _ProjectSettings(TypedDict):
    printer_settings_id: str
    # A project can lack this list. In what the slicer exports it is always there, filled in by the slicer.
    filament_colour: list[str]  # spellchecker:disable-line
    different_settings_to_system: list[str]


class _SlicerFailedError(SystemExit):
    def __init__(self, *, exit_status: int, error: str, written: str) -> None:
        super().__init__(f"The slicer failed with exit status {exit_status}: {error}\n{written}")


class _ColorError(SystemExit):
    def __init__(self, color: str) -> None:
        super().__init__(
            f"{color} is not a color as a project holds one. Write it as a number sign and six hexadecimal digits, "
            "like #FF6A13: the slicer would put any other text into the project as it is."
        )


class _JobFileIsPartError(SystemExit):
    def __init__(self, kept_path: Path) -> None:
        super().__init__(
            f"{kept_path} is the model of one of the parts, and writing the job there would replace it. Give the job "
            "file another name."
        )


class _JobFileIsFolderError(SystemExit):
    def __init__(self, kept_path: Path) -> None:
        super().__init__(f"{kept_path} is a folder. Give the job file a name inside it, ending in .3mf.")


class _JobFileNameError(SystemExit):
    def __init__(self, kept_path: Path) -> None:
        super().__init__(f"{kept_path} does not end in .3mf, which a project for Bambu Studio has to.")


class _FileInTheWayError(SystemExit):
    def __init__(self, path: Path) -> None:
        super().__init__(
            f"{path} is a file, so the job file cannot go into a folder of that name. Name another folder."
        )


class _EarlierJobError(SystemExit):
    def __init__(self, earlier_paths: list[Path]) -> None:
        names = "\n".join(str(path) for path in earlier_paths)
        super().__init__(
            "Nothing is ever replaced, and an earlier job file of that name or its pictures are there already. To "
            f"write this one, first move them aside, into a folder named old:\n{names}"
        )


class _NoSuchFileError(SystemExit):
    def __init__(self, path: Path) -> None:
        super().__init__(f"There is no file at {path}")


class _ProjectIsFolderError(SystemExit):
    def __init__(self, project_path: Path) -> None:
        super().__init__(f"{project_path} is a folder. Give the project file itself.")


class _NotAn3mfError(SystemExit):
    def __init__(self, path: Path) -> None:
        super().__init__(
            f"{path} is not a 3MF file, whatever its name says. It may be another kind of file, or a download that "
            "did not finish: download or save it again."
        )


class _UnreadableModelError(SystemExit):
    def __init__(self, model_path: Path, *, error: Exception) -> None:
        super().__init__(
            f"{model_path} could not be read as a 3MF or STL model. It may be another kind of file, or a download that "
            f"did not finish. The reader stopped at {type(error).__name__}: {error}"
        )


class _NothingPrintableError(SystemExit):
    def __init__(self, model_path: Path) -> None:
        super().__init__(f"{model_path} holds nothing that could be printed: no body in it encloses a volume.")


class _NoRoomError(SystemExit):
    def __init__(self, without_room: list[str], *, by_object: bool) -> None:
        names = "\n".join(without_room)
        explanation = (
            "The slicer finds no room on any plate for the parts named below. Make them smaller, or cut them into "
            "pieces that fit on the printer's bed."
        )
        if by_object:
            explanation = (
                "Printed by object, parts have to stand far apart, and that leaves no room on any plate for those "
                "named below. Print by layer instead, without --by-object, or give each of them a job of its own."
            )
        super().__init__(f"{explanation} No room for:\n{names}")


class _PlainModelError(SystemExit):
    def __init__(self, model_path: Path) -> None:
        super().__init__(
            f"{model_path} is not a project: it holds no settings of Bambu Studio, only a model. Give it as a part, with "
            "a color for it: job_file parts --part MODEL '#RRGGBB'"
        )


class _IncompleteProjectError(SystemExit):
    def __init__(self, project_path: Path) -> None:
        super().__init__(
            f"{project_path} is not a complete Bambu Studio project: it has no {PROJECT_SETTINGS}, and the slicer "
            "ends on such a file without any message. Open it in Bambu Studio, save it again with File, Save Project "
            "As, and use the saved copy."
        )


class _PlateWithoutSwitchError(SystemExit):
    def __init__(self, plate: str) -> None:
        super().__init__(
            f"{plate} cannot be used: a project that is sliced as it is keeps its own plate. A plate is only named "
            "together with --switch-to-p2s."
        )


class _PlateOfP2sProjectError(SystemExit):
    def __init__(self, plate: str, *, project_path: Path) -> None:
        super().__init__(
            f"{project_path} is already for the P2S, so nothing is switched and its plate stays as the project has it. "
            f"{plate} cannot be used: leave out --plate, or change the plate in Bambu Studio and save the project."
        )


def _preset(kind: str, name: str) -> Path:
    return Path(os.environ["BAMBU_STUDIO_DIR"], "resources", "profiles", "BBL", f"{kind}_full", f"{name}.json")


def _run_slicer(*arguments: str | Path, folder: Path) -> None:
    """Run the slicer with a folder for what it leaves behind, and end with what it said if it fails.

    The slicer drops a result.json, G-code and more into the folder it is given, or into the folder it is run from
    when it is given none. Whether a run worked shows in its exit status and in the error that its result names, which
    is "Success." when nothing is wrong. It writes lines marked as errors on runs that worked too, so what it writes is
    passed on only when it failed.
    """
    result_path = folder / "result.json"
    result_path.unlink(missing_ok=True)  # a run can end without leaving one, and an earlier run's says nothing of it
    finished = subprocess.run(  # noqa: S603 # the files are the caller's own, which the slicer only reads
        ["bambu-studio-cli", f"--outputdir={folder}", *arguments],  # noqa: S607 # the devcontainer decides where the slicer is installed
        check=False,
        capture_output=True,
        text=True,
        errors="replace",  # what it writes is only ever shown, and a good run must not fail on a character in it
    )
    error = "it left no result to say why"
    if result_path.exists():
        result = cast(_HowRunEnded, json.loads(result_path.read_text()))  # as explained in _slice
        error = result["error_string"]
    failure = _SlicerFailedError(
        exit_status=finished.returncode, error=error, written=finished.stdout + finished.stderr
    )
    if finished.returncode != 0:
        raise failure
    if error != "Success.":
        raise failure


def _as_stl(model: str, *, folder: Path) -> Path:
    """Give the model as an STL file, which the slicer takes with a filament number wherever it comes among the files.

    Told which filament each file uses, the slicer refuses a 3MF as its first file. So a model that is not an STL is
    read as it will be printed and written as one, in a folder of its own, under the model's name, because the slicer
    names each object after its file.
    """
    model_path = Path(model)
    if not model_path.is_file():
        raise _NoSuchFileError(model_path)
    if model_path.suffix == ".stl":
        return model_path
    try:
        read_parts = model_as_printed.read_parts(model)
    except zipfile.BadZipFile as error:
        raise _NotAn3mfError(model_path) from error
    except KeyError as error:  # a file in the archive, or an entry in one of them, that the reader looks for
        raise _UnreadableModelError(model_path, error=error) from error
    except SyntaxError as error:  # which the errors of both readers of XML are, trimesh's and Python's own
        raise _UnreadableModelError(model_path, error=error) from error
    except zlib.error as error:
        raise _UnreadableModelError(model_path, error=error) from error
    except NotImplementedError as error:  # a kind of file that trimesh does not know
        raise _UnreadableModelError(model_path, error=error) from error
    except ModuleNotFoundError as error:  # a kind that trimesh reads with a package that is not installed, like STEP
        raise _UnreadableModelError(model_path, error=error) from error
    pieces = [piece.mesh for part in read_parts for piece in part.pieces]
    if len(pieces) == 0:
        raise _NothingPrintableError(model_path)
    stl_path = Path(tempfile.mkdtemp(dir=folder), f"{model_path.stem}.stl")
    _ = sum(pieces[1:], start=pieces[0]).export(stl_path)
    return stl_path


def _export_project(
    models: list[Path], *, colors_given: list[str], plate: str, changed_settings: dict[str, str], folder: Path
) -> Path:
    # The slicer merges two filaments of one color and then fails or crashes, so parts of one color share a filament.
    # It takes one color written in upper and in lower case for two, and would change filament between them.
    colors_of_models = [color.upper() for color in colors_given]
    colors = list(dict.fromkeys(colors_of_models))
    filaments_of_models = [str(colors.index(color) + 1) for color in colors_of_models]
    exported_path = folder / "exported.3mf"
    _run_slicer(
        f"--load-settings={_preset('machine', MACHINE)};{_preset('process', PROCESS)}",
        f"--load-filaments={';'.join(str(_preset('filament', FILAMENT)) for _ in colors)}",
        f"--load-filament-ids={','.join(filaments_of_models)}",
        f"--filament-colour={';'.join(colors)}",  # spellchecker:disable-line
        f"--curr-bed-type={plate}",  # left to itself, the slicer picks a plate that the P2S does not take
        *[f"--{name.replace('_', '-')}={value}" for name, value in changed_settings.items()],
        "--arrange=1",  # which also keeps parts printed one after the other far enough apart for the print head
        f"--export-3mf={exported_path.name}",  # a name, because the slicer puts the file in its folder whatever is given
        *models,
        folder=folder,
    )
    return exported_path


def _write_job(job_path: Path, *, exported_path: Path, changed_settings: dict[str, str]) -> None:
    """Copy the project that the slicer exported, listing the process settings that were changed for this job.

    The slicer writes a setting that it is given as an option into the project, but not that the setting differs from
    the preset, and Bambu Studio on the desktop then shows the preset's value instead, without any message. It keeps
    a changed setting only when the project names it, as its own projects do: in the first entry of this list, with
    the names sorted and joined by semicolons.
    """
    with zipfile.ZipFile(exported_path) as exported, zipfile.ZipFile(job_path, "w", zipfile.ZIP_DEFLATED) as job:
        for name in exported.namelist():
            content = exported.read(name)
            if name == PROJECT_SETTINGS:
                settings = cast(_ProjectSettings, json.loads(content))  # as explained in _slice
                settings["different_settings_to_system"][0] = ";".join(sorted(changed_settings))
                content = json.dumps(settings, indent=4).encode()
            job.writestr(name, content)


def _listed(plate: _PlateSliced, *, settings: _ProjectSettings, how_sliced: _HowPlateWasSliced) -> dict[str, object]:
    print_sequence = "by layer"
    if how_sliced["is_seq_print"]:
        print_sequence = "by object"
    filaments = plate["filaments"]
    colors = settings["filament_colour"]  # spellchecker:disable-line
    return {
        "plate": plate["id"],
        "printer": settings["printer_settings_id"],
        "print_sequence": print_sequence,
        "minutes": round(plate["total_predication"] / SECONDS_PER_MINUTE),
        "filament_changes": plate["filament_change_times"],
        "grams": round(sum(used["total_used_g"] for used in filaments), 2),
        "waste_grams": round(sum(used["total_used_g"] - used["main_used_g"] for used in filaments), 2),
        "filaments": [
            {"filament": used["id"], "color": colors[used["id"] - 1], "grams": round(used["total_used_g"], 2)}
            for used in filaments
        ],
        "warning": plate["warning_message"],
    }


def _slice(project_path: Path, *options: str, folder: Path) -> list[dict[str, object]]:
    """Slice every plate of the project where its parts are, and list what the slicer says each plate takes.

    The printer and the print sequence are read from the file the slicer exports of what it sliced, not from what it
    was asked for: a project made for another printer is sliced for that printer without any complaint.
    """
    _run_slicer(*options, "--slice=0", f"--export-3mf={SLICED_FILE}", project_path, folder=folder)
    # What the slicer writes cannot be proven to have a shape here, only stated. Stating it is safe because a field
    # that is missing ends the run with an error, and nothing but the list of changed settings is ever written back.
    result = cast(_Result, json.loads((folder / "result.json").read_text()))
    with zipfile.ZipFile(folder / SLICED_FILE) as sliced:
        settings = cast(_ProjectSettings, json.loads(sliced.read(PROJECT_SETTINGS)))
        plates: list[dict[str, object]] = []
        for plate in result["sliced_plates"]:
            how_sliced = cast(_HowPlateWasSliced, json.loads(sliced.read(f"Metadata/plate_{plate['id']}.json")))
            plates.append(_listed(plate, settings=settings, how_sliced=how_sliced))
    return plates


def _keep(job_path: Path, *, plates: list[dict[str, object]], folder: Path, kept_path: Path) -> None:
    kept_path.parent.mkdir(parents=True, exist_ok=True)
    _ = shutil.copyfile(job_path, kept_path)
    with zipfile.ZipFile(folder / SLICED_FILE) as sliced:
        for plate in plates:
            # The slicer draws no pictures when it has no display to draw on, and slices all the same.
            plate["picture"] = None
            drawn = f"Metadata/plate_{plate['plate']}.png"
            if drawn in sliced.namelist():
                picture_path = kept_path.with_name(f"{kept_path.stem}-plate-{plate['plate']}.png")
                _ = picture_path.write_bytes(sliced.read(drawn))
                plate["picture"] = str(picture_path)


def _check_job_can_be_written(kept_path: Path, *, parts: list[list[str]]) -> None:
    if kept_path.is_dir():
        raise _JobFileIsFolderError(kept_path)
    if kept_path.suffix != ".3mf":
        raise _JobFileNameError(kept_path)
    for folder in kept_path.parents:
        if folder.is_file():
            raise _FileInTheWayError(folder)
    for model, _ in parts:
        if kept_path.resolve() == Path(model).resolve():
            raise _JobFileIsPartError(kept_path)
    earlier_paths: list[Path] = []
    if kept_path.exists():
        earlier_paths.append(kept_path)
    if kept_path.parent.is_dir():
        name_of_picture = rf"{re.escape(kept_path.stem)}-plate-\d+\.png"
        earlier_paths.extend(
            path for path in sorted(kept_path.parent.iterdir()) if re.fullmatch(name_of_picture, path.name) is not None
        )
    if len(earlier_paths) > 0:
        raise _EarlierJobError(earlier_paths)


def _check_every_part_is_on_a_plate(
    exported_path: Path, *, names: list[str], parts: list[list[str]], by_object: bool
) -> None:
    """Refuse the job if the slicer left a part beside its plates, which it does without any message.

    The parts that were left out are looked for by the names of the files that the slicer was handed, which it names
    its objects after, because it rearranges the objects when it prints them one after the other. The project does not
    say which of several files of one name an object was made from, so when only some of those have no room, the message
    says how many instead of which.
    """
    names_without_room = [part.name for part in model_as_printed.read_parts(str(exported_path)) if part.plate is None]
    if len(names_without_room) == 0:
        return
    without_room: list[str] = []
    for position, (name, (model, _)) in enumerate(zip(names, parts, strict=True), 1):
        if name not in names_without_room:
            continue
        if names_without_room.count(name) == names.count(name):
            without_room.append(f"part {position}: {model}")
        else:
            without_room.append(
                f"{names_without_room.count(name)} of the {names.count(name)} files named {Path(name).stem}"
            )
    # a tab in a file's name, for one, is read from the project as a space, and then no file given has that name
    without_room.extend(f"the part that the slicer calls {name}" for name in names_without_room if name not in names)
    raise _NoRoomError(list(dict.fromkeys(without_room)), by_object=by_object)


def _slice_parts(
    parts: list[list[str]], *, by_object: bool, plate: str, kept_path: Path | None, folder: Path
) -> list[dict[str, object]]:
    for _, color in parts:
        if re.fullmatch("#[0-9A-Fa-f]{6}", color) is None:
            raise _ColorError(color)
    if kept_path is not None:
        _check_job_can_be_written(kept_path, parts=parts)
    changed_settings: dict[str, str] = {}
    if by_object:
        changed_settings = SETTINGS_TO_PRINT_BY_OBJECT
    models = [_as_stl(model, folder=folder) for model, _ in parts]
    exported_path = _export_project(
        models,
        colors_given=[color for _, color in parts],
        plate=plate,
        changed_settings=changed_settings,
        folder=folder,
    )
    _check_every_part_is_on_a_plate(
        exported_path, names=[model_path.name for model_path in models], parts=parts, by_object=by_object
    )
    job_path = folder / "job.3mf"
    _write_job(job_path, exported_path=exported_path, changed_settings=changed_settings)
    plates = _slice(job_path, folder=folder)
    if kept_path is not None:
        _keep(job_path, plates=plates, folder=folder, kept_path=kept_path)
    return plates


def _options_to_switch_to_p2s(project_path: Path, *, plate: str | None) -> list[str]:
    with zipfile.ZipFile(project_path) as project:
        settings = cast(_ProjectSettings, json.loads(project.read(PROJECT_SETTINGS)))  # as explained in _slice
    if settings["printer_settings_id"] == MACHINE:  # the slicer refuses to switch to the printer it finds there
        if plate is not None:
            raise _PlateOfP2sProjectError(plate, project_path=project_path)
        return []
    if plate is None:
        plate = PLATE_WHEN_NONE_GIVEN
    # The printer alone would leave the project with the process and the filaments of the printer it was made for.
    # Brought up to date, the project gets the P2S's own process of the same layer height, which keeps the settings the
    # project lists as changed, and filaments to estimate with.
    options = [
        f"--load-settings={_preset('machine', MACHINE)}",
        "--uptodate",
        "--switch-process",
        "--estimate-mode",
        f"--curr-bed-type={plate}",
    ]
    # The slicer works the purge between filaments out again only when it is given their colors, even if those are the
    # project's own: without them the project would keep the purge of the printer it was made for.
    if "filament_colour" in settings:  # spellchecker:disable-line
        colors = settings["filament_colour"]  # spellchecker:disable-line
        if len(colors) > 0:  # the slicer takes the argument after an empty option for its value
            options.append(f"--filament-colour={';'.join(colors)}")  # spellchecker:disable-line
    return options


def _slice_project(
    project_path: Path, *, switch_to_p2s: bool, plate: str | None, folder: Path
) -> list[dict[str, object]]:
    try:
        with zipfile.ZipFile(project_path) as project:
            files_in_project = project.namelist()
    except FileNotFoundError as error:
        raise _NoSuchFileError(project_path) from error
    except IsADirectoryError as error:
        raise _ProjectIsFolderError(project_path) from error
    except zipfile.BadZipFile as error:
        raise _NotAn3mfError(project_path) from error
    if PROJECT_SETTINGS not in files_in_project:
        if model_as_printed.BAMBU_STUDIO_SETTINGS not in files_in_project:
            raise _PlainModelError(project_path)
        raise _IncompleteProjectError(project_path)
    options: list[str] = []
    if switch_to_p2s:
        options = _options_to_switch_to_p2s(project_path, plate=plate)
    elif plate is not None:
        raise _PlateWithoutSwitchError(plate)
    return _slice(project_path, *options, folder=folder)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    subcommands = parser.add_subparsers(dest="subcommand", required=True)
    parts = subcommands.add_parser("parts")
    _ = parts.add_argument("--part", nargs=2, action="append", required=True, metavar=("MODEL", "'#RRGGBB'"))
    _ = parts.add_argument("--by-object", action="store_true")
    _ = parts.add_argument("--plate", default=PLATE_WHEN_NONE_GIVEN)
    _ = parts.add_argument("--write", type=Path, metavar="JOB_FILE")
    project = subcommands.add_parser("project")
    _ = project.add_argument("project_path", type=Path)
    _ = project.add_argument("--switch-to-p2s", action="store_true")
    _ = project.add_argument("--plate")
    return parser.parse_args()


def main() -> None:
    arguments = _arguments()
    with tempfile.TemporaryDirectory() as temporary_folder:
        folder = Path(temporary_folder)
        if arguments.subcommand == "parts":
            plates = _slice_parts(
                arguments.part,
                by_object=arguments.by_object,
                plate=arguments.plate,
                kept_path=arguments.write,
                folder=folder,
            )
        else:
            plates = _slice_project(
                arguments.project_path, switch_to_p2s=arguments.switch_to_p2s, plate=arguments.plate, folder=folder
            )
    _ = sys.stdout.write(json.dumps(plates))


if __name__ == "__main__":
    main()
