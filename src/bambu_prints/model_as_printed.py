"""Read the parts of a 3MF or STL model as they will be printed.

`read_parts(model_path)` gives one `Part` for each thing that would come off the printer's plate: its name, which
plate it is on where the file has plates, its pieces (the separate bodies it is made of, each a mesh where the file
places it, with the filament of each of its triangles and the colors of the filaments where the file says), how many
negative parts were cut away from it, and how many fragments were left out of it. A part of a Bambu Studio project also
says which object of the project it is and where the project places that, for code that changes the project. A part
that holds nothing printable, such as an object made only of a modifier, has no pieces. A module in this package that
needs to know what a model file really holds imports this module instead of reading the file itself:

    from bambu_prints import model_as_printed

    for part in model_as_printed.read_parts(model_path):
        for piece in part.pieces: ...

`as_manifold(piece)` hands a piece to manifold3d, for the exact measurements that library offers.

In every file, a mesh is split into the bodies that its triangles form edge to edge. A body that encloses no volume is
a fragment: a scrap left in the mesh by whatever made it, which no printer would print and which keeps a mesh from
being cut. So are two kinds of scrap that sit on a body's skin: a triangle that names one corner twice, and a flap of
two triangles on the same three corners that face opposite ways. Fragments are counted and left out.

What is left is united. Bodies that overlap or meet over an area are printed as one piece, so they are one piece here,
and a hollow, which a mesh holds as a skin of its own that faces inward, stays with the body around it. What the union
leaves apart are the pieces. Bodies that meet only along an edge or at a corner are left apart. A skin with a hole in
it, or with a triangle that faces the wrong way, is no solid, and one such body keeps its whole part from being united:
all the bodies of that part are its pieces as they are, even where they touch.

A plain 3MF or an STL is otherwise taken as trimesh reads it, one part for each mesh the file places. A project saved
by Bambu Studio takes more, because Bambu Studio keeps what it shows and what it does to a model in a settings file of
its own inside the 3MF, where a mesh reader does not look:

- Each object on a plate is one part, under the name Bambu Studio shows for it, made of the object's normal parts. A
  project can hold several plates, each printed as a job of its own. They are numbered from 1, and the settings file
  lists the objects on each.
- A negative part is not a part. Bambu Studio cuts it away from its object when it slices, so it is cut away here,
  without the fragments its mesh carries, and the pieces are what the cut leaves. That is how the gaps of a jointed
  toy are made, and without it the toy reads as one solid block. A body that is no solid stays uncut, and so does a
  part whose negative part is none, which `left_uncut` says.
- Where two normal parts of an object overlap, Bambu Studio prints the later one, so it has its own filament there.
  What the later one takes out of those before it leaves its fragments out as well.
- Modifiers and support blockers and enforcers change how an object is printed, not its shape, so they are left out.
- A triangle has the color of its filament: the one painted onto it, else the one its part names, else its object's,
  else the first. Naming filament 0 is naming none. The colors of the filaments are in a settings file of the project,
  which can be missing or hold no color for a filament that is used. A triangle that a cut leaves keeps the color it
  had, and what a negative part lays bare has the color of the part's own filament.
- That settings file holds one color for each filament the project has. Bambu Studio prints nothing with a filament
  beyond them: paint for one is no paint, and a part that is left on one, by its own naming or its object's, is
  printed with the first filament. A project without the file does not say how many filaments it has.
"""

import contextlib
import json
import math
import re
import zipfile
from collections.abc import Iterator
from typing import NamedTuple
from xml.etree import ElementTree as ET

import manifold3d
import numpy as np
import trimesh
from numpy.typing import NDArray

BAMBU_STUDIO_SETTINGS = "Metadata/model_settings.config"
BAMBU_STUDIO_BUILD = "3D/3dmodel.model"  # every object of the project and where it is placed, whichever plate it is on
BAMBU_STUDIO_FILAMENTS = "Metadata/project_settings.config"
# In cubic millimeters. The scraps that downloaded models carry in their meshes are bent by a hair and enclose a few
# hundredths of this; the smallest blob a printer can lay down holds ten thousand times more.
VOLUME_OF_NOTHING = 1e-6


