"""Draw a picture of a 3MF or STL model, without needing a screen.

Run it as `uv run python -m bambu_prints.render_preview MODEL.3mf PICTURE.png`.
"""

import argparse
import math

import pyvista as pv
import trimesh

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
    model = pv.wrap(trimesh.load_mesh(arguments.model_path))
    edges = model.extract_feature_edges(feature_angle=30, boundary_edges=False)
    views = [arguments.view] if arguments.view else list(VIEWS)
    columns = math.ceil(math.sqrt(len(views)))
    plotter = pv.Plotter(off_screen=True, shape=(columns, columns), border=False, window_size=[1600, 1200])
    for index, view in enumerate(views):
        plotter.subplot(*divmod(index, columns))
        _ = plotter.add_mesh(model, color="lightsteelblue")
        if edges.n_points > 0:  # PyVista refuses to draw an empty mesh, which is what a model without sharp edges gives
            _ = plotter.add_mesh(edges, color="black", line_width=4)  # the surface hides about half of its width
        _ = plotter.add_text(view, font_size=12)
        direction, up = VIEWS[view]
        plotter.view_vector(direction, viewup=up)
    _ = plotter.screenshot(arguments.picture_path)


if __name__ == "__main__":
    main()
