# Modeling: building parts, changing parts, checking and drawing them

## What is installed

- **build123d**, for parts made here. It is pinned to one version because its releases rename and remove
  functions, so what you remember of it may belong to another version. Run the script, and when a name is missing,
  look it up in the installed package under `.venv/lib/python3.13/site-packages/build123d` instead of guessing
  again.
- **trimesh** with **manifold3d**, for changing a downloaded part, which is only a surface of triangles with no
  editable shapes behind it.
- `bambu_prints.check_model` for the facts about a model file, and `bambu_prints.render_preview` for a picture of it.

The first run after the container was rebuilt takes about a minute while the libraries load; later runs take
seconds. Warnings that mention Fontconfig, EGL or an X server are noise from drawing without a screen.

Model in millimeters. Put a part's script in the design's `source` folder and its output in `models`.

## A part made here

```python
"""A name tag: a rounded plate with a name engraved in its top face."""

from pathlib import Path

from build123d import Axis, Box, FontStyle, Mesher, Plane, Text, extrude, fillet

# Sizes in millimeters. Change a value, run the script again, and look at the new picture.
LENGTH = 70.0
WIDTH = 30.0
THICKNESS = 4.0
CORNER_RADIUS = 5.0
TOP_EDGE_RADIUS = 1.0
NAME = "ROBIN"
LETTER_HEIGHT = 12.0  # of a capital letter
ENGRAVING_DEPTH = 0.8
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_STYLE = FontStyle.BOLD

plate = Box(LENGTH, WIDTH, THICKNESS)
plate = fillet(plate.edges().filter_by(Axis.Z), CORNER_RADIUS)
plate = fillet(plate.edges().group_by(Axis.Z)[-1], TOP_EDGE_RADIUS)
capital_height = Text("H", 1, font_path=FONT_PATH, font_style=FONT_STYLE).bounding_box().size.Y
text = Text(NAME, LETTER_HEIGHT / capital_height, font_path=FONT_PATH, font_style=FONT_STYLE)
assert str(text.font_path) == FONT_PATH, f"font not found, got {text.font_path}"
tag = plate - extrude(Plane.XY.offset(THICKNESS / 2) * text, -ENGRAVING_DEPTH)

model_path = Path(__file__).with_suffix(".3mf")
mesher = Mesher()
mesher.add_shape(tag)
mesher.write(model_path)
print(model_path)
```

Run it with `uv run python <the script>`. What the example is there to show:

- **Every size has a name at the top.** A change after a test print is then one number, and the user's own
  measurements have an obvious place to go.
- **The letters are as tall as the number says.** `Text` takes the size of the font, and a capital letter is only
  part of that, about 0.73 of it in this font: asking for 5 would give letters 3.65 mm tall. So the script measures
  a capital at size 1 and divides by it.
- **The font is given as a file and checked.** When the file is not found, build123d quietly uses another installed
  font, and the letters come out in a style and width nobody chose. The assert turns that into an error. It does
  not catch a character that the font lacks, which becomes a box, so look for those in the picture.
- **The rounded font, Nunito ExtraBold, takes two other values**, in this script and in the next one:
  `FONT_PATH = str(Path.home() / ".local/share/fonts/nunito/Nunito-ExtraBold.ttf")` and
  `FONT_STYLE = FontStyle.REGULAR`. The file calls its only weight regular, so with `BOLD` the assert stops the
  script.
- **The file is written by `Mesher`.** build123d's plain STL export has produced triangles with no area, which made
  a sound part look broken to every later check.
- **Edges are rounded as part of the shape**, not left for later.

## Changing a downloaded part

```python
"""Engrave a word into the top face of a downloaded part."""

import sys
from pathlib import Path

import numpy as np
import trimesh
from build123d import FontStyle, Text, extrude

# Sizes in millimeters.
WORD = "ROBIN"
LETTER_HEIGHT = 5.0  # of a capital letter
ENGRAVING_DEPTH = 0.8
OVERSHOOT = 1.0  # the cutter sticks out of the face by this much, so the cut never ends exactly on the surface
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_STYLE = FontStyle.BOLD

source_path, target_path = Path(sys.argv[1]), Path(sys.argv[2])
mesh = trimesh.load(source_path, force="mesh")
assert mesh.is_watertight, "repair the mesh first: a cut needs a closed solid"

capital_height = Text("H", 1, font_path=FONT_PATH, font_style=FONT_STYLE).bounding_box().size.Y
text = Text(WORD, LETTER_HEIGHT / capital_height, font_path=FONT_PATH, font_style=FONT_STYLE)
assert str(text.font_path) == FONT_PATH, f"font not found, got {text.font_path}"
vertices, triangles = extrude(text, ENGRAVING_DEPTH + OVERSHOOT).tessellate(0.01)
cutter = trimesh.Trimesh(vertices=[tuple(vertex) for vertex in vertices], faces=triangles)
top_center = np.array([*mesh.bounds.mean(axis=0)[:2], mesh.bounds[1][2]])
cutter.apply_translation(top_center - [0, 0, ENGRAVING_DEPTH])

engraved = trimesh.boolean.difference([mesh, cutter], engine="manifold")
assert engraved.is_watertight
removed = float(mesh.volume - engraved.volume)
assert removed > 0, "the cutter missed the part"
engraved.export(target_path)
print(f"{target_path}: removed {removed:.1f} cubic mm")
```