class Piece(NamedTuple):
    mesh: trimesh.Trimesh
    filaments: NDArray[np.int64] | None  # the filament of each triangle, counted from 1
    colors_of_filaments: dict[int, NDArray[np.uint8]]  # red, green and blue of each filament the file has a color for


class _Body(NamedTuple):
    mesh: trimesh.Trimesh
    triangles: NDArray[np.intp]  # which triangles of the mesh it was split from make it up, in its own order


class _Solid(NamedTuple):
    mesh: trimesh.Trimesh
    filaments: NDArray[np.int64]  # the filament of each triangle
    filament_inside: int


class ProjectObject(NamedTuple):
    number: str  # what the files of the project call the object by
    placement: NDArray[np.float64]  # the 4 by 4 matrix that takes a point of the object to its place on the plate


class Part(NamedTuple):
    name: str
    project_object: ProjectObject | None  # what the part is inside a Bambu Studio project, for code that changes one
    plate: int | None  # which plate of a Bambu Studio project it is on, counted from 1
    pieces: list[Piece]
    negative_parts: int
    fragments: int
    left_uncut: bool  # whether a hole in the skin of a negative part kept the negative parts from being cut away


def _xml_in(project: zipfile.ZipFile, *, file_name: str) -> ET.Element:
    # Python's own XML reader is safe on a file from a stranger: it fetches nothing that the file refers to, and it
    # stops entities that expand without end.
    return ET.fromstring(project.read(file_name))  # noqa: S314 # explained above


def _paint_on_triangles(project: zipfile.ZipFile, *, component: ET.Element) -> list[str]:
    # A component names the file its mesh is in, unless the mesh is in the build file itself, where the component is.
    files_named = [value for key, value in component.attrib.items() if key.endswith("}path")]
    file_name = [*files_named, BAMBU_STUDIO_BUILD][0]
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


def _in_flaps(faces: NDArray[np.int64], *, painted: NDArray[np.bool]) -> NDArray[np.bool]:
    """Say for each triangle whether it is one side of a flap.

    A flap is two triangles on the same three corners that face opposite ways. Between them they enclose nothing, and
    each of their edges is shared by more than two triangles, which keeps the triangles around them from being joined
    edge to edge: a triangle of a body's skin with a flap lying on it would come loose from the body and leave a hole
    in it. Where more than two triangles are on the same corners, each one that faces one way makes a flap with one
    that faces the other way, and those left over are no flap. Painted triangles are the last to be taken for one,
    because a flap is a scrap and paint is on the skin.
    """
    # A triangle passes its corners in rising order or in falling order, whichever of them it names first, and that
    # says which way it faces.
    first, second, third = faces[:, 0], faces[:, 1], faces[:, 2]
    rises_from_first = (first < second) & (second < third)
    rises_from_second = (second < third) & (third < first)
    rises_from_third = (third < first) & (first < second)
    rising = rises_from_first | rises_from_second | rises_from_third
    _, corners_of = np.unique(np.sort(faces, axis=1), axis=0, return_inverse=True)
    flaps_on_corners = np.minimum(np.bincount(corners_of, weights=rising), np.bincount(corners_of, weights=~rising))
    # A triangle is in a flap when fewer triangles on its corners that face its way come before it than there are flaps
    # on those corners.
    kind = corners_of * 2 + rising.astype(np.int64)
    unpainted_first_in_each_kind = kind * 2 + painted.astype(np.int64)
    in_order = np.argsort(unpainted_first_in_each_kind, kind="stable")
    of_its_kind_before_it = np.empty(len(kind), dtype=np.intp)
    of_its_kind_before_it[in_order] = np.arange(len(kind)) - np.searchsorted(kind[in_order], kind[in_order])
    return of_its_kind_before_it < flaps_on_corners[corners_of]


