"""Engrave a word or a short phrase into a part of a Bambu Studio project, and keep everything else the project holds.

`uv run python -m bambu_prints.engrave PROJECT.3mf NEW.3mf "TEXT" --side top` writes a copy of the project with the text
cut into the top of its part. The project itself is never changed.

The text is added as one more negative part of the object, which Bambu Studio cuts away when it slices, as it does with
the joints of a jointed toy. That keeps the joints, painted colors, filaments and settings of the project, all of which
are lost when a changed mesh is saved as a model of its own. The new part is called "engraving", not after the text,
which is often a child's name.

- `--side top` or `--side bottom` has to be given. Text on the underside is mirrored, so that it reads from below.
- `--part NAME` names the part to engrave, and is needed in a project that holds several.
- `--piece N` names one of its pieces as they come off the plate, which the text is placed on. They are numbered from the
  largest down, and pieces of one size from the left and then from the front. The first is the one when none is named.
- `--at=X,Y` says how far to the right of the middle of that piece, and how far behind it, the middle of the text goes, in
  millimeters as the reader sees it. The equals sign is needed where X is negative.
- `--angle A` turns the text to the left by so many degrees, as the reader sees it.
- `--letter-height 6` is the height of a capital, and `--depth 0.8` how deep the letters go, both in millimeters.
- `--font FILE` names a TrueType or OpenType font with one weight in it. It is DejaVu Sans Bold when none is named.
- `--words-may-span-pieces` allows the letters of one word to lie on different pieces.

Every letter has to lie on solid material of one piece, with a wall of 0.8 mm around it and a floor of 0.4 mm under it,
because a letter cut by a gap, a hollow or an edge reads badly and weakens the part just there. Every word has to lie on
one piece, unless the option above allows otherwise, while a phrase may run across several with its word breaks on the
joints. On top, all letters start from the highest point of the piece under any of them, and on an underside from the
lowest point of the piece. Letters that stand closer than 0.8 mm in the font are moved apart.

A text, a font or a project that does not allow all this is refused with a message that says why, and nothing is written.
Otherwise it prints one JSON object:

- "part", "piece", "side", "font", "letter_height_mm" and "depth_mm": what was asked for, or chosen where nothing was.
- "text_size_mm": how long and how high the text is as it reads, "x" and "y".
- "text_center_mm": where on the plate the middle of what it covers is, "x" and "y".
- "volume_removed_mm3": how much material the letters take out.
- "words": for each word the numbers of the pieces it lies on, and for each of its letters how it sits: "solid", the
  share of the letter with its wall and floor that its piece fills; "cut", what it takes out of that piece as a share of
  its area times its depth, which is below 1 where the surface is uneven; and "others", the same for all other pieces.
"""

import argparse
import functools
import json
import math
import re
import sys
import zipfile
from pathlib import Path
from typing import NamedTuple
from typing import override

import manifold3d
import numpy as np
from fontTools.pens.basePen import BasePen
from fontTools.ttLib import TTFont
from fontTools.ttLib import TTLibError
from numpy.typing import NDArray

from bambu_prints import model_as_printed

LETTER_HEIGHT_WHEN_NONE_GIVEN_MM = 6
CAPITAL_MEASURED = "H"  # the letter that comes out as high as asked; it has a flat top, which O and A do not
DEPTH_WHEN_NONE_GIVEN_MM = 0.8
# Its strokes are thick enough for the printer's nozzle at any height worth engraving, and the devcontainer installs it.
FONT_WHEN_NONE_GIVEN = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
# How far the letters stick out of the part, so that no skin as thin as a rounding error is left over them.
REACH_OUT_OF_THE_PART_MM = 1
TOO_LITTLE_TO_MATTER_MM = 0.001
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
    written: str
    font_path: Path
    side: str  # of the part, "top" or "bottom"
    place: Point  # of its middle, measured from the middle of the piece as the reader sees it
    letter_height: float  # of a capital, in millimeters
    depth: float  # in millimeters
    angle: float  # by which it is turned to the left, in degrees as the reader sees it
    words_may_span_pieces: bool  # whether the letters of one word may lie on different pieces


