"""Read the parts of a 3MF or STL model as they will be printed.

`read_parts(model_path)` gives one `Part` for each thing that would come off the printer's plate: its name, its
pieces (the separate bodies it is made of, each a mesh where the file places it, with the color of each of its
triangles where the file says), how many negative parts were cut away from it, and how many fragments were left out
of it. A module in this package that needs to know what a model file
really holds imports this module instead of reading the file itself:

    from bambu_prints import model_as_printed

    for part in model_as_printed.read_parts(model_path):
        for piece in part.pieces: ...

`as_manifold(piece)` hands a piece to manifold3d, for the exact measurements that library offers.

In every file, a mesh is split into the bodies that its triangles form edge to edge. A body that encloses no volume is
a fragment: a scrap left in the mesh by whatever made it, which no printer would print and which keeps a mesh from
being cut. Fragments are counted and left out.

A plain 3MF or an STL is otherwise taken as trimesh reads it, one part for each mesh the file places. A project saved
by Bambu Studio takes more, because Bambu Studio keeps what it shows and what it does to a model in a settings file of
its own inside the 3MF, where a mesh reader does not look:

- Each object on the plate is one part, under the name Bambu Studio shows for it, made of the object's normal parts.
- A negative part is not a part. Bambu Studio cuts it away from its object when it slices, so it is cut away here,
  and the pieces are what the cut leaves. That is how the gaps of a jointed toy are made, and without it the toy
  reads as one solid block.
- Modifiers and support blockers and enforcers change how an object is printed, not its shape, so they are left out.
- A triangle has the color of its filament: the one painted onto it, else the one its part names, else its object's,
  else the first. The colors of the filaments are in a settings file of the project, and a project without that file
  gives no colors. A triangle that a cut leaves keeps the color it had, and what a negative part lays bare has the
  color of the part's own filament.
"""

import json
import zipfile
from typing import NamedTuple
from xml.etree import ElementTree as ET

import manifold3d
import numpy as np
import trimesh
from numpy.typing import NDArray

BAMBU_STUDIO_SETTINGS = "Metadata/model_settings.config"
BAMBU_STUDIO_PLATE = "3D/3dmodel.model"
BAMBU_STUDIO_FILAMENTS = "Metadata/project_settings.config"
# In cubic millimeters. The scraps that downloaded models carry in their meshes are bent by a hair and enclose a few
# hundredths of this; the smallest blob a printer can lay down holds ten thousand times more.
VOLUME_OF_NOTHING = 1e-6


class Piece(NamedTuple):
    mesh: trimesh.Trimesh
    colors: NDArray[np.uint8] | None


class _Body(NamedTuple):
    mesh: trimesh.Trimesh
    triangles: NDArray[np.intp]  # which triangles of the mesh it was split from make it up, in its own order


class _Solid(NamedTuple):
    mesh: trimesh.Trimesh
    filaments: NDArray[np.int64]  # the filament of each triangle
    filament_inside: int


class Part(NamedTuple):
    name: str
    pieces: list[Piece]
    negative_parts: int
    fragments: int


def _xml_in(project: zipfile.ZipFile, *, file_name: str) -> ET.Element:
    # Python's own XML reader is safe on a file from a stranger: it fetches nothing that the file refers to, and it
    # stops entities that expand without end.
    return ET.fromstring(project.read(file_name))  # noqa: S314 # explained above


def _paint_on_triangles(project: zipfile.ZipFile, *, component: ET.Element) -> list[str]:
    # A component names the file its mesh is in, unless the mesh is in the plate's own file, where the component is.
    files_named = [value for key, value in component.attrib.items() if key.endswith("}path")]
    file_name = [*files_named, BAMBU_STUDIO_PLATE][0]
    paint_by_mesh: dict[str, list[str]] = {}
    paint: list[str] = []
    with project.open(file_name.lstrip("/")) as meshes_file:
        for _, element in ET.iterparse(meshes_file):  # noqa: S314 # the reader that _xml_in explains
            if element.tag.endswith("}triangle"):
                code = ""
                if "paint_color" in element.attrib:
                    code = element.attrib["paint_color"]
                paint.append(code)
            elif element.tag.endswith("}object"):
                paint_by_mesh[element.attrib["id"]] = paint
                paint = []
            element.clear()
    return paint_by_mesh[component.attrib["objectid"]]


