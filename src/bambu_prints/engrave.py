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
DEPTH_MM = 0.8
# How far the letters stick out of the part, so that no skin as thin as a rounding error is left over them.
REACH_OUT_OF_THE_PART_MM = 1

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
    angle: float  # by which it is turned to the left, in degrees as the reader sees it


def _letters(text: str, *, font: TTFont) -> manifold3d.CrossSection:
    name_of_letter = font.getBestCmap()
    assert name_of_letter is not None
    pen = _OutlinePen(font)
    start = 0
    for character in text:
        name = name_of_letter[ord(character)]
        pen.addComponent(name, (1, 0, 0, 1, start, 0))
        start += font["hmtx"][name][0]
    drawn = manifold3d.CrossSection.non_zero(pen.contours)
    left, bottom, right, top = np.array(drawn.bounds(), dtype=np.float64)
    in_the_middle = drawn.translate((-(left + right) / 2, -(bottom + top) / 2))
    return in_the_middle.scale((LETTER_HEIGHT_MM / top, LETTER_HEIGHT_MM / top))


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


def _cutter(letters: manifold3d.CrossSection, *, piece: manifold3d.Manifold, side: str) -> manifold3d.Manifold:
    _, _, bottom, _, _, top = _corners(piece)
    if side == "bottom":
        return _between(letters, bottom=bottom - REACH_OUT_OF_THE_PART_MM, top=bottom + DEPTH_MM)
    # All letters start from one height, the highest point of the piece under any of them.
    *_, surface = _corners(piece ^ _between(letters, bottom=bottom, top=top))
    return _between(letters, bottom=surface - DEPTH_MM, top=surface + REACH_OUT_OF_THE_PART_MM)


# The next five functions write a part into a project in the form that the desktop program accepts: the mesh as an object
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


def _next_count(described: str) -> str:
    # Bambu Studio counts an object's components on in the first eight digits of their ids, and gives each mesh the
    # digits of its component. The rest of an id is the same in every project, for components and for meshes alike.
    *_, count = re.findall(r'<component [^>]*?p:UUID="([0-9a-f]{8})', described)
    return f"{int(count, 16) + 1:08x}"


def _mesh_object(solid: manifold3d.Manifold, *, number: int, count: str) -> str:
    mesh = solid.to_mesh64()
    vertices = "".join(f'     <vertex x="{x}" y="{y}" z="{z}"/>\n' for x, y, z in mesh.vert_properties)
    triangles = "".join(f'     <triangle v1="{v1}" v2="{v2}" v3="{v3}"/>\n' for v1, v2, v3 in mesh.tri_verts)
    return (
        f'  <object id="{number}" p:UUID="{count}-81cb-4c03-9d28-80fed5dfa1dc" type="other">\n   <mesh>\n'
        f"    <vertices>\n{vertices}    </vertices>\n    <triangles>\n{triangles}    </triangles>\n"
        "   </mesh>\n  </object>\n"
    )


def _component(*, number: int, count: str, mesh_file: str) -> str:
    return (
        f'    <component p:path="{mesh_file}" objectid="{number}" '
        f'p:UUID="{count}-b206-40ff-9872-83e8017abed1" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n'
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
        count = _next_count(described)
        mesh_file, *_ = re.findall(r'<component [^>]*?p:path="([^"]*)"', described)
        # What is added to each file, and the tags it goes between. In the object and in the settings it comes last,
        # because Bambu Studio cuts a negative part out of nothing but the parts listed before it.
        additions = {
            model_as_printed.BAMBU_STUDIO_BUILD: (
                _component(number=number, count=count, mesh_file=mesh_file),
                the_object,
                "   </components>\n",
            ),
            model_as_printed.BAMBU_STUDIO_SETTINGS: (_part_entry(solid, number=number), the_object, "  </object>\n"),
            mesh_file.removeprefix("/"): (
                _mesh_object(solid, number=number, count=count),
                "<resources>",
                " </resources>\n",
            ),
        }
        for stored in project.infolist():
            content = project.read(stored)
            if stored.filename in additions:
                added, opening_tag, closing_tag = additions[stored.filename]
                place = content.index(closing_tag.encode(), content.index(opening_tag.encode()))
                content = content[:place] + added.encode() + content[place:]
            engraved.writestr(stored, content)


def _engrave(text: _Text, *, project_path: Path, engraved_path: Path, part_name: str | None, piece_number: int) -> None:
    parts = model_as_printed.read_parts(str(project_path))
    if part_name is not None:
        parts = [part for part in parts if part.name == part_name]
    [part] = parts
    piece = _numbered_pieces(part)[piece_number - 1]
    letters = _letters(text.words, font=text.font).rotate(text.angle).translate(text.place)
    if text.side == "bottom":
        letters = letters.mirror((1, 0))
    left, front, _, right, back, _ = _corners(piece)
    letters = letters.translate(((left + right) / 2, (front + back) / 2))
    assert part.project_object is not None
    _add_negative_part(
        # The project places the letters along with the object they are in, so they go into it with that undone.
        _cutter(letters, piece=piece, side=text.side).transform(np.linalg.inv(part.project_object.placement)[:3]),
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
        ),
        project_path=arguments.project_path,
        engraved_path=arguments.engraved_path,
        part_name=arguments.part,
        piece_number=arguments.piece,
    )


if __name__ == "__main__":
    main()
