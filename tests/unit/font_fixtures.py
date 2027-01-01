from pathlib import Path
from typing import NamedTuple

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

type Stroke = list[tuple[int, int]]  # the corners of one closed line


class LetterDrawn(NamedTuple):
    strokes: list[Stroke]
    advance: int  # how far to the right of this letter's start the next letter starts
    rounded: bool = False  # whether each corner is cut by a curve from the middle of one side to the middle of the next


def rectangle(*, left: int, bottom: int, right: int, top: int) -> Stroke:
    # clockwise, which is how a TrueType font draws the outside of a letter
    return [(left, bottom), (left, top), (right, top), (right, bottom)]


# A font is drawn in units of its own, of which it says how many make up its full size. These letters are made of
# rectangles, so that the area of each is known exactly. Their sizes are arbitrary.
UNITS_IN_FULL_SIZE = 1000
TOP_OF_A_CAPITAL = 700
WIDTH_OF_H = 400
H_AS_ONE_BLOCK = LetterDrawn(
    strokes=[rectangle(left=100, bottom=0, right=100 + WIDTH_OF_H, top=TOP_OF_A_CAPITAL)], advance=600
)
T_AS_TWO_CROSSING_STROKES = LetterDrawn(
    strokes=[
        rectangle(left=250, bottom=0, right=350, top=TOP_OF_A_CAPITAL),
        rectangle(left=100, bottom=500, right=500, top=TOP_OF_A_CAPITAL),
    ],
    advance=600,
)
# The upright stroke up to the other one, and that one whole.
AREA_OF_T = 100 * 500 + 400 * (TOP_OF_A_CAPITAL - 500)
# An upright bar at the left and a foot to the right of it, so that it shows when it is turned over.
WIDTH_OF_THE_BAR_OF_L = 100
L_AS_TWO_BLOCKS = LetterDrawn(
    strokes=[
        rectangle(left=100, bottom=0, right=100 + WIDTH_OF_THE_BAR_OF_L, top=TOP_OF_A_CAPITAL),
        rectangle(left=100 + WIDTH_OF_THE_BAR_OF_L, bottom=0, right=500, top=200),
    ],
    advance=600,
)
TOP_OF_A_LOW_LETTER = 500
X_AS_ONE_BLOCK = LetterDrawn(strokes=[rectangle(left=100, bottom=0, right=500, top=TOP_OF_A_LOW_LETTER)], advance=600)
M_TOUCHING_ITS_NEIGHBORS = LetterDrawn(
    strokes=[rectangle(left=0, bottom=0, right=600, top=TOP_OF_A_CAPITAL)], advance=600
)
SPACE = LetterDrawn(strokes=[], advance=300)
# A thin letter with so much room around it that the gap of a joint fits between two of them.
I_FAR_FROM_ITS_NEIGHBORS = LetterDrawn(
    strokes=[rectangle(left=300, bottom=0, right=500, top=TOP_OF_A_CAPITAL)], advance=800
)


def write_font(path: Path, *, letters: dict[str, LetterDrawn], holds_several_weights: bool = False) -> None:
    # Every font has to hold a letter called .notdef, which stands for the letters it does not have.
    drawn = {".notdef": LetterDrawn(strokes=[], advance=600)}
    name_of_letter: dict[int, str] = {}
    for character, letter in letters.items():
        name = f"letter{ord(character)}"
        drawn[name] = letter
        name_of_letter[ord(character)] = name
    glyphs: dict[str, object] = {}
    metrics: dict[str, tuple[int, int]] = {}
    for name, letter in drawn.items():
        pen = TTGlyphPen(None)
        for stroke in letter.strokes:
            if letter.rounded:
                pen.qCurveTo(*stroke, None)  # None says that the line passes through none of the points given
            else:
                pen.moveTo(stroke[0])
                for corner in stroke[1:]:
                    pen.lineTo(corner)
            pen.closePath()
        glyphs[name] = pen.glyph()
        left_edge = min((x for stroke in letter.strokes for x, _ in stroke), default=0)
        metrics[name] = (letter.advance, left_edge)
    font = FontBuilder(UNITS_IN_FULL_SIZE, isTTF=True)
    font.setupGlyphOrder(list(drawn))
    font.setupCharacterMap(name_of_letter)
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics(metrics)
    font.setupHorizontalHeader()
    font.setupNameTable({})
    font.setupOS2()
    font.setupPost()
    if holds_several_weights:
        lightest, regular, heaviest = 200, 200, 900
        font.setupFvar(axes=[("wght", lightest, regular, heaviest, "Weight")], instances=[])
    font.save(path)
