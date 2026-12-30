"""Draw a picture of a 3MF or STL model, without needing a screen: render_preview.py MODEL.3mf PICTURE.png."""
# pragma: exclude file # unit tests run without OpenGL, so tests/integration covers this

import sys

import pyvista as pv
import trimesh


def main(model_path: str, picture_path: str) -> None:
    plotter = pv.Plotter(off_screen=True)
    _ = plotter.add_mesh(pv.wrap(trimesh.load_mesh(model_path)))
    _ = plotter.screenshot(picture_path)


if __name__ == "__main__":
    main(*sys.argv[1:])
