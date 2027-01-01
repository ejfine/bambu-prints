import copy
import json
import random
import zipfile
from collections.abc import Sequence
from pathlib import Path
from xml.etree import ElementTree as ET

import trimesh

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


# A project names its elements without a prefix and its additions with "p". Python would otherwise make prefixes up when
# it writes a changed file back, and the copies would not look like anything that Bambu Studio writes.
ET.register_namespace("", "http://schemas.microsoft.com/3dmanufacturing/core/2015/02")
ET.register_namespace("p", "http://schemas.microsoft.com/3dmanufacturing/production/2015/06")


def files_of(project_path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(project_path) as project:
        return {name: project.read(name) for name in project.namelist()}


def write_project(files: dict[str, bytes], *, path: Path) -> None:
    with zipfile.ZipFile(path, "w") as project:
        for name, content in files.items():
            project.writestr(name, content)


def xml(content: bytes) -> ET.Element:
    return ET.fromstring(content)  # noqa: S314 # only ever given files out of this repository's own fixtures


def write_painted_box_project_with_a_color_for_its_first_filament_only(color: str, *, path: Path) -> None:
    # The project keeps its other filaments, each with its color left blank: a filament that a project does not have
    # is another matter, because Bambu Studio prints nothing with it.
    files = files_of(PAINTED_BOX_PROJECT)
    filaments = json.loads(files[FILAMENTS_FILE])
    colors_left_blank = ["" for _ in filaments[COLORS_IN_FILAMENTS_FILE][1:]]
    filaments[COLORS_IN_FILAMENTS_FILE] = [color, *colors_left_blank]
    files[FILAMENTS_FILE] = json.dumps(filaments).encode()
    write_project(files, path=path)


def write_jointed_bar_project_with_other_meshes(
    *, bar: trimesh.Trimesh, slab: trimesh.Trimesh, path: Path, kind_of_slab: str = "negative_part"
) -> None:
    # The bar is the first mesh in the project's file of meshes and the slab, its negative part, the second. Each is
    # put inside the object as it is.
    files = files_of(JOINTED_BAR_PROJECT)
    settings = xml(files[SETTINGS_FILE])
    _, slab_described = settings.iterfind("object/part")
    slab_described.set("subtype", kind_of_slab)
    files[SETTINGS_FILE] = ET.tostring(settings)
    meshes = xml(files[MESHES_FILE])
    for stored, mesh in zip(meshes.iterfind(".//{*}mesh"), [bar, slab], strict=True):
        [vertices], [triangles] = stored.findall("{*}vertices"), stored.findall("{*}triangles")
        vertex_tag, triangle_tag = vertices[0].tag, triangles[0].tag
        vertices.clear()
        triangles.clear()
        for x, y, z in mesh.vertices.tolist():
            _ = ET.SubElement(vertices, vertex_tag, x=str(x), y=str(y), z=str(z))
        for first, second, third in mesh.faces.tolist():
            _ = ET.SubElement(triangles, triangle_tag, v1=str(first), v2=str(second), v3=str(third))
    files[MESHES_FILE] = ET.tostring(meshes)
    write_project(files, path=path)


def box_with_a_triangle_missing_from_its_skin(sizes: Sequence[float]) -> trimesh.Trimesh:
    # which triangle is missing makes no difference
    box = trimesh.creation.box(extents=sizes)
    all_but_one_triangle = random.sample(box.faces.tolist(), k=len(box.faces) - 1)
    return trimesh.Trimesh(vertices=box.vertices, faces=all_but_one_triangle)


def with_a_stray_triangle_floating_above_it(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    # The triangle is flat, so it encloses nothing, and it shares no corner with the mesh, which is kept as it is.
    height = float(mesh.vertices[:, 2].max()) + 1
    first_corner = len(mesh.vertices)
    vertices = [*mesh.vertices.tolist(), [0, 0, height], [1, 0, height], [0, 1, height]]
    triangles = [*mesh.faces.tolist(), [first_corner, first_corner + 1, first_corner + 2]]
    return trimesh.Trimesh(vertices=vertices, faces=triangles, process=False)


def write_two_boxes_project_with_its_tall_box_only_a_modifier(path: Path) -> None:
    # A modifier changes how whatever it crosses is printed and is not printed itself, and the tall box is all there is
    # to its object, the last one in Bambu Studio's settings file.
    files = files_of(TWO_BOXES_PROJECT)
    settings = xml(files[SETTINGS_FILE])
    [part_of_the_tall_box] = settings.findall("object")[-1].iterfind("part")
    part_of_the_tall_box.set("subtype", "modifier_part")
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)


PLATE_OF_THE_WIDE_BOXES = 1  # the only plate of the two-boxes project, where Bambu Studio's command line put all three
PLATE_OF_THE_TALL_BOX_ONCE_MOVED = 2


def write_two_boxes_project_with_its_tall_box_on_a_second_plate(path: Path) -> None:
    # Bambu Studio's settings file lists the project's plates, each with the objects that are on it, and that list is
    # what says which plate an object is on. The tall box is the last object on the two-boxes project's only plate, and
    # a second plate is added here that holds it alone. Where the box lies is left as it is, although Bambu Studio
    # lays its plates out side by side and would have moved the box along with its plate.
    files = files_of(TWO_BOXES_PROJECT)
    settings = xml(files[SETTINGS_FILE])
    [first_plate] = settings.iterfind("plate")
    second_plate = copy.deepcopy(first_plate)
    [number_of_second_plate] = second_plate.iterfind("metadata[@key='plater_id']")
    number_of_second_plate.set("value", str(PLATE_OF_THE_TALL_BOX_ONCE_MOVED))
    first_wide_box, second_wide_box, _ = second_plate.findall("model_instance")
    second_plate.remove(first_wide_box)
    second_plate.remove(second_wide_box)
    *_, tall_box = first_plate.findall("model_instance")
    first_plate.remove(tall_box)
    settings.insert(list(settings).index(first_plate) + 1, second_plate)
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)


