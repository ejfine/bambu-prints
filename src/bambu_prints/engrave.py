"""Engrave a word into a part of a Bambu Studio project, and keep everything else the project holds.

`uv run python -m bambu_prints.engrave PROJECT.3mf NEW.3mf TEXT --side top --font FILE` writes a copy of the project in
which the text is cut into the top of its part, in the letters of a font file. The project itself is not changed.

- `--side top` or `--side bottom` has to be given. Text on the underside is mirrored, so that it reads from below.
- `--part NAME` names the part to engrave, in a project that holds several.
- `--piece N` names one of its pieces, which are numbered from the largest down. Pieces of one size are numbered from the
  left, and where they start equally far left, from the front.
- `--at=X,Y` says how far to the right of the middle of that piece and how far behind it the middle of the text goes, in
  millimeters, as the reader sees it. The equals sign is needed where X is negative.
- `--angle A` turns the text to the left by so many degrees, as the reader sees it.

The text is added as one more negative part of the object, which Bambu Studio cuts away when it slices, as it does with
the joints of a jointed toy. That leaves the joints, painted colors, filaments and settings of the project as they are,
all of which are lost when a changed mesh is saved as a model of its own.
"""

import argparse
import functools
import math
import re
import zipfile
from pathlib import Path
from typing import NamedTuple
from typing import override

import manifold3d
import numpy as np
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from numpy.typing import NDArray

from bambu_prints import model_as_printed

LETTER_HEIGHT_MM = 6
DEPTH_WHEN_NONE_GIVEN_MM = 0.8
# How far the letters stick out of the part, so that no skin as thin as a rounding error is left over them.
REACH_OUT_OF_THE_PART_MM = 1
WALL_MM = 0.8  # what has to stay around a letter, two lines of the printer's 0.4 mm nozzle
FLOOR_MM = 0.4  # what has to stay under a letter, two print layers
ROUGHNESS_MM = 0.1  # how uneven a surface may be, half a print layer; what is this close under it is not looked at
SOLID_ENOUGH = 0.99  # the share of a letter that has to be on one piece
DEEP_ENOUGH = 0.85  # the share of a letter's depth that has to be left where the surface is uneven
SCRATCH = 0.01  # the share of a letter that it may take out of other pieces, which nobody would see

LINES_PER_CURVE = 8  # in a letter 6 mm high, these stay within about a hundredth of a millimeter of a round curve

type Point = tuple[float, float]


class _OutlinePen(BasePen):
    def __init__(self, font: TTFont) -> None:
        super().__init__(font.getGlyphSet())
        self.contours: list[list[Point]] = []

    @override
    def _moveTo(self, pt: Point) -> None:
        self.contours.append([pt])

    @override
    def _lineTo(self, pt: Point) -> None:
        self.contours[-1].append(pt)

    @override
    def _curveToOne(self, pt1: Point, pt2: Point, pt3: Point) -> None:
        start, first_pull, second_pull, end = np.array([self.contours[-1][-1], pt1, pt2, pt3], dtype=np.float64)
        for step in range(1, LINES_PER_CURVE + 1):
            done = step / LINES_PER_CURVE
            left = 1 - done
            x, y = left**3 * start + 3 * left**2 * done * first_pull + 3 * left * done**2 * second_pull + done**3 * end
            self.contours[-1].append((x, y))


class _Text(NamedTuple):
    words: str
    font: TTFont
    side: str  # of the part, "top" or "bottom"
    place: Point  # of its middle, measured from the middle of the piece as the reader sees it
    depth: float  # in millimeters
    angle: float  # by which it is turned to the left, in degrees as the reader sees it


class _Fit(NamedTuple):
    piece: int  # the number of the piece that holds most of the letter
    solid: float  # the share of the letter, with the walls and the floor it needs, that this piece fills
    cut: float  # what the letter takes out of this piece, as a share of its area times its depth
    cut_from_others: dict[int, float]  # the same for every other piece, by its number


class _LetterNotOnOnePieceError(SystemExit):
    def __init__(self, character: str, *, words: str, share: float) -> None:
        super().__init__(
            f"The letter {character} in {words} is not on solid material of one piece: {share:.0%} of it is, "
            f"with the {WALL_MM} mm that have to stay around it and the {FLOOR_MM} mm under it. Move the text or make it "
            "smaller."
        )


