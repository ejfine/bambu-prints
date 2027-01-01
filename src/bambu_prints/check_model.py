"""List what a picture of a 3MF or STL model does not show about each of its parts.

Run it as `uv run python -m bambu_prints.check_model MODEL`.

Prints a JSON list with one entry for every part the model would leave on the printer's plate; model_as_printed says
what counts as a part and as one of its pieces. An entry holds:

- "name": what the file calls the part. A part that a 3MF leaves unnamed goes by its object number in the file, and an
  STL holds one part, named after the file.
- "plate": which plate of a Bambu Studio project it is on, counted from 1. Null where the file has no plates: an STL, a
  plain 3MF, and a project that lists none.
- "size_mm" and "size_inches": its size along x, y and z, measured where the file places it.
- "closed_solid": whether the skin of every piece is without holes and its triangles all face outward or all inward,
  which a slicer needs to tell inside from outside. False, too, where a hole in a negative part kept it from being cut
  away.
- "pieces": how many pieces it would come off the plate in. Bodies that overlap or meet over an area are one piece, as
  they are once printed. A jointed toy is several, and a detail floating just above the part it should touch shows up
  as one more. Bodies that meet only along an edge or at a corner are two pieces with a gap of 0.0. In a part that is
  not a closed solid, bodies that touch can be counted apart, and then count as off the bottom too.
- "fragments": how many scraps without volume its mesh carried. They are not pieces and are left out of everything.
- "negative_parts": how many negative parts it has for Bambu Studio to cut away from it, which is how a project makes
  the gaps of a jointed toy.
- "smallest_gap_mm": the narrowest gap between two of its pieces, which says how far a jointed toy can be shrunk
  before its joints fuse. Null for a part in one piece, and for one that is not a closed solid.
- "pieces_off_the_bottom": how many pieces start above the part's lowest point, and so would begin printing in mid-air.
- "fits_printer": whether none of the listed sizes is over the printer's build volume.

A part that holds nothing printable, such as an object made only of a modifier, is listed with 0 pieces and null for
everything that would have to be measured.
"""

import argparse
import itertools
import json
import sys

import trimesh

from bambu_prints import model_as_printed

MILLIMETERS_PER_INCH = 25.4
BUILD_VOLUME_MM = 256  # the Bambu Lab P2S prints this far along each of x, y and z
FIRST_REACH_MM = 1  # how far from a piece a gap is looked for at first; the gaps of joints are well within it


def _smallest_gap(pieces: list[trimesh.Trimesh]) -> float:
    # Gaps are looked for nearby first, and further only while nothing is found. Reaching across the whole part at once
    # has every triangle of one piece compared with every triangle of another, which takes many minutes for a detailed
    # toy. The pieces are some distance apart, so the reach gets there.
    solids = [model_as_printed.as_manifold(piece) for piece in pieces]
    reach = float(FIRST_REACH_MM)
    while True:
        gaps = [first.min_gap(second, reach) for first, second in itertools.combinations(solids, 2)]
        if min(gaps) < reach:
            # Listed to the hundredth of a millimeter: a file's numbers are off by less than that, and a printer
            # places nothing more finely.
            return round(min(gaps), 2)
        reach *= 10


def _facts_about(part: model_as_printed.Part) -> dict[str, object]:
    if len(part.pieces) == 0:
        return {
            "name": part.name,
            "plate": part.plate,
            "size_mm": None,
            "size_inches": None,
            "closed_solid": None,
            "pieces": 0,
            "fragments": part.fragments,
            "negative_parts": part.negative_parts,
            "smallest_gap_mm": None,
            "pieces_off_the_bottom": None,
            "fits_printer": None,
        }
    # trimesh.Trimesh offers `extents` and `is_watertight` for what follows, but defines them in a way that hides their
    # types from the type checker, so each is worked out here from what the checker can follow. Every vertex of a
    # piece belongs to a triangle, so the corners of the vertices are the corners of the part.
    pieces = [piece.mesh for piece in part.pieces]
    whole = sum(pieces[1:], start=pieces[0])
    lowest_corner, highest_corner = whole.vertices.min(axis=0), whole.vertices.max(axis=0)
    lengths = dict(zip("xyz", (highest_corner - lowest_corner).tolist(), strict=True))
    size_mm = {axis: round(length, 1) for axis, length in lengths.items()}
    # Judged on the sizes as listed, so that the verdict cannot contradict them: a part exactly as long as the build
    # volume can come out a hair longer when the file places it with a turn.
    fits_printer = True
    if max(size_mm.values()) > BUILD_VOLUME_MM:
        fits_printer = False
    # Closed means that every edge joins exactly two triangles, in each piece and so in all of them together, and that
    # the two face the same side, because a slicer tells inside from outside by where the triangles face.
    closed_solid, triangles_face_one_side = trimesh.graph.is_watertight(trimesh.geometry.faces_to_edges(whole.faces))
    if not triangles_face_one_side:
        closed_solid = False
    if part.left_uncut:
        closed_solid = False
    # The library that measures gaps takes nothing but closed solids.
    smallest_gap = None
    if closed_solid:
        if len(pieces) > 1:
            smallest_gap = _smallest_gap(pieces)
    # Like the fit, judged to the tenth of a millimeter that sizes are listed to. The pieces of a jointed toy start a
    # few hundredths of a millimeter apart in its file, and all of them are laid down in the first layer.
    pieces_off_the_bottom = 0
    for piece in pieces:
        if round(float(piece.vertices[:, 2].min()) - float(lowest_corner[2]), 1) > 0:
            pieces_off_the_bottom += 1
    return {
        "name": part.name,
        "plate": part.plate,
        "size_mm": size_mm,
        "size_inches": {axis: round(length / MILLIMETERS_PER_INCH, 2) for axis, length in lengths.items()},
        "closed_solid": closed_solid,
        "pieces": len(pieces),
        "fragments": part.fragments,
        "negative_parts": part.negative_parts,
        "smallest_gap_mm": smallest_gap,
        "pieces_off_the_bottom": pieces_off_the_bottom,
        "fits_printer": fits_printer,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    _ = parser.add_argument("model_path")
    arguments = parser.parse_args()
    parts = model_as_printed.read_parts(arguments.model_path)
    _ = sys.stdout.write(json.dumps([_facts_about(part) for part in parts]))


if __name__ == "__main__":
    main()