class _Word(NamedTuple):
    written: str
    letters: list[manifold3d.CrossSection]  # the outline of each, in the order they are written


class _Fit(NamedTuple):
    piece: int  # the number of the piece that holds most of the letter
    solid: float  # the share of the letter, with the walls and the floor it needs, that this piece fills
    cut: float  # what the letter takes out of this piece, as a share of its area times its depth
    cut_from_others: dict[int, float]  # the same for every other piece, by its number


class _LetterNotOnOnePieceError(SystemExit):
    def __init__(self, character: str, *, word: str, share: float) -> None:
        super().__init__(
            f"The letter {character} in {word} is not on solid material of one piece: {share:.0%} of it is, "
            f"with the {WALL_MM} mm that have to stay around it and the {FLOOR_MM} mm under it. Move the text or make it "
            "smaller."
        )


class _LetterCutsAnotherPieceError(SystemExit):
    def __init__(self, character: str, *, word: str, piece_number: int) -> None:
        super().__init__(
            f"The letter {character} in {word} would also cut into piece {piece_number}, which is too close to the "
            "surface it goes into. Move the text."
        )


class _LetterTooShallowError(SystemExit):
    def __init__(self, character: str, *, word: str, depth: float, share: float) -> None:
        super().__init__(
            f"The letter {character} in {word} would come out too shallow, because the surface under it is "
            f"uneven: {share:.0%} of the {depth:g} mm asked for. Move the text or engrave it deeper."
        )


class _WordOnSeveralPiecesError(SystemExit):
    def __init__(self, word: str, *, pieces: set[int]) -> None:
        numbers = " and ".join(str(number) for number in sorted(pieces))
        super().__init__(
            f"The word {word} lies on pieces {numbers}. Move the text so that each word lies on one piece, or allow "
            "this with --words-may-span-pieces."
        )


class _NoFontFileError(SystemExit):
    def __init__(self, font_path: Path) -> None:
        super().__init__(f"There is no font file at {font_path}. Name one with --font.")


class _NotAFontError(SystemExit):
    def __init__(self, font_path: Path) -> None:
        super().__init__(
            f"{font_path} cannot be read as a font. Name a file with one TrueType or OpenType font in it, which ends "
            "in .ttf or .otf."
        )


class _FontOfSeveralWeightsError(SystemExit):
    def __init__(self, font_path: Path) -> None:
        super().__init__(
            f"{font_path} holds several weights in one file, and the letters would be those of its thinnest. Name a "
            "file that holds only the bold weight."
        )


class _FontLacksLettersError(SystemExit):
    def __init__(self, characters: list[str]) -> None:
        super().__init__(
            f"The font has no letter for {', '.join(characters)}. Write the text without, or name another font with "
            "--font."
        )


class _NoLettersError(SystemExit):
    def __init__(self) -> None:
        super().__init__("There are no letters in the text, so there is nothing to engrave.")


class _NoProjectFileError(SystemExit):
    def __init__(self, project_path: Path) -> None:
        super().__init__(f"There is no file at {project_path}.")


class _NotACompleteProjectError(SystemExit):
    def __init__(self, project_path: Path, *, reason: str) -> None:
        super().__init__(
            f"{project_path} is not a complete Bambu Studio project: {reason}. Open it in Bambu Studio, save it with "
            "File, Save Project As, and engrave the saved copy."
        )


class _AlreadySlicedError(SystemExit):
    def __init__(self, project_path: Path) -> None:
        super().__init__(
            f"{project_path} is already sliced, and the printer would be sent its old G-code, without the text. "
            "Engrave the project it was sliced from."
        )


class _ProjectWouldBeReplacedError(SystemExit):
    def __init__(self, engraved_path: Path) -> None:
        super().__init__(
            f"{engraved_path} is the project itself, which is never changed. Give the new file another name."
        )