class _LetterCutsAnotherPieceError(SystemExit):
    def __init__(self, character: str, *, words: str, piece_number: int) -> None:
        super().__init__(
            f"The letter {character} in {words} would also cut into piece {piece_number}, which is too close to the "
            "surface it goes into. Move the text."
        )


class _LetterTooShallowError(SystemExit):
    def __init__(self, character: str, *, text: _Text, share: float) -> None:
        super().__init__(
            f"The letter {character} in {text.words} would come out too shallow, because the surface under it is "
            f"uneven: {share:.0%} of the {text.depth:g} mm asked for. Move the text or engrave it deeper."
        )


def _together(outlines: list[manifold3d.CrossSection]) -> manifold3d.CrossSection:
    return manifold3d.CrossSection.batch_boolean(outlines, manifold3d.OpType.Add)


def _letters(words: str, *, font: TTFont) -> list[manifold3d.CrossSection]:
    name_of_letter = font.getBestCmap()
    assert name_of_letter is not None
    drawn: list[manifold3d.CrossSection] = []
    start = 0
    for character in words:
        name = name_of_letter[ord(character)]
        pen = _OutlinePen(font)
        pen.addComponent(name, (1, 0, 0, 1, start, 0))
        drawn.append(manifold3d.CrossSection.non_zero(pen.contours))
        start += font["hmtx"][name][0]
    left, bottom, right, top = np.array(_together(drawn).bounds(), dtype=np.float64)
    scale = LETTER_HEIGHT_MM / top
    to_the_middle = (-(left + right) / 2, -(bottom + top) / 2)
    return [letter.translate(to_the_middle).scale((scale, scale)) for letter in drawn]


def _corners(solid: manifold3d.Manifold) -> NDArray[np.float64]:
    return np.array(solid.bounding_box(), dtype=np.float64)


def _order_of_pieces(one: manifold3d.Manifold, other: manifold3d.Manifold) -> int:
    # The largest comes first, then the one furthest to the left, then the one furthest to the front. Halves of one body
    # come out of a cut a hair apart in size, and pieces in a row a hair out of line. Both count as equal.
    left, front, *_ = _corners(one)
    left_of_other, front_of_other, *_ = _corners(other)
    if not math.isclose(one.volume(), other.volume(), rel_tol=0.0001):
        difference = other.volume() - one.volume()
    elif not math.isclose(left, left_of_other, abs_tol=0.01):
        difference = left - left_of_other
    else:
        difference = front - front_of_other
    return int(np.sign(difference))


def _numbered_pieces(part: model_as_printed.Part) -> list[manifold3d.Manifold]:
    pieces = [model_as_printed.as_manifold(piece.mesh) for piece in part.pieces]
    return sorted(pieces, key=functools.cmp_to_key(_order_of_pieces))


def _between(outline: manifold3d.CrossSection, *, bottom: float, top: float) -> manifold3d.Manifold:
    return manifold3d.Manifold.extrude(outline, top - bottom).translate((0, 0, bottom))


def _on_the_plate(
    letter: manifold3d.CrossSection, *, text: _Text, piece: manifold3d.Manifold
) -> manifold3d.CrossSection:
    seen_by_the_reader = letter.rotate(text.angle).translate(text.place)
    if text.side == "bottom":
        seen_by_the_reader = seen_by_the_reader.mirror((1, 0))
    left, front, _, right, back, _ = _corners(piece)
    return seen_by_the_reader.translate(((left + right) / 2, (front + back) / 2))


def _surface(letters: manifold3d.CrossSection, *, piece: manifold3d.Manifold, side: str) -> float:
    _, _, bottom, _, _, top = _corners(piece)
    if side == "bottom":
        return float(bottom)
    # All letters start from one height, the highest point of the piece under any of them.
    *_, surface = _corners(piece ^ _between(letters, bottom=bottom, top=top))
    return float(surface)


def _under(
    surface: float, *, outline: manifold3d.CrossSection, side: str, start: float, end: float
) -> manifold3d.Manifold:
    # From so many millimeters under the surface to so many, where less than nothing is outside the part.
    if side == "bottom":
        return _between(outline, bottom=surface + start, top=surface + end)
    return _between(outline, bottom=surface - end, top=surface - start)


