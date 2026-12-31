"""Draw a picture of a 3MF or STL model as it will be printed, without needing a screen.

Run it as `uv run python -m bambu_prints.render_preview MODEL.3mf PICTURE.png`.

What is drawn is what model_as_printed reads from the file: every part where the file places it, with negative parts
cut away and nothing that is not printed, and each triangle in the color of its filament. A model whose file says
nothing about colors is drawn in one neutral color.
"""

import argparse
import math
from typing import TYPE_CHECKING

import numpy as np
import pyvista as pv

from bambu_prints import model_as_printed

if TYPE_CHECKING:
    from numpy.typing import NDArray

NEUTRAL_COLOR = "lightsteelblue"  # what a model is drawn in when its file says nothing about colors
# For each view, the direction from the model to the camera, and the direction that points up in the picture. They are
# slanted because a straight-on view hides steps and pockets.
VIEWS = {
    "front": ((0.5, -1, 0.7), (0, 0, 1)),
    "back": ((-0.5, 1, 0.7), (0, 0, 1)),
    "top": ((0, -0.4, 1), (0, 1, 0)),
    "bottom": ((0, -0.4, -1), (0, 1, 0)),
}


def main() -> None:
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("model_path")
    _ = parser.add_argument("picture_path")
    _ = parser.add_argument("--view", choices=VIEWS, help="draw only this view, larger, instead of all of them")
    arguments = parser.parse_args()
    pieces = [piece for part in model_as_printed.read_parts(arguments.model_path) for piece in part.pieces]
    model = pv.wrap(sum((piece.mesh for piece in pieces[1:]), start=pieces[0].mesh))
    colors: list[NDArray[np.uint8]] = []
    for piece in pieces:
        if piece.colors is None:
            neutral = np.array(pv.Color(NEUTRAL_COLOR).int_rgb, dtype=np.uint8)
            colors.append(np.tile(neutral, (len(piece.mesh.faces), 1)))
        else:
            colors.append(piece.colors)
    model.cell_data["color"] = np.concatenate(colors)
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