class _PartNotNamedError(SystemExit):
    def __init__(self, names: list[str]) -> None:
        super().__init__(f"The project holds several parts. Name one of them with --part: {', '.join(names)}")


class _NoSuchPartError(SystemExit):
    def __init__(self, name: str, *, names: list[str]) -> None:
        super().__init__(f"The project has no part called {name}. Its parts are: {', '.join(names)}")


class _SeveralPartsOfOneNameError(SystemExit):
    def __init__(self, name: str, *, count: int) -> None:
        super().__init__(
            f"{count} parts are called {name}, which does not say which one is meant. Give each a name of its own in "
            "Bambu Studio, and save the project."
        )


class _PlacedMoreThanOnceError(SystemExit):
    def __init__(self, name: str) -> None:
        super().__init__(
            f"{name} is on the plate more than once, as copies of one object, and the text would go into all of them. "
            "Make the one to engrave an object of its own in Bambu Studio, and save the project."
        )


class _UndersideNotPrintedError(SystemExit):
    def __init__(self, name: str, *, below_the_plate: float) -> None:
        super().__init__(
            f"{name} starts {below_the_plate:.1f} mm below the plate, so its underside is not printed. Put it on the "
            "plate in Bambu Studio and save the project, or engrave the top."
        )


class _NotASizeError(argparse.ArgumentTypeError):
    def __init__(self, written: str) -> None:
        super().__init__(f"{written} is not a size, which has to be above 0")


class _NothingPrintableError(SystemExit):
    def __init__(self, name: str) -> None:
        super().__init__(f"{name} holds nothing that is printed, so there is nothing to engrave.")


class _HoleInSkinError(SystemExit):
    def __init__(self, name: str) -> None:
        super().__init__(
            f"{name} has a hole in its skin, which leaves open what is inside it, so nothing can be cut out of it. "
            "Repair it in Bambu Studio, and save the project."
        )


class _NoSuchPieceError(SystemExit):
    def __init__(self, name: str, *, piece_number: int, pieces: int) -> None:
        super().__init__(
            f"{name} has no piece {piece_number}. Its pieces are numbered from 1 to {pieces}, the largest first."
        )


class _TextBesidePieceError(SystemExit):
    def __init__(self, piece_number: int) -> None:
        super().__init__(
            f"The text lies beside piece {piece_number}, which its place is measured from. Move it, or name the piece "
            "it is meant for with --piece."
        )


def _together(words: list[_Word]) -> manifold3d.CrossSection:
    return manifold3d.CrossSection.batch_boolean(
        [letter for word in words for letter in word.letters], manifold3d.OpType.Add
    )


def _edges(outline: manifold3d.CrossSection) -> tuple[float, float, float, float]:
    left, bottom, right, top = np.array(outline.bounds(), dtype=np.float64).tolist()
    return left, bottom, right, top


def _between(outline: manifold3d.CrossSection, *, bottom: float, top: float) -> manifold3d.Manifold:
    return manifold3d.Manifold.extrude(outline, top - bottom).translate((0, 0, bottom))


def _missing_space(letter: manifold3d.CrossSection, *, before: manifold3d.CrossSection) -> float:
    # How far a letter has to move to the right to leave a wall between it and the letters before it. Some touch in a
    # font, like K and A in DejaVu Sans Bold, and would run into each other when cut. manifold3d measures gaps between
    # solids only, so the letters are measured as slices of one thickness.
    letters_before = _between(before, bottom=0, top=1)
    moved = 0.0
    while True:
        gap = letters_before.min_gap(_between(letter.translate((moved, 0)), bottom=0, top=1), WALL_MM)
        if WALL_MM - gap < TOO_LITTLE_TO_MATTER_MM:
            return moved
        moved += WALL_MM - gap


def _font_in(font_path: Path) -> TTFont:
    try:
        font = TTFont(font_path)
    except FileNotFoundError as error:
        raise _NoFontFileError(font_path) from error
    except TTLibError as error:
        raise _NotAFontError(font_path) from error
    if "fvar" in font:  # the table of a font that lists the weights and widths it can be set to
        raise _FontOfSeveralWeightsError(font_path)
    return font