def write_painted_box_project_placed(placement: Sequence[float], *, path: Path) -> None:
    # A placement is twelve numbers: three rows that turn and scale the object, then the move onto the plate.
    files = files_of(PAINTED_BOX_PROJECT)
    plate = xml(files[PLATE_FILE])
    [item] = plate.iterfind("{*}build/{*}item")
    item.set("transform", " ".join(str(number) for number in placement))
    files[PLATE_FILE] = ET.tostring(plate)
    write_project(files, path=path)


def write_painted_box_project_with_its_mesh_in_the_build_file(path: Path) -> None:
    # Bambu Studio has also written projects without files for their meshes. The meshes are then in the same file as the
    # objects that use them, before them, and nothing in it has an id beyond its number.
    files = files_of(PAINTED_BOX_PROJECT)
    plate, meshes = xml(files[PLATE_FILE]), xml(files[MESHES_FILE])
    [resources], [mesh] = plate.iterfind("{*}resources"), meshes.iterfind("{*}resources/{*}object")
    resources.insert(0, mesh)
    for element in plate.iter():
        for addition in [name for name in element.attrib if name.endswith(("}path", "}UUID"))]:
            del element.attrib[addition]
    files[PLATE_FILE] = ET.tostring(plate)
    del files[MESHES_FILE]
    write_project(files, path=path)


def write_painted_box_project_with_a_bare_mesh_on_its_plate(path: Path) -> None:
    # A 3MF can put a mesh on the plate as it is, without an object that lists it among its parts. Bambu Studio never
    # writes that, but other programs do.
    write_painted_box_project_with_its_mesh_in_the_build_file(path)
    files = files_of(path)
    plate, settings = xml(files[PLATE_FILE]), xml(files[SETTINGS_FILE])
    [resources], [item] = plate.iterfind("{*}resources"), plate.iterfind("{*}build/{*}item")
    mesh, object_that_lists_it = resources
    resources.remove(object_that_lists_it)
    item.set("objectid", mesh.attrib["id"])
    [described] = settings.iterfind("object")
    described.set("id", mesh.attrib["id"])
    files[PLATE_FILE] = ET.tostring(plate)
    files[SETTINGS_FILE] = ET.tostring(settings)
    write_project(files, path=path)