def _filament_of_triangle(paint: str, *, filament_of_part: int) -> int:
    # Bambu Studio writes the paint on a whole triangle as "4" for the first filament and "8" for the second, and from
    # the third filament on as a hexadecimal digit that counts on from the third, followed by "C". Slicing a box
    # painted with "4", "8", "0C" and "1C" in turn showed the first four. A triangle split between colors gets a longer
    # code, written from its last part back to how it is split, so every code starts with one whole part, "0" for a
    # part that is not painted, and that part's filament is the one read here.
    if paint == "":
        return filament_of_part
    if paint[1:2] == "C":
        return 3 + int(paint[0], 16)
    if paint[0] == "0":
        return filament_of_part
    return int(paint[0], 16) // 4


def _placement(placed: ET.Element) -> NDArray[np.float64]:
    # 3MF writes a placement as twelve numbers: three rows that turn and scale, then one that moves.
    matrix = np.eye(4)
    matrix[:3] = np.array(placed.attrib["transform"].split(), dtype=np.float64).reshape(4, 3).T
    return matrix


def _encloses_a_volume(body: trimesh.Trimesh) -> bool:
    # Measured from one of the body's own points, so that a flat scrap comes to nothing wherever it lies.
    corners = body.vertices[body.faces] - body.vertices[0]
    volume = abs(float(np.sum(np.cross(corners[:, 0], corners[:, 1]) * corners[:, 2]))) / 6
    if volume > VOLUME_OF_NOTHING:
        return True
    return False


def _bodies(mesh: trimesh.Trimesh) -> tuple[list[_Body], int]:
    bodies: list[_Body] = []
    fragments = 0
    joined_edge_to_edge = trimesh.graph.face_adjacency(faces=mesh.faces)
    body_of_each_triangle = trimesh.graph.connected_component_labels(joined_edge_to_edge, node_count=len(mesh.faces))
    for number in np.unique(body_of_each_triangle):
        triangles = np.flatnonzero(body_of_each_triangle == number)
        body = trimesh.Trimesh(vertices=mesh.vertices, faces=mesh.faces[triangles])
        if _encloses_a_volume(body):
            bodies.append(_Body(mesh=body, triangles=triangles))
        else:
            fragments += 1
    return bodies, fragments


def as_manifold(mesh: trimesh.Trimesh) -> manifold3d.Manifold:
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    return manifold3d.Manifold(manifold3d.Mesh64(vertices, np.asarray(mesh.faces, dtype=np.uint64)))