def _fit(letter: manifold3d.CrossSection, *, text: _Text, pieces: list[manifold3d.Manifold], surface: float) -> _Fit:
    with_walls = letter.offset(WALL_MM, manifold3d.JoinType.Round)
    material = _under(surface, outline=with_walls, side=text.side, start=ROUGHNESS_MM, end=text.depth + FLOOR_MM)
    cutter = _under(surface, outline=letter, side=text.side, start=-REACH_OUT_OF_THE_PART_MM, end=text.depth)
    solid: dict[int, float] = {}
    cut: dict[int, float] = {}
    for number, piece in enumerate(pieces, 1):
        solid[number] = (piece ^ material).volume() / material.volume()
        cut[number] = (piece ^ cutter).volume() / (letter.area() * text.depth)
    own_piece = max(solid, key=lambda number: solid[number])
    return _Fit(piece=own_piece, solid=solid[own_piece], cut=cut.pop(own_piece), cut_from_others=cut)


def _check_letters(
    letters: list[manifold3d.CrossSection], *, text: _Text, pieces: list[manifold3d.Manifold], surface: float
) -> None:
    for character, letter in zip(text.words, letters, strict=True):
        fit = _fit(letter, text=text, pieces=pieces, surface=surface)
        if fit.solid < SOLID_ENOUGH:
            raise _LetterNotOnOnePieceError(character, words=text.words, share=fit.solid)
        for number, share in fit.cut_from_others.items():
            if share > SCRATCH:
                raise _LetterCutsAnotherPieceError(character, words=text.words, piece_number=number)
        if fit.cut < DEEP_ENOUGH:
            raise _LetterTooShallowError(character, text=text, share=fit.cut)


# The next functions write a part into a project in the form that the desktop program accepts: the mesh as an object
# of its own in the file that holds the object's first part, a component that puts it into the object, and a part entry
# in Bambu Studio's settings that says what kind of part it is.


def _unused_number(project: zipfile.ZipFile) -> int:
    # Bambu Studio takes two meshes of one number for the same mesh, even when they are in different files, and then
    # leaves the later one out without a word.
    highest = 0
    for name in project.namelist():
        if name.endswith(".model"):
            for number in re.findall(rb'<object [^>]*?\bid="(\d+)"', project.read(name)):
                highest = max(highest, int(number))
    return highest + 1


def _next_ids(described: str) -> tuple[str, str]:
    # The attributes that give ids to the next component of an object and to its mesh. Bambu Studio counts an object's
    # components on in the first eight digits of their ids, and gives each mesh the digits of its component. The rest
    # of an id is the same in every project, for components and for meshes alike. Older projects have no ids.
    counts = re.findall(r'<component [^>]*?p:UUID="([0-9a-f]{8})', described)
    if len(counts) == 0:
        return "", ""
    count = f"{int(counts[-1], 16) + 1:08x}"
    return f' p:UUID="{count}-b206-40ff-9872-83e8017abed1"', f' p:UUID="{count}-81cb-4c03-9d28-80fed5dfa1dc"'


def _mesh_object(solid: manifold3d.Manifold, *, number: int, own_id: str) -> str:
    mesh = solid.to_mesh64()
    vertices = "".join(f'     <vertex x="{x}" y="{y}" z="{z}"/>\n' for x, y, z in mesh.vert_properties)
    triangles = "".join(f'     <triangle v1="{v1}" v2="{v2}" v3="{v3}"/>\n' for v1, v2, v3 in mesh.tri_verts)
    return (
        f'  <object id="{number}"{own_id} type="other">\n   <mesh>\n'
        f"    <vertices>\n{vertices}    </vertices>\n    <triangles>\n{triangles}    </triangles>\n"
        "   </mesh>\n  </object>\n"
    )


def _part_entry(solid: manifold3d.Manifold, *, number: int) -> str:
    # Named plainly and not after the text, which is often a child's name and would be stored a second time.
    return (
        f'    <part id="{number}" subtype="negative_part">\n'
        '      <metadata key="name" value="engraving"/>\n'
        '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
        f'      <mesh_stat face_count="{solid.num_tri()}" edges_fixed="0" degenerate_facets="0" facets_removed="0" '
        'facets_reversed="0" backwards_edges="0"/>\n'
        "    </part>\n"
    )


