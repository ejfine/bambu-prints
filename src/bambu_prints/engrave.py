"""Engrave a word into a part of a Bambu Studio project, and keep everything else the project holds.

`uv run python -m bambu_prints.engrave PROJECT.3mf NEW.3mf TEXT --font FILE` writes a copy of the project in which the
text is cut into the top of its part, in the letters of a font file. The project itself is not changed.

The text is added as one more negative part of the object, which Bambu Studio cuts away when it slices, as it does with
the joints of a jointed toy. That leaves the joints, painted colors, filaments and settings of the project as they are,
all of which are lost when a changed mesh is saved as a model of its own.
"""

import argparse
import re
import zipfile
from pathlib import Path
from typing import override

import manifold3d
import numpy as np
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont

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


def main() -> None:
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("project_path", type=Path)
    _ = parser.add_argument("engraved_path", type=Path)
    _ = parser.add_argument("text")
    _ = parser.add_argument("--part")
    _ = parser.add_argument("--font", type=Path)
    arguments = parser.parse_args()
    letters = _letters(arguments.text, font=TTFont(arguments.font))
    parts = model_as_printed.read_parts(str(arguments.project_path))
    if arguments.part is not None:
        parts = [part for part in parts if part.name == arguments.part]
    [part] = parts
    surface = max(piece.mesh.vertices[:, 2].max() for piece in part.pieces)
    assert part.project_object is not None
    placement = part.project_object.placement
    on_the_plate = manifold3d.Manifold.extrude(letters, DEPTH_MM + REACH_OUT_OF_THE_PART_MM).translate(
        (placement[0, 3], placement[1, 3], surface - DEPTH_MM)
    )
    _add_negative_part(
        # The project places the letters along with the object they are in, so they go into it with that undone.
        on_the_plate.transform(np.linalg.inv(placement)[:3]),
        object_number=part.project_object.number,
        project_path=arguments.project_path,
        engraved_path=arguments.engraved_path,
    )


if __name__ == "__main__":
    main()