def _draw(text: str, *, font: TTFont, letter_height: float) -> list[_Word]:
    name_of_letter = font.getBestCmap()
    assert name_of_letter is not None
    if len(text.split()) == 0:
        raise _NoLettersError
    needed = dict.fromkeys(" ".join(text.split()) + CAPITAL_MEASURED)
    lacking = [character for character in needed if ord(character) not in name_of_letter]
    if len(lacking) > 0:
        raise _FontLacksLettersError(lacking)

    def drawn(character: str, *, scale: float = 1, start: float = 0) -> manifold3d.CrossSection:
        pen = _OutlinePen(font)
        pen.addComponent(name_of_letter[ord(character)], (scale, 0, 0, scale, start, 0))
        # Whatever a line goes around is letter, even twice, because some fonts draw a letter as strokes that cross.
        return manifold3d.CrossSection.non_zero(pen.contours)

    *_, top_of_a_capital = _edges(drawn(CAPITAL_MEASURED))
    scale = letter_height / top_of_a_capital
    words: list[_Word] = []
    start = 0.0
    for written in text.split():
        if len(words) > 0:
            start += font["hmtx"][name_of_letter[ord(" ")]][0] * scale
        word = _Word(written=written, letters=[])
        words.append(word)
        for character in written:
            letter = drawn(character, scale=scale, start=start)
            missing = _missing_space(letter, before=_together(words))
            word.letters.append(letter.translate((missing, 0)))
            start += missing
            start += font["hmtx"][name_of_letter[ord(character)]][0] * scale
    return words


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


def _numbered_pieces(part: model_as_printed.Part) -> dict[int, manifold3d.Manifold]:
    try:
        pieces = [model_as_printed.as_manifold(piece.mesh) for piece in part.pieces]
    except manifold3d.ManifoldError as error:
        raise _HoleInSkinError(part.name) from error
    return dict(enumerate(sorted(pieces, key=functools.cmp_to_key(_order_of_pieces)), 1))


def _on_the_plate(words: list[_Word], *, text: _Text, piece: manifold3d.Manifold) -> list[_Word]:
    left, bottom, right, top = _edges(_together(words))
    left_of_piece, front_of_piece, _, right_of_piece, back_of_piece, _ = _corners(piece)
    middle_of_piece = ((left_of_piece + right_of_piece) / 2, (front_of_piece + back_of_piece) / 2)

    def placed(letter: manifold3d.CrossSection) -> manifold3d.CrossSection:
        in_the_middle = letter.translate((-(left + right) / 2, -(bottom + top) / 2))
        seen_by_the_reader = in_the_middle.rotate(text.angle).translate(text.place)
        if text.side == "bottom":
            seen_by_the_reader = seen_by_the_reader.mirror((1, 0))
        return seen_by_the_reader.translate(middle_of_piece)

    return [_Word(written=word.written, letters=[placed(letter) for letter in word.letters]) for word in words]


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


def _fit(
    letter: manifold3d.CrossSection, *, text: _Text, pieces: dict[int, manifold3d.Manifold], surface: float
) -> _Fit:
    with_walls = letter.offset(WALL_MM, manifold3d.JoinType.Round)
    material = _under(surface, outline=with_walls, side=text.side, start=ROUGHNESS_MM, end=text.depth + FLOOR_MM)
    cutter = _under(surface, outline=letter, side=text.side, start=-REACH_OUT_OF_THE_PART_MM, end=text.depth)
    solid: dict[int, float] = {}
    cut: dict[int, float] = {}
    for number, piece in pieces.items():
        solid[number] = (piece ^ material).volume() / material.volume()
        cut[number] = (piece ^ cutter).volume() / (letter.area() * text.depth)
    own_piece = max(solid, key=lambda number: solid[number])
    return _Fit(piece=own_piece, solid=solid[own_piece], cut=cut.pop(own_piece), cut_from_others=cut)