def _add_negative_part(
    solid: manifold3d.Manifold, *, object_number: str, project_path: Path, engraved_path: Path
) -> None:
    with zipfile.ZipFile(project_path) as project, zipfile.ZipFile(engraved_path, "w") as engraved:
        number = _unused_number(project)
        build = project.read(model_as_printed.BAMBU_STUDIO_BUILD).decode()
        the_object = f'<object id="{object_number}"'
        start = build.index(the_object)
        described = build[start : build.index("</object>", start)]
        id_of_component, id_of_mesh = _next_ids(described)
        # A component names the file its mesh is in, unless that is the build file itself, where a mesh has to come
        # before the object that uses it.
        mesh_files = re.findall(r'<component [^>]*?p:path="/([^"]*)"', described)
        if len(mesh_files) > 0:
            mesh_file = mesh_files[0]
            path = f' p:path="/{mesh_file}"'
            after_the_mesh = "</resources>"
        else:
            mesh_file = model_as_printed.BAMBU_STUDIO_BUILD
            path = ""
            after_the_mesh = the_object
        component = f'    <component{path} objectid="{number}"{id_of_component} transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n'
        # What is added to which file, and the tags it goes between. In the object and in the settings it comes last,
        # because Bambu Studio cuts a negative part out of nothing but the parts listed before it.
        additions = [
            (model_as_printed.BAMBU_STUDIO_BUILD, component, the_object, "</components>"),
            (model_as_printed.BAMBU_STUDIO_SETTINGS, _part_entry(solid, number=number), the_object, "</object>"),
            (mesh_file, _mesh_object(solid, number=number, own_id=id_of_mesh), "<resources>", after_the_mesh),
        ]
        for stored in project.infolist():
            content = project.read(stored)
            for file_name, added, opening_tag, closing_tag in additions:
                if stored.filename == file_name:
                    place = content.index(closing_tag.encode(), content.index(opening_tag.encode()))
                    before = content[:place].rstrip(b" ")
                    content = before + added.encode() + content[len(before) :]
            engraved.writestr(stored, content)


def _engrave(text: _Text, *, project_path: Path, engraved_path: Path, part_name: str | None, piece_number: int) -> None:
    parts = model_as_printed.read_parts(str(project_path))
    if part_name is not None:
        parts = [part for part in parts if part.name == part_name]
    [part] = parts
    pieces = _numbered_pieces(part)
    piece = pieces[piece_number - 1]
    letters = [_on_the_plate(letter, text=text, piece=piece) for letter in _letters(text.words, font=text.font)]
    surface = _surface(_together(letters), piece=piece, side=text.side)
    _check_letters(letters, text=text, pieces=pieces, surface=surface)
    cutter = _under(
        surface, outline=_together(letters), side=text.side, start=-REACH_OUT_OF_THE_PART_MM, end=text.depth
    )
    assert part.project_object is not None
    _add_negative_part(
        # The project places the letters along with the object they are in, so they go into it with that undone.
        cutter.transform(np.linalg.inv(part.project_object.placement)[:3]),
        object_number=part.project_object.number,
        project_path=project_path,
        engraved_path=engraved_path,
    )


def _point(written: str) -> Point:
    x, y = written.split(",")
    return float(x), float(y)


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("project_path", type=Path)
    _ = parser.add_argument("engraved_path", type=Path)
    _ = parser.add_argument("text")
    _ = parser.add_argument("--side", choices=["top", "bottom"], required=True)
    _ = parser.add_argument("--part")
    _ = parser.add_argument("--piece", type=int, default=1)
    _ = parser.add_argument("--angle", type=float, default=0)
    _ = parser.add_argument("--at", type=_point, default=(0, 0), metavar="X,Y")
    _ = parser.add_argument("--depth", type=float, default=DEPTH_WHEN_NONE_GIVEN_MM)
    _ = parser.add_argument("--font", type=Path)
    return parser.parse_args()


def main() -> None:
    arguments = _arguments()
    _engrave(
        _Text(
            words=arguments.text,
            font=TTFont(arguments.font),
            side=arguments.side,
            place=arguments.at,
            angle=arguments.angle,
            depth=arguments.depth,
        ),
        project_path=arguments.project_path,
        engraved_path=arguments.engraved_path,
        part_name=arguments.part,
        piece_number=arguments.piece,
    )


if __name__ == "__main__":
    main()