def _cut(solid: _Solid, *, cutters: list[trimesh.Trimesh]) -> list[_Solid]:
    # manifold3d says which triangle of the solid each triangle left by the cut was part of, once the solid's triangles
    # are numbered and the solid has an id of its own to tell them from the cutters' by.
    own_id = manifold3d.Manifold.reserve_ids(1)
    remaining = manifold3d.Manifold(
        manifold3d.Mesh64(
            np.asarray(solid.mesh.vertices, dtype=np.float64),
            np.asarray(solid.mesh.faces, dtype=np.uint64),
            run_original_id=np.array([own_id], dtype=np.uint32),
            face_id=np.arange(len(solid.mesh.faces), dtype=np.uint64),
        )
    )
    for cutter in cutters:
        remaining -= as_manifold(cutter)
    left: list[_Solid] = []
    for piece in remaining.decompose():
        cut = piece.to_mesh64()
        # What a cutter lays bare is the inside of the part, which is printed in the part's own filament.
        filaments = np.full(len(cut.tri_verts), solid.filament_inside, dtype=np.int64)
        for run, original_id in enumerate(cut.run_original_id):
            if original_id == own_id:
                of_the_solid = slice(cut.run_index[run] // 3, cut.run_index[run + 1] // 3)
                filaments[of_the_solid] = solid.filaments[cut.face_id[of_the_solid]]
        mesh = trimesh.Trimesh(vertices=cut.vert_properties, faces=cut.tri_verts)
        left.append(_Solid(mesh=mesh, filaments=filaments, filament_inside=solid.filament_inside))
    return left


def _parts_of_bambu_studio_project(project: zipfile.ZipFile, *, scene: trimesh.Scene) -> list[Part]:
    settings = _xml_in(project, file_name=BAMBU_STUDIO_SETTINGS)
    plate = _xml_in(project, file_name=BAMBU_STUDIO_PLATE)
    # trimesh calls a mesh that a file leaves unnamed by its number in the file, which is also how the plate and the
    # settings file refer to it. The meshes are taken as stored, because the plate says where each one goes. trimesh
    # does not declare what a scene's geometry holds, so nothing is assumed about it and each mesh is checked to be one.
    stored: dict[object, object] = scene.geometry
    meshes = {number: mesh for number, mesh in stored.items() if isinstance(mesh, trimesh.Trimesh)}
    colors_of_filaments = None
    if BAMBU_STUDIO_FILAMENTS in project.namelist():
        # A color is written as "#" and two hexadecimal digits each for red, green and blue.
        written = json.loads(project.read(BAMBU_STUDIO_FILAMENTS))["filament_colour"]  # spellchecker:disable-line
        colors_of_filaments = np.array([list(bytes.fromhex(color[1:7])) for color in written], dtype=np.uint8)
    parts: list[Part] = []
    for item in plate.iterfind("{*}build/{*}item"):
        described = f"object[@id='{item.attrib['objectid']}']"
        [name] = [entry.attrib["value"] for entry in settings.iterfind(f"{described}/metadata[@key='name']")]
        filaments_of_object = [
            entry.attrib["value"] for entry in settings.iterfind(f"{described}/metadata[@key='extruder']")
        ]
        solids: list[_Solid] = []
        fragments = 0
        cutters: list[trimesh.Trimesh] = []
        # Both lists name a mesh once for every place the object uses it, in the same order, so a mesh used several
        # times, as one cutter is for every joint of a jointed toy, can only be told apart by its position.
        components = plate.iterfind(f"{{*}}resources/{{*}}{described}/{{*}}components/{{*}}component")
        for component, part_described in zip(components, settings.iterfind(f"{described}/part"), strict=True):
            kind = part_described.attrib["subtype"]
            unplaced = meshes[component.attrib["objectid"]]
            # The component's placement puts the mesh inside its object, and the item's then puts the object on the plate.
            placed = unplaced.copy().apply_transform(_placement(item) @ _placement(component))
            if kind == "normal_part":
                filaments_of_part = [
                    entry.attrib["value"] for entry in part_described.iterfind("metadata[@key='extruder']")
                ]
                # A part's own filament goes before its object's, and Bambu Studio prints with the first filament
                # what names none.
                filament = int([*filaments_of_part, *filaments_of_object, "1"][0])
                filaments = np.fromiter(
                    (
                        _filament_of_triangle(paint, filament_of_part=filament)
                        for paint in _paint_on_triangles(project, component=component)
                    ),
                    dtype=np.int64,
                )
                bodies, strays = _bodies(placed)
                solids += [
                    _Solid(mesh=body.mesh, filaments=np.take(filaments, body.triangles), filament_inside=filament)
                    for body in bodies
                ]
                fragments += strays
            elif kind == "negative_part":
                cutters.append(placed)
        if len(cutters) > 0:
            solids = [left for solid in solids for left in _cut(solid, cutters=cutters)]
        pieces: list[Piece] = []
        for solid in solids:
            colors = None
            if colors_of_filaments is not None:
                colors = colors_of_filaments[solid.filaments - 1]
            pieces.append(Piece(mesh=solid.mesh, colors=colors))
        parts.append(Part(name=name, pieces=pieces, negative_parts=len(cutters), fragments=fragments))
    return parts


def read_parts(model_path: str) -> list[Part]:
    scene = trimesh.load_scene(model_path)
    if zipfile.is_zipfile(model_path):
        with zipfile.ZipFile(model_path) as project:
            if BAMBU_STUDIO_SETTINGS in project.namelist():
                return _parts_of_bambu_studio_project(project, scene=scene)
    # dump() gives each mesh moved to where the file places it. A 3MF or an STL holds nothing but meshes; the check is
    # there for the type checker, which cannot know that.
    parts: list[Part] = []
    for mesh in [placed for placed in scene.dump() if isinstance(placed, trimesh.Trimesh)]:
        bodies, fragments = _bodies(mesh)
        pieces = [Piece(mesh=body.mesh, colors=None) for body in bodies]
        parts.append(Part(name=mesh.metadata["name"], pieces=pieces, negative_parts=0, fragments=fragments))
    return parts
