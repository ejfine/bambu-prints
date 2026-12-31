import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

# A project that Bambu Studio's command line (version 02.09.02.65) exported from two plain boxes of our own, with the
# wide one cloned, so that tests read what Bambu Studio itself writes: each object points at a mesh file inside the
# package, the two wide boxes at the same one, and each is placed on the plate by an item of its own. What Bambu Studio
# shows and does with an object (its name, its filament) is in a settings file of its own inside the package, and the
# filaments' colors are in another. The boxes' sizes, names, filaments and colors are arbitrary.
TWO_BOXES_PROJECT = Path(__file__).parent / "fixtures" / "two_boxes_project.3mf"

# A project that Bambu Studio's command line (version 02.09.02.65) exported from two boxes of our own, assembled into
# one object: a bar and, as a negative part, a thin slab that crosses its middle and sticks out of it on every side.
# Bambu Studio cuts a negative part away when it slices, which leaves the bar in two halves. The names, the filament's
# color and all the sizes are arbitrary.
JOINTED_BAR_PROJECT = Path(__file__).parent / "fixtures" / "jointed_bar_project.3mf"

# A project that Bambu Studio's command line (version 02.09.02.65) exported from one plain box of our own with four
# filaments to choose from, after which the two triangles of the box's top were given a paint code by hand, in the
# project's file of meshes. What each code means was checked by slicing: with "8" the box comes out in its own first
# filament and its top in the second; with "0C" the top comes out in the third, with "1C" in the fourth, and with "4",
# the box being put on the second filament, in the first. The kept file has "8". The box's size, the four colors and
# the choice of the top as the painted face are arbitrary.
PAINTED_BOX_PROJECT = Path(__file__).parent / "fixtures" / "painted_box_project.3mf"
PAINT_IN_PAINTED_BOX_PROJECT = "8"
COLORS_OF_FILAMENTS_IN_PAINTED_BOX_PROJECT = [(255, 106, 19), (10, 41, 137), (0, 174, 66), (242, 242, 242)]

# Where a Bambu Studio project keeps what tests change in copies of these: the objects on its plate, what Bambu Studio
# shows and does with them, the meshes of its first object, and the filaments with their colors.
PLATE_FILE = "3D/3dmodel.model"
SETTINGS_FILE = "Metadata/model_settings.config"
MESHES_FILE = "3D/Objects/object_1.model"
FILAMENTS_FILE = "Metadata/project_settings.config"
COLORS_IN_FILAMENTS_FILE = "filament_colour"  # spellchecker:disable-line


def files_of(project_path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(project_path) as project:
        return {name: project.read(name) for name in project.namelist()}


def write_project(files: dict[str, bytes], *, path: Path) -> None:
    with zipfile.ZipFile(path, "w") as project:
        for name, content in files.items():
            project.writestr(name, content)


def xml(content: bytes) -> ET.Element:
    return ET.fromstring(content)  # noqa: S314 # only ever given files out of this repository's own fixtures