def _bodies(mesh: trimesh.Trimesh, *, painted: NDArray[np.bool]) -> tuple[list[_Body], int]:
    # A triangle that names one of its corners twice is only a line. Like a flap, it encloses nothing and keeps the
    # triangles on either side of it from being joined, because it names the edge between its two corners twice over.
    faces = mesh.faces
    is_line = (faces[:, 0] == faces[:, 1]) | (faces[:, 1] == faces[:, 2]) | (faces[:, 2] == faces[:, 0])
    in_flaps = _in_flaps(faces, painted=painted)
    kept = np.flatnonzero(~is_line & ~in_flaps)
    bodies: list[_Body] = []
    fragments = int(np.count_nonzero(is_line)) + int(np.count_nonzero(in_flaps)) // 2
    joined_edge_to_edge = trimesh.graph.face_adjacency(faces=mesh.faces[kept])
    body_of_each_triangle = trimesh.graph.connected_component_labels(joined_edge_to_edge, node_count=len(kept))
    for number in np.unique(body_of_each_triangle):
        triangles = kept[body_of_each_triangle == number]
        body = trimesh.Trimesh(vertices=mesh.vertices, faces=mesh.faces[triangles])
        if _encloses_a_volume(body):
            bodies.append(_Body(mesh=body, triangles=triangles))
        else:
            fragments += 1
    return bodies, fragments


def _without_scraps(mesh: trimesh.Trimesh, *, bodies: list[_Body]) -> trimesh.Trimesh:
    # The bodies stay in one mesh, because a hollow is a skin of its own and is one only beside the skin around it.
    in_a_body = np.zeros(len(mesh.faces), dtype=np.bool)
    for body in bodies:
        in_a_body[body.triangles] = True
    return trimesh.Trimesh(vertices=mesh.vertices, faces=mesh.faces[in_a_body])


def as_manifold(mesh: trimesh.Trimesh) -> manifold3d.Manifold:
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    return manifold3d.Manifold(manifold3d.Mesh64(vertices, np.asarray(mesh.faces, dtype=np.uint64)))


def _fused(solids: list[_Solid]) -> list[tuple[trimesh.Trimesh, NDArray[np.int64]]]:
    # A union joins the solids that touch or overlap, and what it leaves apart is what comes off the plate in pieces,
    # each given here with the filament of each of its triangles. manifold3d says which triangle a triangle of a piece
    # was part of, once the triangles of all the solids are numbered in one row.
    if len(solids) == 0:
        return []
    filaments = np.concatenate([solid.filaments for solid in solids])
    first_corners = np.cumsum([0, *(len(solid.mesh.vertices) for solid in solids)])
    # The skins of all the solids are read together, because a hollow is a skin of its own that faces inward, and taken
    # for a solid by itself it would fill the hollow and swallow whatever lies loose in it. Read together and taken
    # apart again, each body comes with the hollows inside it.
    all_skins = manifold3d.Mesh64(
        np.concatenate([np.asarray(solid.mesh.vertices, dtype=np.float64) for solid in solids]),
        np.concatenate(
            [
                np.asarray(solid.mesh.faces, dtype=np.uint64) + first_corner
                for solid, first_corner in zip(solids, first_corners, strict=False)
            ]
        ),
        face_id=np.arange(len(filaments), dtype=np.uint64),
    )
    try:
        skins = manifold3d.Manifold(all_skins)
    except manifold3d.ManifoldError:
        # A mesh with a hole in its skin is no solid to manifold3d, so it cannot be united and stays as its bodies.
        return [(solid.mesh, solid.filaments) for solid in solids]
    pieces: list[tuple[trimesh.Trimesh, NDArray[np.int64]]] = []
    for piece in manifold3d.Manifold.batch_boolean(skins.decompose(), manifold3d.OpType.Add).decompose():
        fused = piece.to_mesh64()
        # Taken as manifold3d gives it. Where two bodies meet along an edge only, it keeps their corners apart although
        # they share a place, and trimesh, left to tidy up, would merge them and leave four triangles on that edge.
        # The arrays are copied, because manifold3d's own live inside its mesh, which a piece would then keep from
        # ever being let go.
        mesh = trimesh.Trimesh(vertices=np.array(fused.vert_properties), faces=np.array(fused.tri_verts), process=False)
        # A cutter wholly inside a hollow cuts nothing away and leaves two skins back to back where it was.
        if _encloses_a_volume(mesh):
            pieces.append((mesh, filaments[fused.face_id]))
    return pieces


