"""Draw a picture of a 3MF or STL model as it will be printed, without needing a screen.

Run it as `uv run python -m bambu_prints.render_preview MODEL.3mf PICTURE.png`, with any of these after it:

- `--view front`, `back`, `top` or `bottom`: draw that one view, larger, instead of all four.
- `--colors "#FF6A13,#0A2989"`: draw the first filament, the second and so on in these colors instead of the file's,
  to see a model in the colors that are at hand. Each is a number sign and six hexadecimal digits, with commas and
  nothing else between them. A filament past the end of the list keeps its color.
- `--plate 2`: draw only what is on that plate of a Bambu Studio project. Without it, a project with several plates
  is drawn whole, its plates side by side as Bambu Studio lays them out.

What is drawn is what model_as_printed reads from the file: every part where the file places it, with negative parts
cut away and nothing that is not printed, and each triangle in the color of its filament. A filament that a project
names without giving its color is drawn in a stand-in color of its own, and one line on stderr names the filaments
drawn that way: such a picture shows where the colors change, not what they are. A model whose file says nothing
about filaments is drawn in one neutral color.
"""

import argparse
import math
import re
import sys

import numpy as np
import pyvista as pv
from numpy.typing import NDArray

from bambu_prints import model_as_printed

NEUTRAL_COLOR = "lightsteelblue"  # what a model is drawn in when its file says nothing about colors
# What the first filament, the second and so on are drawn in when a file names filaments without giving their colors.
# The colors differ in hue, because light and shadow make a surface lighter or darker, which would turn two shades of
# one hue into each other.
STAND_IN_COLORS = ["#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#CC79A7"]
FORM_OF_A_COLOR = "a number sign and six hexadecimal digits, like #FF6A13"
SAID_OF_A_FILE_WITHOUT_PLATES = "this file has no plates to choose from; only a Bambu Studio project has them"
# For each view, the direction from the model to the camera, and the direction that points up in the picture. They are
# slanted because a straight-on view hides steps and pockets.
VIEWS = {
    "front": ((0.5, -1, 0.7), (0, 0, 1)),
    "back": ((-0.5, 1, 0.7), (0, 0, 1)),
    "top": ((0, -0.4, 1), (0, 1, 0)),
    "bottom": ((0, -0.4, -1), (0, 1, 0)),
}


class _NotAColorError(argparse.ArgumentTypeError):
    def __init__(self, written: str) -> None:
        super().__init__(f"{written!r} is not a color; write each one as {FORM_OF_A_COLOR}")


def _colors_given(written: str) -> NDArray[np.uint8]:
    colors = written.split(",")
    for color in colors:
        if re.fullmatch("#[0-9A-Fa-f]{6}", color) is None:
            raise _NotAColorError(color)
    return np.array([pv.Color(color).int_rgb for color in colors], dtype=np.uint8)


def _colors_of_triangles(pieces: list[model_as_printed.Piece], *, given: NDArray[np.uint8]) -> NDArray[np.uint8]:
    """Choose the color that each triangle of the pieces is drawn in, in the order of the pieces.

    A triangle is drawn in the color given for its filament, else in the one its file gives for it. Where the file
    names a filament without giving its color, the triangle is drawn in a stand-in color, and a line on stderr names
    the filaments drawn that way. A piece whose file names no filaments lies on the first, which is what Bambu Studio
    prints with when nothing names one, and its own color is the neutral one.
    """
    neutral = np.array(pv.Color(NEUTRAL_COLOR).int_rgb, dtype=np.uint8)
    stand_ins = np.array([pv.Color(color).int_rgb for color in STAND_IN_COLORS], dtype=np.uint8)
    colors: list[NDArray[np.uint8]] = []
    in_stand_in_colors: set[int] = set()
    for piece in pieces:
        if piece.filaments is None:
            filaments = np.ones(len(piece.mesh.faces), dtype=np.int64)
        else:
            filaments = piece.filaments
        colors_of_piece = np.empty((len(filaments), 3), dtype=np.uint8)
        for filament in np.unique(filaments).tolist():
            if filament <= len(given):
                color = given[filament - 1]
            elif filament in piece.colors_of_filaments:
                color = piece.colors_of_filaments[filament]
            elif piece.filaments is None:
                color = neutral
            else:
                # a file with more filaments than there are stand-in colors gets them over again
                color = stand_ins[(filament - 1) % len(stand_ins)]
                in_stand_in_colors.add(filament)
            colors_of_piece[filaments == filament] = color
        colors.append(colors_of_piece)
    if len(in_stand_in_colors) > 0:
        numbers = ", ".join(str(filament) for filament in sorted(in_stand_in_colors))
        _ = sys.stderr.write(
            f"This file gives no color for these filaments, so they are drawn in stand-in colors: {numbers}.\n"
        )
    return np.concatenate(colors)


def main() -> None:
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("model_path")
    _ = parser.add_argument("picture_path")
    _ = parser.add_argument("--view", choices=VIEWS, help="draw only this view, larger, instead of all of them")
    _ = parser.add_argument(
        "--colors",
        type=_colors_given,
        default=np.empty((0, 3), dtype=np.uint8),
        help="draw filament 1, 2 and so on in these colors instead of the file's, written like #FF6A13,#0A2989",
    )
    _ = parser.add_argument("--plate", type=int, help="draw only what is on this plate of a Bambu Studio project")
    arguments = parser.parse_args()
    parts = model_as_printed.read_parts(arguments.model_path)
    if arguments.plate is not None:
        plates_that_hold_parts = sorted({part.plate for part in parts if part.plate is not None})
        if len(plates_that_hold_parts) == 0:
            parser.error(SAID_OF_A_FILE_WITHOUT_PLATES)
        parts = [part for part in parts if part.plate == arguments.plate]
        if len(parts) == 0:
            parser.error(
                f"nothing is on plate {arguments.plate}; the plates that hold parts are {plates_that_hold_parts}"
            )
    pieces = [piece for part in parts for piece in part.pieces]
    model = pv.wrap(sum((piece.mesh for piece in pieces[1:]), start=pieces[0].mesh))
    model.cell_data["color"] = _colors_of_triangles(pieces, given=arguments.colors)
    edges = model.extract_feature_edges(feature_angle=30, boundary_edges=False)
    views = [arguments.view] if arguments.view else list(VIEWS)
    columns = math.ceil(math.sqrt(len(views)))
    plotter = pv.Plotter(off_screen=True, shape=(columns, columns), border=False, window_size=[1600, 1200])
    for index, view in enumerate(views):
        plotter.subplot(*divmod(index, columns))
        _ = plotter.add_mesh(model, scalars="color", rgb=True)
        if edges.n_points > 0:  # PyVista refuses to draw an empty mesh, which is what a model without sharp edges gives
            _ = plotter.add_mesh(edges, color="black", line_width=4)  # the surface hides about half of its width
        _ = plotter.add_text(view, font_size=12)
        direction, up = VIEWS[view]
        plotter.view_vector(direction, viewup=up)
    _ = plotter.screenshot(arguments.picture_path)


if __name__ == "__main__":
    main()