def _fit_of_each_letter(
    word: _Word, *, text: _Text, pieces: dict[int, manifold3d.Manifold], surface: float
) -> list[_Fit]:
    fits: list[_Fit] = []
    for character, letter in zip(word.written, word.letters, strict=True):
        fit = _fit(letter, text=text, pieces=pieces, surface=surface)
        if fit.solid < SOLID_ENOUGH:
            raise _LetterNotOnOnePieceError(character, word=word.written, share=fit.solid)
        for number, share in fit.cut_from_others.items():
            if share > SCRATCH:
                raise _LetterCutsAnotherPieceError(character, word=word.written, piece_number=number)
        if fit.cut < DEEP_ENOUGH:
            raise _LetterTooShallowError(character, word=word.written, depth=text.depth, share=fit.cut)
        fits.append(fit)
    if not text.words_may_span_pieces:
        pieces_used = {fit.piece for fit in fits}
        if len(pieces_used) > 1:
            raise _WordOnSeveralPiecesError(word.written, pieces=pieces_used)
    return fits


def _word_as_printed_out(word: _Word, *, fits: list[_Fit]) -> dict[str, object]:
    letters = [
        {
            "letter": character,
            "solid": round(fit.solid, 4),
            "cut": round(fit.cut, 4),
            "others": round(sum(fit.cut_from_others.values()), 4),
        }
        for character, fit in zip(word.written, fits, strict=True)
    ]
    return {"word": word.written, "pieces": sorted({fit.piece for fit in fits}), "letters": letters}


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


def _object_in(build: str, *, number: str) -> str:
    start = build.index(f'<object id="{number}"')
    return build[start : build.index("</object>", start)]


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
        described = _object_in(build, number=object_number)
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


def _check_project(project_path: Path) -> None:
    try:
        with zipfile.ZipFile(project_path) as project:
            files = project.namelist()
    except FileNotFoundError as error:
        raise _NoProjectFileError(project_path) from error
    except zipfile.BadZipFile as error:
        raise _NotACompleteProjectError(project_path, reason="it is not a 3MF file") from error
    if model_as_printed.BAMBU_STUDIO_FILAMENTS not in files:
        # Bambu Studio's command line ends on such a file without any message.
        raise _NotACompleteProjectError(
            project_path, reason=f"it has no {model_as_printed.BAMBU_STUDIO_FILAMENTS}, which holds the print settings"
        )
    for name in files:
        if name.endswith(".gcode"):
            raise _AlreadySlicedError(project_path)
    with zipfile.ZipFile(project_path) as project:
        build = project.read(model_as_printed.BAMBU_STUDIO_BUILD).decode()
    for number in re.findall(r'<item [^>]*?objectid="(\d+)"', build):
        if "<component " not in _object_in(build, number=number):
            raise _NotACompleteProjectError(
                project_path, reason="it puts a bare mesh on the plate, which has no list of parts to add the text to"
            )


def _chosen_part(parts: list[model_as_printed.Part], *, name: str | None) -> model_as_printed.Part:
    names = [part.name for part in parts]
    candidates = parts
    if name is not None:
        candidates = [part for part in parts if part.name == name]
        if len(candidates) == 0:
            raise _NoSuchPartError(name, names=names)
    if len(candidates) > 1:
        objects = {part.project_object.number for part in candidates if part.project_object is not None}
        if len(objects) == 1:
            raise _PlacedMoreThanOnceError(candidates[0].name)
        if name is None:
            raise _PartNotNamedError(names)
        raise _SeveralPartsOfOneNameError(name, count=len(candidates))
    [part] = candidates
    return part


def _chosen_piece(
    part: model_as_printed.Part, *, pieces: dict[int, manifold3d.Manifold], number: int
) -> manifold3d.Manifold:
    if len(pieces) == 0:
        raise _NothingPrintableError(part.name)
    if number not in pieces:
        raise _NoSuchPieceError(part.name, piece_number=number, pieces=len(pieces))
    return pieces[number]