def _cut(solid: _Solid, *, cutters: list[trimesh.Trimesh]) -> list[_Solid]:
    # manifold3d says which triangle of the solid each triangle left by the cut was part of, once the solid's triangles
    # are numbered and the solid has an id of its own to tell them from the cutters' by.
    own_id = manifold3d.Manifold.reserve_ids(1)
    skin = manifold3d.Mesh64(
        np.asarray(solid.mesh.vertices, dtype=np.float64),
        np.asarray(solid.mesh.faces, dtype=np.uint64),
        run_original_id=np.array([own_id], dtype=np.uint32),
        face_id=np.arange(len(solid.mesh.faces), dtype=np.uint64),
    )
    try:
        remaining = manifold3d.Manifold(skin)
    except manifold3d.ManifoldError:
        # A skin with a hole does not say what is inside it, so nothing can be cut away from it.
        return [solid]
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


def _colors_of_filaments(project: zipfile.ZipFile) -> dict[int, NDArray[np.uint8]]:
    if BAMBU_STUDIO_FILAMENTS not in project.namelist():
        return {}
    written = json.loads(project.read(BAMBU_STUDIO_FILAMENTS))["filament_colour"]  # spellchecker:disable-line
    colors: dict[int, NDArray[np.uint8]] = {}
    for filament, color in enumerate(written, 1):
        # A color is written as "#" and two hexadecimal digits each for red, green and blue, and can go on from there.
        if re.match("#[0-9A-Fa-f]{6}", color) is not None:
            colors[filament] = np.frombuffer(bytes.fromhex(color[1:7]), dtype=np.uint8)
    return colors


def _number_of_filaments(project: zipfile.ZipFile) -> float:
    # A project that comes without its file of filaments does not say how many it has, so any number can be one of them.
    if BAMBU_STUDIO_FILAMENTS not in project.namelist():
        return math.inf
    return len(json.loads(project.read(BAMBU_STUDIO_FILAMENTS))["filament_colour"])  # spellchecker:disable-line


def _plate_of_each_object(settings: ET.Element) -> dict[str, int]:
    # The settings file lists the project's plates by number, each with the objects that are on it.
    plate_of_object: dict[str, int] = {}
    for listed_plate in settings.iterfind("plate"):
        [number] = [entry.attrib["value"] for entry in listed_plate.iterfind("metadata[@key='plater_id']")]
        for object_on_it in listed_plate.iterfind("model_instance/metadata[@key='object_id']"):
            plate_of_object[object_on_it.attrib["value"]] = int(number)
    return plate_of_object


def _filaments_named(entries: Iterator[ET.Element]) -> list[int]:
    # Filaments are counted from 1, and an entry that says 0 leaves the choice open, as if it were not there.
    return [int(entry.attrib["value"]) for entry in entries if entry.attrib["value"] != "0"]


