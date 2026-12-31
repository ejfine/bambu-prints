import json
import random
import runpy
import sys
import uuid
from collections.abc import Mapping
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

SCRIPT = Path(__file__).parents[2] / ".devcontainer" / "bambu-studio" / "flatten_presets.py"

type Preset = Mapping[str, object]


def _random_setting() -> str:
    return str(random.random())


def _preset(**content: object) -> Preset:
    return {"type": "machine", "name": str(uuid.uuid4()), "from": "system", "instantiation": "true"} | content


class TestWhenScriptRun:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path, mocker: MockerFixture):
        self.profiles_dir = tmp_path
        self.mocker = mocker

    def _ship(self, *presets: Preset) -> None:
        """Lay out presets the way Bambu Studio ships them: an index by type, and one file for each preset."""
        index: dict[str, list[Preset]] = {
            "machine_model_list": [],
            "machine_list": [],
            "process_list": [],
            "filament_list": [],
        }
        for preset in presets:
            sub_path = f"{preset['type']}/{uuid.uuid4()}.json"
            index[f"{preset['type']}_list"].append({"name": preset["name"], "sub_path": sub_path})
            path = self.profiles_dir / "BBL" / sub_path
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_text(json.dumps(preset))
        _ = (self.profiles_dir / "BBL.json").write_text(json.dumps(index))

    def _run(self) -> None:
        _ = self.mocker.patch.object(sys, "argv", [str(SCRIPT), str(self.profiles_dir)])
        _ = runpy.run_path(str(SCRIPT), run_name="__main__")

    def _complete_preset(self, preset: Preset) -> Preset:
        path = self.profiles_dir / "BBL" / f"{preset['type']}_full" / f"{preset['name']}.json"
        complete: Preset = json.loads(path.read_text())
        return complete

    @pytest.mark.parametrize("preset_type", ["machine", "process", "filament"])
    def test_Given_preset_without_parent__Then_complete_preset_has_all_its_content(self, preset_type: str):
        preset = _preset(type=preset_type, setting=_random_setting())
        self._ship(preset)

        self._run()

        assert self._complete_preset(preset) == preset

    def test_Given_preset_with_parent__Then_own_settings_added_to_inherited_ones_and_win_over_them(self):
        parent = _preset(only_in_parent=_random_setting(), in_both=_random_setting())
        child = _preset(inherits=parent["name"], in_both=_random_setting(), only_in_child=_random_setting())
        self._ship(parent, child)

        self._run()

        assert self._complete_preset(child) == {**child, "only_in_parent": parent["only_in_parent"]}

    def test_Given_parent_has_its_own_parent__Then_settings_inherited_from_both(self):
        grandparent = _preset(only_in_grandparent=_random_setting())
        parent = _preset(inherits=grandparent["name"], only_in_parent=_random_setting())
        child = _preset(inherits=parent["name"])
        self._ship(grandparent, parent, child)

        self._run()

        assert self._complete_preset(child) == {
            **child,
            "only_in_grandparent": grandparent["only_in_grandparent"],
            "only_in_parent": parent["only_in_parent"],
        }

    def test_Given_preset_with_includes__Then_they_win_over_parent_but_not_over_own_settings(self):
        parent = _preset(in_parent_and_first=_random_setting())
        first = _preset(in_parent_and_first=_random_setting(), in_both_includes=_random_setting())
        second = _preset(in_both_includes=_random_setting(), in_second_and_own=_random_setting())
        child = _preset(
            inherits=parent["name"], include=[first["name"], second["name"]], in_second_and_own=_random_setting()
        )
        self._ship(parent, first, second, child)

        self._run()

        complete = self._complete_preset(child)

        assert complete["in_parent_and_first"] == first["in_parent_and_first"]
        assert complete["in_both_includes"] == second["in_both_includes"]
        assert complete["in_second_and_own"] == child["in_second_and_own"]

    def test_Given_preset_not_selectable_in_the_app__Then_only_selectable_presets_written(self):
        base = _preset(instantiation="false")
        selectable = _preset(inherits=base["name"])
        self._ship(base, selectable)

        self._run()

        written = [path.stem for path in (self.profiles_dir / "BBL" / "machine_full").iterdir()]

        assert written == [selectable["name"]]

    def test_Given_preset_name_with_slash__Then_part_before_slash_is_a_folder(self):
        folder, file_stem = str(uuid.uuid4()), str(uuid.uuid4())
        preset = _preset(name=f"{folder}/{file_stem}")
        self._ship(preset)

        self._run()

        assert (self.profiles_dir / "BBL" / "machine_full" / folder / f"{file_stem}.json").is_file()

    def test_Given_printer_model__Then_it_is_copied_next_to_complete_machine_presets(self):
        model = {"type": "machine_model", "name": str(uuid.uuid4()), "model_id": str(uuid.uuid4())}
        self._ship(model)

        self._run()

        copied = json.loads((self.profiles_dir / "BBL" / "machine_full" / f"{model['name']}.json").read_text())

        assert copied == model
