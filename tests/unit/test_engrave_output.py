import json
import random
from typing import TypedDict

import pytest

from tests.unit.engraving import DEPTH_WHEN_NONE_GIVEN
from tests.unit.engraving import FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP
from tests.unit.engraving import LETTER_HEIGHT_WHEN_NONE_GIVEN
from tests.unit.engraving import WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN
from tests.unit.engraving import RunsEngrave
from tests.unit.engraving import middle_of
from tests.unit.engraving import only_part_in
from tests.unit.engraving import write_project_of_a_plate_a_hair_higher_right_of_its_middle
from tests.unit.project_fixtures import JOINTED_BAR_PROJECT
from tests.unit.project_fixtures import PAINTED_BOX_PROJECT

HUNDREDTH = 0.01  # of a millimeter, which nothing printed is finer than


# What the command prints, as these tests read it back. Nothing can prove to the type checker that JSON text has a shape,
# so it is stated once, where the text is parsed. That is safe here because a test that reads a field the command did
# not print fails.
class LetterEngraved(TypedDict):
    letter: str
    solid: float
    cut: float
    others: float


class WordEngraved(TypedDict):
    word: str
    pieces: list[int]
    letters: list[LetterEngraved]


class Engraving(TypedDict):
    part: str
    piece: int
    side: str
    font: str
    letter_height_mm: float
    depth_mm: float
    text_size_mm: dict[str, float]
    text_center_mm: dict[str, float]
    volume_removed_mm3: float
    words: list[WordEngraved]


class TestWhenEngravingReported(RunsEngrave):
    def _printed(self) -> Engraving:
        printed: Engraving = json.loads(self.capsys.readouterr().out)
        return printed

    def test_Then_choices_named_with_those_made_for_the_caller(self):
        letter_height = random.randint(4, 9)
        depth = random.randint(1, 3) / 4

        self._engrave(
            "H",
            "--letter-height",
            str(letter_height),
            "--depth",
            str(depth),
            project_path=PAINTED_BOX_PROJECT,
            side="bottom",
        )

        printed = self._printed()

        choices = {
            "part": only_part_in(PAINTED_BOX_PROJECT).name,
            "piece": 1,
            "side": "bottom",
            "font": str(self.font_path),
            "letter_height_mm": letter_height,
            "depth_mm": depth,
        }
        assert {**printed, **choices} == printed

    def test_When_text_is_turned__Then_its_size_is_that_which_it_reads_with(self):
        self._engrave("H", "--angle", "90", project_path=PAINTED_BOX_PROJECT)

        assert self._printed()["text_size_mm"] == {
            "x": pytest.approx(WIDTH_OF_H_WHEN_NO_HEIGHT_GIVEN, abs=HUNDREDTH),
            "y": pytest.approx(LETTER_HEIGHT_WHEN_NONE_GIVEN, abs=HUNDREDTH),
        }

    def test_When_a_place_is_asked_for__Then_center_says_where_on_the_plate_that_is(self):
        place = f"--at={random.uniform(1, 5)},{random.uniform(1, 5)}"

        self._engrave("H", place, project_path=PAINTED_BOX_PROJECT, side="bottom")

        x, y = middle_of(self._material_removed_from(PAINTED_BOX_PROJECT))

        assert self._printed()["text_center_mm"] == {
            "x": pytest.approx(x, abs=HUNDREDTH),
            "y": pytest.approx(y, abs=HUNDREDTH),
        }

    def test_Then_volume_is_what_the_part_has_lost(self):
        self._engrave("HL", project_path=PAINTED_BOX_PROJECT)

        lost = self._material_removed_from(PAINTED_BOX_PROJECT).volume()

        assert self._printed()["volume_removed_mm3"] == pytest.approx(lost, abs=HUNDREDTH)

    def test_When_a_phrase_runs_across_pieces__Then_each_word_listed_with_the_piece_it_lies_on(self):
        place = f"--at={FROM_THE_MIDDLE_OF_A_PIECE_OF_THE_JOINTED_BAR_TO_ITS_GAP},0"

        self._engrave("I x", place, project_path=JOINTED_BAR_PROJECT)

        words = self._printed()["words"]

        assert [(word["word"], word["pieces"]) for word in words] == [("I", [1]), ("x", [2])]

    def test_Given_surface_a_little_rough__Then_each_letter_listed_with_how_it_sits(self):
        higher_by = 0.08
        write_project_of_a_plate_a_hair_higher_right_of_its_middle(self.project_path, higher_by=higher_by)
        left_half_cut_less_deep = 1 - higher_by / DEPTH_WHEN_NONE_GIVEN / 2

        self._engrave("H", project_path=self.project_path)

        [word] = self._printed()["words"]

        assert word["letters"] == [
            {"letter": "H", "solid": 1, "cut": pytest.approx(left_half_cut_less_deep, abs=0.001), "others": 0}
        ]