def _engrave(
    text: _Text, *, project_path: Path, engraved_path: Path, part_name: str | None, piece_number: int
) -> dict[str, object]:
    _check_project(project_path)
    if engraved_path.resolve() == project_path.resolve():
        raise _ProjectWouldBeReplacedError(engraved_path)
    # Drawn first, because reading a detailed toy takes half a minute and a mistake in the text should show before.
    drawn = _draw(text.written, font=_font_in(text.font_path), letter_height=text.letter_height)
    part = _chosen_part(model_as_printed.read_parts(str(project_path)), name=part_name)
    pieces = _numbered_pieces(part)
    piece = _chosen_piece(part, pieces=pieces, number=piece_number)
    words = _on_the_plate(drawn, text=text, piece=piece)
    surface = _surface(_together(words), piece=piece, side=text.side)
    if math.isinf(surface):  # which is how high nothing is
        raise _TextBesidePieceError(piece_number)
    if text.side == "bottom":
        if surface < -ROUGHNESS_MM:  # a project's rounded numbers can put a part a hair below the plate
            raise _UndersideNotPrintedError(part.name, below_the_plate=-surface)
    fits = [_fit_of_each_letter(word, text=text, pieces=pieces, surface=surface) for word in words]
    cutter = _under(surface, outline=_together(words), side=text.side, start=-REACH_OUT_OF_THE_PART_MM, end=text.depth)
    assert part.project_object is not None
    _add_negative_part(
        # The project places the letters along with the object they are in, so they go into it with that undone.
        cutter.transform(np.linalg.inv(part.project_object.placement)[:3]),
        object_number=part.project_object.number,
        project_path=project_path,
        engraved_path=engraved_path,
    )
    left, bottom, right, top = _edges(_together(drawn))
    left_on_plate, front_on_plate, right_on_plate, back_on_plate = _edges(_together(words))
    return {
        "part": part.name,
        "piece": piece_number,
        "side": text.side,
        "font": str(text.font_path),
        "letter_height_mm": text.letter_height,
        "depth_mm": text.depth,
        "text_size_mm": {"x": round(right - left, 2), "y": round(top - bottom, 2)},
        "text_center_mm": {
            "x": round((left_on_plate + right_on_plate) / 2, 2),
            "y": round((front_on_plate + back_on_plate) / 2, 2),
        },
        "volume_removed_mm3": round(sum((solid ^ cutter).volume() for solid in pieces.values()), 2),
        "words": [_word_as_printed_out(word, fits=fits) for word, fits in zip(words, fits, strict=True)],
    }


def _point(written: str) -> Point:
    x, y = written.split(",")
    return float(x), float(y)


def _size(written: str) -> float:
    millimeters = float(written)
    if millimeters <= 0:
        raise _NotASizeError(written)
    return millimeters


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
    _ = parser.add_argument("--letter-height", type=_size, default=LETTER_HEIGHT_WHEN_NONE_GIVEN_MM)
    _ = parser.add_argument("--depth", type=_size, default=DEPTH_WHEN_NONE_GIVEN_MM)
    _ = parser.add_argument("--font", type=Path, default=FONT_WHEN_NONE_GIVEN)
    _ = parser.add_argument("--words-may-span-pieces", action="store_true")
    return parser.parse_args()


def main() -> None:
    arguments = _arguments()
    engraving = _engrave(
        _Text(
            written=arguments.text,
            font_path=arguments.font,
            side=arguments.side,
            place=arguments.at,
            angle=arguments.angle,
            letter_height=arguments.letter_height,
            depth=arguments.depth,
            words_may_span_pieces=arguments.words_may_span_pieces,
        ),
        project_path=arguments.project_path,
        engraved_path=arguments.engraved_path,
        part_name=arguments.part,
        piece_number=arguments.piece,
    )
    _ = sys.stdout.write(json.dumps(engraving))


if __name__ == "__main__":
    main()