def _parts_of_bambu_studio_project(project: zipfile.ZipFile, *, scene: trimesh.Scene) -> list[Part]:
    settings = _xml_in(project, file_name=BAMBU_STUDIO_SETTINGS)
    build = _xml_in(project, file_name=BAMBU_STUDIO_BUILD)
    # trimesh calls a mesh that a file leaves unnamed by its number in the file, which is also how the build file and
    # the settings file refer to it. The meshes are taken as stored, because the build file says where each one goes.
    # trimesh does not declare what a scene's geometry holds, so nothing is assumed about it and each mesh is checked
    # to be one.
    stored: dict[object, object] = scene.geometry
    meshes = {number: mesh for number, mesh in stored.items() if isinstance(mesh, trimesh.Trimesh)}
    colors_of_filaments = _colors_of_filaments(project)
    number_of_filaments = _number_of_filaments(project)
    plate_of_object = _plate_of_each_object(settings)
    parts: list[Part] = []
    for item in build.iterfind("{*}build/{*}item"):
        described = f"object[@id='{item.attrib['objectid']}']"
        [name] = [entry.attrib["value"] for entry in settings.iterfind(f"{described}/metadata[@key='name']")]
        filaments_of_object = _filaments_named(settings.iterfind(f"{described}/metadata[@key='extruder']"))
        solids: list[_Solid] = []
        fragments = 0
        cutters: list[trimesh.Trimesh] = []
        # Both lists name a mesh once for every place the object uses it, in the same order, so a mesh used several
        # times, as one cutter is for every joint of a jointed toy, can only be told apart by its position.
        components = build.iterfind(f"{{*}}resources/{{*}}{described}/{{*}}components/{{*}}component")
        for component, part_described in zip(components, settings.iterfind(f"{described}/part"), strict=True):
            kind = part_described.attrib["subtype"]
            unplaced = meshes[component.attrib["objectid"]]
            # The component's placement puts the mesh inside its object, and the item's then puts the object on its
            # plate.
            placed = unplaced.copy().apply_transform(_placement(item) @ _placement(component))
            if kind == "normal_part":
                filaments_of_part = _filaments_named(part_described.iterfind("metadata[@key='extruder']"))
                # A part's own filament goes before its object's, and Bambu Studio prints with the first filament
                # what names none, and what ends up on one that the project does not have.
                filament = [*filaments_of_part, *filaments_of_object, 1][0]
                if filament > number_of_filaments:
                    filament = 1
                paint = _paint_on_triangles(project, component=component)
                filaments = np.fromiter(
                    (_filament_of_triangle(code, filament_of_part=filament) for code in paint), dtype=np.int64
                )
                # Bambu Studio prints a triangle painted for a filament that the project does not have as if it were
                # not painted.
                filaments[filaments > number_of_filaments] = filament
                bodies, strays = _bodies(placed, painted=np.array([code != "" for code in paint], dtype=np.bool))
                # Where parts overlap, Bambu Studio prints the later one, so it takes its place out of those before it.
                # One whose skin has a hole is no solid that could do so, and the parts before it stay whole.
                place_of_the_later_one = _without_scraps(placed, bodies=bodies)
                with contextlib.suppress(manifold3d.ManifoldError):
                    solids = [left for solid in solids for left in _cut(solid, cutters=[place_of_the_later_one])]
                solids += [
                    _Solid(mesh=body.mesh, filaments=np.take(filaments, body.triangles), filament_inside=filament)
                    for body in bodies
                ]
                fragments += strays
            elif kind == "negative_part":
                bodies, _ = _bodies(placed, painted=np.zeros(len(placed.faces), dtype=np.bool))
                cutters.append(_without_scraps(placed, bodies=bodies))
        left_uncut = False
        if len(cutters) > 0:
            try:
                solids = [left for solid in solids for left in _cut(solid, cutters=cutters)]
            except manifold3d.ManifoldError:
                left_uncut = True
        pieces: list[Piece] = []
        for mesh, filaments_of_piece in _fused(solids):
            pieces.append(Piece(mesh=mesh, filaments=filaments_of_piece, colors_of_filaments=colors_of_filaments))
        # A project that something other than Bambu Studio wrote can come without the list of plates.
        plate = None
        if item.attrib["objectid"] in plate_of_object:
            plate = plate_of_object[item.attrib["objectid"]]
        parts.append(
            Part(
                name=name,
                project_object=ProjectObject(number=item.attrib["objectid"], placement=_placement(item)),
                plate=plate,
                pieces=pieces,
                negative_parts=len(cutters),
                fragments=fragments,
                left_uncut=left_uncut,
            )
        )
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
        bodies, fragments = _bodies(mesh, painted=np.zeros(len(mesh.faces), dtype=np.bool))
        # The file names no filaments, so the ones given here only stand in for them and are left out of the pieces.
        solids = [
            _Solid(mesh=body.mesh, filaments=np.ones(len(body.mesh.faces), dtype=np.int64), filament_inside=1)
            for body in bodies
        ]
        pieces = [Piece(mesh=fused, filaments=None, colors_of_filaments={}) for fused, _ in _fused(solids)]
        parts.append(
            Part(
                name=mesh.metadata["name"],
                project_object=None,
                plate=None,
                pieces=pieces,
                negative_parts=0,
                fragments=fragments,
                left_uncut=False,
            )
        )
    return parts