The same pattern covers the other changes people ask for: `mesh.apply_scale(1.2)` to make a part bigger,
`trimesh.boolean.union` to add a shape, a cutter turned and moved to another face. Things to know:

- Keep the downloaded file untouched in `models/downloaded` and write the changed part beside it in `models`.
- `force="mesh"` melts a file with several parts into one. To change one part of several, load without it and work
  on the entry you need in the scene's `geometry`.
- A part saved this way keeps its shape only. Colors and print settings stored in a downloaded project are gone,
  so colors get assigned again when slicing: one color per part works, while colors painted onto a single part do
  not survive. When a multi-color download only needs resizing or laying out, leave the file alone and do that in
  the slicer instead.
- Text for an underside has to be mirrored and the cutter moved to the bottom face. Check the result in the
  `bottom` view before believing it.

## Check, then look

```bash
uv run python -m bambu_prints.check_model <model file>
uv run python -m bambu_prints.render_preview <model file> <picture.png>
uv run python -m bambu_prints.render_preview <model file> <picture.png> --view top
```

The picture shows four sides at once, or one side larger with `--view front`, `back`, `top` or `bottom`. A project is
drawn in the colors of its filaments, and a file that names no filaments, such as a part made here, in one neutral
color. Two more options, which go together with each other and with `--view`:

- **`--colors "#FF6A13,#0A2989"`** draws the first filament, the second and so on in these colors, to show a design in
  the colors the user has. Quote the list, and put nothing but a comma between two colors. A filament past the end of
  the list keeps the color it had.
- **`--plate 2`** draws one plate of a project that has several. Without it all plates are drawn side by side, and
  each comes out small.

When a project names filaments without giving their colors, the tool picks a color for each and says so in one line
among the warnings: `This file gives no color for these filaments, so they are drawn in stand-in colors: 1, 3, 4.` That
picture shows where the colors change, not what they are. Draw it again with a color for each of those filaments before
the user sees it, or tell them that the colors are made up.

The check describes each part as it will be printed, which for a file from Bambu Studio is not the plain shape
stored in it. It prints one entry per part:

| Field | What it tells you |
|---|---|
| `name` | The name Bambu Studio shows for the part, or the file's own name for it |
| `plate` | The plate of the project that the part is on; empty when the file has no plates |
| `size_mm`, `size_inches` | Its size along x, y and z as it is placed |
| `fits_printer` | No size over 256 mm |
| `closed_solid` | Every piece is a closed surface. A part made here that is not closed has a modeling mistake, and bodies that touch in it can be counted as separate pieces |
| `pieces` | How many pieces come off the plate. Bodies that overlap or meet over an area print as one, so a base with raised letters is one piece. 0 means that nothing in the part can be printed |
| `smallest_gap_mm` | The narrowest gap between two of its pieces; empty for a part in one piece or not closed. 0.0 means that they meet only along an edge or at a corner, so make them overlap if they belong together |
| `pieces_off_the_bottom` | Pieces whose lowest point is above the part's lowest point, so they would start printing in mid-air |
| `negative_parts` | How many cutter shapes Bambu Studio subtracts from the part when slicing; the check has already cut them away |
| `fragments` | Stray scraps of surface with no volume, which are ignored. Many downloads carry some, and they do no harm |

Both the picture and the check are needed, because each misses what the other catches:

- A detail floating a hundredth of a millimeter above the part looks attached in every picture. `pieces` gives it
  away.
- A word engraved into a hollow passes every number: material was removed and the part is still closed. Only the
  picture shows that nobody can read it.

## Jointed toys

A toy whose parts move after printing, such as a flexible animal, is several pieces printed in place with small
gaps between them. These are among the most popular designs, and they need more care than a solid part.

- **Read `pieces` and `smallest_gap_mm` together.** Eight pieces with gaps of a few tenths of a millimeter is a
  healthy jointed toy. One piece means the joints are fused in the design; a piece off the bottom means a link
  that would print in mid-air.
- **Many are stored as a solid body plus cutter shapes** that Bambu Studio subtracts when slicing
  (`negative_parts` above 0). The joints exist only after that cut.
- **Never save such a part as a plain mesh.** The engraving example above, and any other change made with trimesh,
  writes the shape without its cutters, colors and settings, and the toy then prints as one stiff block. Resize
  and lay out a jointed download in the slicer, where the cutters travel with it.
- **Resizing resizes the gaps.** At 80% a 0.3 mm gap becomes 0.24 mm. Gaps well under 0.2 mm tend to fuse or need
  working loose on this printer's 0.4 mm nozzle, so multiply `smallest_gap_mm` by the new scale before offering a
  smaller size, and prefer making a jointed toy bigger over making it smaller.
- **Keep supports out of the joints.** A design made to print in place needs none there, and support inside a
  joint locks it.
