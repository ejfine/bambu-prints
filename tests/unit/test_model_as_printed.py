import random
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from bambu_prints import model_as_printed
from tests.unit.project_fixtures import PAINTED_BOX_PROJECT
from tests.unit.project_fixtures import PLATE_FILE
from tests.unit.project_fixtures import files_of
from tests.unit.project_fixtures import write_project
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
        files = files_of(PAINTED_BOX_PROJECT)
        plate = xml(files[PLATE_FILE])
        [item] = plate.iterfind("{*}build/{*}item")
        item.set("transform", f"{wider} 0 0 0 {deeper} 0 0 0 {higher} {x} {y} {z}")
        files[PLATE_FILE] = ET.tostring(plate)
        write_project(files, path=project_path)

        [part] = model_as_printed.read_parts(str(project_path))

        assert part.project_object is not None
        assert part.project_object.placement.tolist() == [
            [pytest.approx(wider), 0, 0, pytest.approx(x)],
            [0, pytest.approx(deeper), 0, pytest.approx(y)],
            [0, 0, pytest.approx(higher), pytest.approx(z)],
            [0, 0, 0, 1],
        ]
