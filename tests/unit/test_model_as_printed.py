import random
from pathlib import Path

import pytest

from bambu_prints import model_as_printed
from tests.unit.project_fixtures import PLATE_FILE
from tests.unit.project_fixtures import TWO_BOXES_PROJECT
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import write_painted_box_project_placed
from tests.unit.project_fixtures import xml


class TestWhenPartsRead:
    """Tests for read_parts directly.

    The scripts that list and draw a model's parts show nothing of what these tests check, which only code that changes
    the project file needs.
    """

    def test_Given_object_scaled_and_moved_by_its_project__Then_part_has_that_placement(self, tmp_path: Path):
        wider, deeper, higher = (random.uniform(0.5, 2) for _ in "xyz")
        x, y, z = (random.uniform(1, 200) for _ in "xyz")
        project_path = tmp_path / "scaled_and_moved.3mf"
        write_painted_box_project_placed([wider, 0, 0, 0, deeper, 0, 0, 0, higher, x, y, z], path=project_path)

        [part] = model_as_printed.read_parts(str(project_path))

        assert part.project_object is not None
        assert part.project_object.placement.tolist() == [
            [pytest.approx(wider), 0, 0, pytest.approx(x)],
            [0, pytest.approx(deeper), 0, pytest.approx(y)],
            [0, 0, pytest.approx(higher), pytest.approx(z)],
            [0, 0, 0, 1],
        ]

    def test_Given_project_with_several_objects__Then_each_part_has_the_number_of_its_object(self):
        items = xml(files_of(TWO_BOXES_PROJECT)[PLATE_FILE]).iterfind("{*}build/{*}item")

        parts = model_as_printed.read_parts(str(TWO_BOXES_PROJECT))

        objects = [part.project_object for part in parts if part.project_object is not None]

        assert [project_object.number for project_object in objects] == [item.attrib["objectid"] for item in items]
