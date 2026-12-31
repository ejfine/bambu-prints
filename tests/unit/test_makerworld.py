import email.message
import io
import json
import os
import random
import re
import runpy
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import TypedDict

import playwright.sync_api
import pytest
from PIL import Image
from PIL import ImageChops
from pytest_mock import MockerFixture

type Color = tuple[int, int, int]
type Box = tuple[int, int, int, int]
type SiteData = dict[str, object]
type Plates = list[dict[str, int]]

MODULE = "bambu_prints.makerworld"
LIMIT_WHEN_NONE_GIVEN = 6  # written out because instructions that call the script count on this number
# Stands in for the Weston display server. Like the real one in a container, it only works when told to draw on no
# screen at all. Then it opens the display socket it is asked for, and waits to be stopped. It leaves its process id
# in a file beside its own program, and another file there if nothing stops it and it ends by itself.
STAND_IN_FOR_WESTON = """
import os, pathlib, socket, sys, time
pathlib.Path(__file__).with_name("process-id").write_text(str(os.getpid()))
if "--backend=headless" not in sys.argv:
    sys.exit("there is no screen to draw on")
socket_name = next(option.partition("=")[2] for option in sys.argv if option.startswith("--socket="))
listener = socket.socket(socket.AF_UNIX)
listener.bind(os.path.join(os.environ["XDG_RUNTIME_DIR"], socket_name))
time.sleep(3)
pathlib.Path(__file__).with_name("ended-by-itself").touch()
"""
PICTURE_SIZE_ON_IMAGE_HOST = (1600, 1200)  # like the originals on the real host, far larger than a preview needs
COLOR_DRIFT_FROM_SAVING_AS_JPEG = 4
SECONDS_PER_MINUTE = 60
PRINTER = "P2S"  # written out because it is the one printer this project designs for
# Any colors would do that cannot be taken for each other, for a sheet's white background or for its black marks.
COLORS_EASY_TO_TELL_APART: list[Color] = [(200, 30, 30), (30, 160, 60), (30, 60, 200), (220, 180, 30)]


# The four classes below describe what the script prints, as these tests read it back. Nothing can prove to the type
# checker that JSON text has a shape, so each test class states it once, where it parses the text. That is safe here
# because a test that reads a field the script did not print fails.
class ModelListed(TypedDict):
    label: str
    picture: str | None
    title: str
    url: str
    designer: str
    likes: int
    downloads: int
    prints: int


class ModelsFound(TypedDict):
    sheet: str | None
    results: list[ModelListed]


class PrintFileListed(TypedDict):
    name: str
    plates: int
    minutes: int
    grams: int
    time_and_weight_are_for: str
    rating: float | None
    ratings: int


class ModelDescribed(TypedDict):
    title: str
    url: str
    designer: str
    license: str
    print_files: list[PrintFileListed]
    sheet: str | None
    pictures: dict[str, str | None]


def _random_color() -> Color:
    return random.randint(0, 255), random.randint(0, 255), random.randint(0, 255)


def _saved(path: str | None) -> str:
    assert path is not None, "the script saved nothing here"
    return path


def _box_around(color: Color, *, sheet_path: str) -> Box:
    """Find the smallest box on the sheet that holds every pixel of the color, as its left, top, right and bottom.

    A pixel counts as of the color when no part of it is further off than saving a picture as a JPEG can move it.
    """
    with Image.open(sheet_path) as sheet:
        difference = ImageChops.difference(sheet.convert("RGB"), Image.new("RGB", sheet.size, color))
    red_close, green_close, blue_close = (
        part.point(lambda off: 255 * (off <= COLOR_DRIFT_FROM_SAVING_AS_JPEG)) for part in difference.split()
    )
    box = ImageChops.darker(ImageChops.darker(red_close, green_close), blue_close).getbbox()
    assert box is not None, f"no picture of color {color} on the sheet"
    return box


def _in_reading_order(colors: list[Color], *, sheet_path: str) -> list[Color]:
    """Sort the colors by where their pictures are on the sheet, reading left to right and then down.

    A picture counts as below another when it starts under where the other ends, so nothing here depends on how big the
    sheet draws them or how many it puts in a row.
    """
    boxes = {color: _box_around(color, sheet_path=sheet_path) for color in colors}

    def place(color: Color) -> tuple[int, int]:
        left, top, _, _ = boxes[color]
        return len([1 for _, _, _, bottom in boxes.values() if bottom <= top]), left

    return sorted(colors, key=place)


def _halves_of_the_part_showing(color: Color, *, sheet_path: str) -> tuple[Image.Image, Image.Image]:
    with Image.open(sheet_path) as sheet:
        part = sheet.convert("RGB").crop(_box_around(color, sheet_path=sheet_path))
    middle = part.width // 2
    return part.crop((0, 0, middle, part.height)), part.crop((middle, 0, part.width, part.height))


def _width_of(picture_path: str) -> int:
    with Image.open(picture_path) as picture:
        return picture.width


def _empty_width_right_of(color: Color, *, sheet_path: str) -> int:
    _, _, right, _ = _box_around(color, sheet_path=sheet_path)
    return _width_of(sheet_path) - right


def _shows(picture_path: str, color: Color) -> bool:
    with Image.open(picture_path) as picture:
        shown = picture.convert("RGB").getpixel((0, 0))
    assert isinstance(shown, tuple)
    drifts = [abs(shown_part - part) for shown_part, part in zip(shown, color, strict=True)]
    return max(drifts) <= COLOR_DRIFT_FROM_SAVING_AS_JPEG


def _picture_address() -> str:
    return f"https://{uuid.uuid4()}.example/{uuid.uuid4()}.jpeg"


def _model_in_search_results(**changed: object) -> SiteData:
    return {
        "id": random.randint(1, 10**7),
        "slug": str(uuid.uuid4()),
        "title": str(uuid.uuid4()),
        "cover": _picture_address(),
        "designCreator": {"name": str(uuid.uuid4())},
        "likeCount": random.randint(0, 10**5),
        "downloadCount": random.randint(0, 10**5),
        "printCount": random.randint(0, 10**5),
        "nsfw": False,
    } | changed


def _plates(count: int, *, minutes_each: int, grams_each: int) -> Plates:
    return [{"prediction": minutes_each * SECONDS_PER_MINUTE, "weight": grams_each} for _ in range(count)]


def _print_file(
    *, made_for: str, plates: Plates, also_sliced_for: dict[str, Plates] | None = None, **changed: object
) -> SiteData:
    # the site gives a print file's time and weight plate by plate, and their totals beside them
    if also_sliced_for is None:
        also_sliced_for = {}
    how_it_was_sliced = {"compatibility": {"devProductName": made_for}, "plates": plates}
    sliced_for_other_printers = [
        {"devProductName": printer, "modelInfo": {"plates": their_plates}}
        for printer, their_plates in also_sliced_for.items()
    ]
    ratings = random.randint(1, 500)
    return {
        "title": str(uuid.uuid4()),
        "prediction": sum(plate["prediction"] for plate in plates),
        "weight": sum(plate["weight"] for plate in plates),
        "ratingCount": ratings,
        "ratingScoreTotal": ratings * random.randint(1, 5),
        "extention": {  # spellchecker:disable-line
            "modelInfo": how_it_was_sliced,
            "otherCompatibilityModelInfo": sliced_for_other_printers,
        },
    } | changed


def _any_print_file(**changed: object) -> SiteData:
    plates = _plates(random.randint(1, 5), minutes_each=random.randint(1, 100), grams_each=random.randint(1, 100))
    return _print_file(made_for=str(uuid.uuid4()), plates=plates) | changed


def _model_on_its_page(*print_files: SiteData, pictures_at: Sequence[str] = (), **changed: object) -> SiteData:
    return {
        "title": str(uuid.uuid4()),
        "designCreator": {"name": str(uuid.uuid4())},
        "license": str(uuid.uuid4()),
        "instances": list(print_files),
        "designExtension": {"design_pictures": [{"url": address} for address in pictures_at]},
    } | changed


class _WithSiteDisplayAndImageHostStoodIn:
    @pytest.fixture(autouse=True)
    def _setup(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        capfd: pytest.CaptureFixture[str],
    ):
        self.mocker = mocker
        self.capfd = capfd
        self.folder = tmp_path / "found"
        self.folder.mkdir()
        self.weston_path = tmp_path / "programs" / "weston"
        self.weston_path.parent.mkdir()
        _ = self.weston_path.write_text(f"#!{sys.executable}{STAND_IN_FOR_WESTON}")
        self.weston_path.chmod(0o755)
        self.display_process_id_path = self.weston_path.with_name("process-id")
        self.display_ended_by_itself_path = self.weston_path.with_name("ended-by-itself")
        monkeypatch.setenv("PATH", str(self.weston_path.parent))
        playwright_started = mocker.patch.object(playwright.sync_api, playwright.sync_api.sync_playwright.__name__)
        self.chromium = playwright_started.return_value.__enter__.return_value.chromium
        self.browser = self.chromium.launch.return_value
        self.page = self.browser.new_page.return_value
        self.colors_on_image_host: dict[str, Color] = {}
        self.addresses_image_host_refuses: set[str] = set()
        self.addresses_image_host_answers_without_a_picture: set[str] = set()
        self.image_host = mocker.patch.object(
            urllib.request, urllib.request.urlopen.__name__, side_effect=self._answer_as_image_host
        )

    def _answer_as_image_host(self, address: str, **_: object) -> io.BytesIO:
        plain_address, __, options = address.partition("?")
        if plain_address in self.addresses_image_host_refuses:
            raise urllib.error.HTTPError(address, 404, "Not Found", email.message.Message(), None)
        if plain_address in self.addresses_image_host_answers_without_a_picture:
            return io.BytesIO(str(uuid.uuid4()).encode())
        picture = Image.new(
            "RGB", PICTURE_SIZE_ON_IMAGE_HOST, self.colors_on_image_host.get(plain_address, (128, 128, 128))
        )
        # the real host sends a copy scaled to the width it is asked for in this way, and the original otherwise
        width_asked_for = re.fullmatch(r"x-oss-process=image/resize,w_(\d+)", options)
        if width_asked_for is not None:
            width = int(width_asked_for[1])
            picture = picture.resize((width, width * picture.height // picture.width))
        encoded = io.BytesIO()
        picture.save(encoded, "PNG")
        return io.BytesIO(encoded.getvalue())

    def _site_embeds(self, page_data: SiteData) -> None:
        # MakerWorld puts the data its own scripts draw the page from in a script element, as JSON
        self.page.locator.return_value.evaluate.return_value = json.dumps({"props": {"pageProps": page_data}})

    def _run(self, *arguments: str) -> tuple[str, str]:
        _ = self.mocker.patch.object(sys, "argv", [MODULE, *arguments])
        _ = runpy.run_module(MODULE, run_name="__main__")
        shown = self.capfd.readouterr()
        return shown.out, shown.err


class TestWhenSearchRun(_WithSiteDisplayAndImageHostStoodIn):
    def _search(self, *options: str, words: str | None = None) -> ModelsFound:
        if words is None:
            words = str(uuid.uuid4())
        output, _ = self._run("search", words, str(self.folder), *options)
        found: ModelsFound = json.loads(output)
        return found

    def test_Given_site_lists_a_model__Then_model_listed_on_screen_and_in_a_file_in_the_folder(self):
        cover, cover_color, designer = _picture_address(), _random_color(), str(uuid.uuid4())
        model = _model_in_search_results(cover=cover, designCreator={"name": designer})
        self.colors_on_image_host[cover] = cover_color
        self._site_embeds({"designs": [model]})

        found = self._search()

        listed = found["results"][0]
        saved = json.loads((self.folder / "results.json").read_text())
        picture = _saved(listed["picture"])

        assert saved == found
        assert Path(picture).parent == self.folder
        assert _shows(picture, cover_color)
        assert _width_of(picture) < PICTURE_SIZE_ON_IMAGE_HOST[0]
        self.image_host.assert_called_once()
        assert self.image_host.call_args.kwargs["timeout"] > 0
        assert listed["title"] == model["title"]
        assert listed["url"] == f"https://makerworld.com/en/models/{model['id']}-{model['slug']}"
        assert listed["designer"] == designer
        assert listed["likes"] == model["likeCount"]
        assert listed["downloads"] == model["downloadCount"]
        assert listed["prints"] == model["printCount"]

    def test_Given_site_lists_several_models__Then_each_has_a_letter_in_the_sites_order(self):
        first, second, third = (_model_in_search_results() for _ in range(3))
        self._site_embeds({"designs": [first, second, third]})

        found = self._search()

        titles_by_label = {listed["label"]: listed["title"] for listed in found["results"]}

        assert titles_by_label == {"A": first["title"], "B": second["title"], "C": third["title"]}

    def test_Given_title_with_spaces_around_it__Then_title_listed_without_them(self):
        title = str(uuid.uuid4())
        self._site_embeds({"designs": [_model_in_search_results(title=f" {title} ")]})

        found = self._search()

        assert found["results"][0]["title"] == title

    def test_Given_one_more_model_than_the_limit_when_none_given__Then_only_that_many_listed_from_the_top(self):
        models = [_model_in_search_results() for _ in range(LIMIT_WHEN_NONE_GIVEN + 1)]
        self._site_embeds({"designs": models})

        found = self._search()

        listed_titles = [listed["title"] for listed in found["results"]]

        assert listed_titles == [model["title"] for model in models[:LIMIT_WHEN_NONE_GIVEN]]

    def test_Given_models_with_covers_that_differ__Then_sheet_shows_the_covers_in_the_order_of_their_letters(self):
        colors = random.sample(COLORS_EASY_TO_TELL_APART, k=len(COLORS_EASY_TO_TELL_APART))
        covers = [_picture_address() for _ in colors]
        self.colors_on_image_host.update(zip(covers, colors, strict=True))
        self._site_embeds({"designs": [_model_in_search_results(cover=cover) for cover in covers]})

        found = self._search()

        assert _in_reading_order(colors, sheet_path=_saved(found["sheet"])) == colors

    def test_Given_two_models_whose_covers_look_the_same__Then_sheet_marks_each_cover_with_something_of_its_own(self):
        color = random.choice(COLORS_EASY_TO_TELL_APART)
        covers = [_picture_address(), _picture_address()]
        self.colors_on_image_host.update(dict.fromkeys(covers, color))
        self._site_embeds({"designs": [_model_in_search_results(cover=cover) for cover in covers]})

        found = self._search()

        first_cover, second_cover = _halves_of_the_part_showing(color, sheet_path=_saved(found["sheet"]))
        look_the_same = first_cover.tobytes() == second_cover.tobytes()

        assert first_cover.size == second_cover.size
        assert not look_the_same

    def test_Given_image_host_refuses_one_cover__Then_that_model_listed_without_a_picture_and_the_next_with_one(self):
        refused_cover = _picture_address()
        refused, served = _model_in_search_results(cover=refused_cover), _model_in_search_results()
        self.addresses_image_host_refuses.add(refused_cover)
        self._site_embeds({"designs": [refused, served]})

        found = self._search()

        without_picture, with_picture = found["results"]

        assert without_picture["title"] == refused["title"]
        assert without_picture["picture"] is None
        assert Path(_saved(with_picture["picture"])).exists()

    def test_Given_image_host_answers_for_a_cover_with_something_else__Then_model_listed_without_a_picture(self):
        cover = _picture_address()
        model = _model_in_search_results(cover=cover)
        self.addresses_image_host_answers_without_a_picture.add(cover)
        self._site_embeds({"designs": [model]})

        found = self._search()

        listed = found["results"][0]

        assert listed["title"] == model["title"]
        assert listed["picture"] is None

    def test_Given_cover_address_that_is_not_https__Then_it_is_not_fetched_and_model_listed_without_a_picture(self):
        other_scheme = random.choice(["http", "file", "ftp"])
        model = _model_in_search_results(cover=f"{other_scheme}://{uuid.uuid4()}.example/{uuid.uuid4()}.jpeg")
        self._site_embeds({"designs": [model]})

        found = self._search()

        listed = found["results"][0]

        assert listed["title"] == model["title"]
        assert listed["picture"] is None
        self.image_host.assert_not_called()

    def test_Given_one_more_model_than_the_limit__When_limit_given__Then_only_that_many_listed_from_the_top(self):
        limit = random.randint(1, LIMIT_WHEN_NONE_GIVEN - 1)  # few enough that only the option can cut the list
        models = [_model_in_search_results() for _ in range(limit + 1)]
        self._site_embeds({"designs": models})

        found = self._search("--limit", str(limit))

        listed_titles = [listed["title"] for listed in found["results"]]

        assert listed_titles == [model["title"] for model in models[:limit]]

    def test_Given_model_marked_not_safe_for_work_among_others__Then_it_is_left_out_and_letters_have_no_gap(self):
        before, after = _model_in_search_results(), _model_in_search_results()
        self._site_embeds({"designs": [before, _model_in_search_results(nsfw=True), after]})

        found = self._search()

        titles_by_label = {listed["label"]: listed["title"] for listed in found["results"]}

        assert titles_by_label == {"A": before["title"], "B": after["title"]}

    def test_Then_browser_opens_a_window_on_a_display_started_for_it(self):
        display_ready_at_launch: list[bool] = []

        def note_whether_display_ready(**options: object) -> object:
            environment = options["env"]
            assert isinstance(environment, dict)
            display_socket = Path(str(environment["XDG_RUNTIME_DIR"]), str(environment["WAYLAND_DISPLAY"]))
            display_ready_at_launch.append(display_socket.is_socket())
            return self.browser

        self.chromium.launch.side_effect = note_whether_display_ready
        self._site_embeds({"designs": []})

        _ = self._search()

        self.chromium.launch.assert_called_once()
        launch_options = self.chromium.launch.call_args.kwargs

        assert display_ready_at_launch == [True]
        assert launch_options["headless"] is False
        assert "--ozone-platform=wayland" in launch_options["args"]

    def test_Given_display_program_writes_messages__Then_they_are_not_shown(self):
        message = str(uuid.uuid4())
        writes_messages = f"import sys\nprint({message!r}, flush=True)\nprint({message!r}, file=sys.stderr, flush=True)"
        _ = self.weston_path.write_text(f"#!{sys.executable}\n{writes_messages}{STAND_IN_FOR_WESTON}")
        self._site_embeds({"designs": []})

        output, errors = self._run("search", str(uuid.uuid4()), str(self.folder))

        assert self.display_process_id_path.exists()
        assert message not in output
        assert message not in errors

    def test_Then_nothing_is_left_of_the_browser_or_the_display_afterwards(self):
        self._site_embeds({"designs": []})

        _ = self._search()

        display_process_id = int(self.display_process_id_path.read_text())
        display_folder = Path(self.chromium.launch.call_args.kwargs["env"]["XDG_RUNTIME_DIR"])

        self.browser.close.assert_called_once_with()
        with pytest.raises(ProcessLookupError):  # noqa: PT011 # the type alone says that the process is gone
            os.kill(display_process_id, 0)
        assert not self.display_ended_by_itself_path.exists()
        assert not display_folder.exists()

    def test_Given_page_never_shows_its_data__Then_exits_naming_the_address_it_tried_and_leaves_nothing_running(self):
        self.page.locator.return_value.evaluate.side_effect = playwright.sync_api.TimeoutError(str(uuid.uuid4()))

        with pytest.raises(SystemExit) as exit_info:  # noqa: PT011 # the message is checked below, against the address
            _ = self._search()

        address_tried = self.page.goto.call_args.args[0]

        assert address_tried in str(exit_info.value.code)
        self.browser.close.assert_called_once_with()
        assert self.display_process_id_path.exists()
        assert not self.display_ended_by_itself_path.exists()

    def test_Given_chromium_does_not_start__Then_exits_saying_how_to_install_it_and_what_playwright_said(self):
        playwright_said = str(uuid.uuid4())
        self.chromium.launch.side_effect = playwright.sync_api.Error(playwright_said)

        with pytest.raises(SystemExit) as exit_info:  # noqa: PT011 # the message is checked below, part by part
            _ = self._search()

        message = str(exit_info.value.code)

        assert "uv run playwright install chromium" in message
        assert playwright_said in message

    def test_Given_display_program_ends_before_its_display_is_ready__Then_exits_without_launching_the_browser(self):
        _ = self.weston_path.write_text(f"#!{sys.executable}\nraise SystemExit(1)")

        with pytest.raises(SystemExit) as exit_info:  # noqa: PT011 # its message is fixed, so only its presence is checked
            _ = self._search()

        assert isinstance(exit_info.value.code, str)
        self.chromium.launch.assert_not_called()

    def test_Given_display_program_never_opens_its_display__Then_gives_up_and_stops_it_without_launching_the_browser(
        self,
    ):
        left_running = (
            f"import pathlib, time; time.sleep(3); pathlib.Path({str(self.display_ended_by_itself_path)!r}).touch()"
        )
        _ = self.mocker.patch.object(time, time.sleep.__name__)
        _ = self.weston_path.write_text(f"#!{sys.executable}\n{left_running}")

        with pytest.raises(SystemExit) as exit_info:  # noqa: PT011 # its message is fixed, so only its presence is checked
            _ = self._search()

        assert isinstance(exit_info.value.code, str)
        self.chromium.launch.assert_not_called()
        assert not self.display_ended_by_itself_path.exists()

    def test_Given_site_data_without_a_field_the_script_reads__Then_exits_naming_the_missing_field(self):
        model = _model_in_search_results()
        missing_field = random.choice(list(model))
        del model[missing_field]
        self._site_embeds({"designs": [model]})

        with pytest.raises(SystemExit, match=missing_field):
            _ = self._search()

    def test_Given_output_folder_and_its_parent_do_not_exist_yet__Then_folder_made_and_filled(self):
        self.folder = self.folder / str(uuid.uuid4()) / str(uuid.uuid4())
        self._site_embeds({"designs": [_model_in_search_results()]})

        found = self._search()

        assert Path(_saved(found["results"][0]["picture"])).parent == self.folder
        assert (self.folder / "results.json").exists()

    def test_Given_site_lists_no_models__Then_nothing_listed_and_no_sheet_made(self):
        self._site_embeds({"designs": []})

        found = self._search()

        files_made = [made.name for made in self.folder.iterdir()]

        assert found["results"] == []
        assert found["sheet"] is None
        assert files_made == ["results.json"]

    def test_When_words_hold_a_space_and_an_ampersand__Then_site_searched_for_exactly_those_words(self):
        words = f"{uuid.uuid4()} & {uuid.uuid4()}"
        self._site_embeds({"designs": []})

        _ = self._search(words=words)

        self.page.goto.assert_called_once()
        address = urllib.parse.urlsplit(str(self.page.goto.call_args.args[0]))

        assert f"{address.scheme}://{address.netloc}{address.path}" == "https://makerworld.com/en/search/models"
        assert urllib.parse.parse_qs(address.query) == {"keyword": [words]}


class TestWhenPageRun(_WithSiteDisplayAndImageHostStoodIn):
    def _page(self, *options: str) -> ModelDescribed:
        self.address = f"https://makerworld.com/en/models/{random.randint(1, 10**7)}-{uuid.uuid4()}"
        output, _ = self._run("page", self.address, str(self.folder), *options)
        found: ModelDescribed = json.loads(output)
        return found

    def test_Given_site_shows_a_model__Then_model_described_on_screen_and_in_a_file_in_the_folder(self):
        title, designer = str(uuid.uuid4()), str(uuid.uuid4())
        model = _model_on_its_page(title=f" {title} ", designCreator={"name": designer})
        self._site_embeds({"design": model})

        found = self._page()

        saved = json.loads((self.folder / "page.json").read_text())

        assert saved == found
        assert found["title"] == title
        assert found["url"] == self.address
        assert found["designer"] == designer
        assert found["license"] == model["license"]

    def test_Given_print_file_sliced_only_for_another_printer__Then_listed_with_its_own_time_and_weight_for_that_printer(
        self,
    ):
        name, printer = str(uuid.uuid4()), str(uuid.uuid4())
        plate_count, minutes_each, grams_each = random.randint(1, 5), random.randint(1, 100), random.randint(1, 100)
        print_file = _print_file(
            title=f" {name} ",
            made_for=printer,
            plates=_plates(plate_count, minutes_each=minutes_each, grams_each=grams_each),
        )
        self._site_embeds({"design": _model_on_its_page(print_file)})

        found = self._page()

        listed = found["print_files"][0]

        assert listed["name"] == name
        assert listed["plates"] == plate_count
        assert listed["minutes"] == plate_count * minutes_each
        assert listed["grams"] == plate_count * grams_each
        assert listed["time_and_weight_are_for"] == printer

    def test_Given_print_file_also_sliced_for_this_printer__Then_listed_with_this_printers_time_and_weight(self):
        plate_count, minutes_each, grams_each = random.randint(1, 5), random.randint(1, 100), random.randint(1, 100)
        print_file = _print_file(
            made_for=str(uuid.uuid4()),
            plates=_plates(plate_count, minutes_each=minutes_each + 1, grams_each=grams_each + 1),
            also_sliced_for={
                str(uuid.uuid4()): _plates(plate_count, minutes_each=minutes_each + 2, grams_each=grams_each + 2),
                PRINTER: _plates(plate_count, minutes_each=minutes_each, grams_each=grams_each),
            },
        )
        self._site_embeds({"design": _model_on_its_page(print_file)})

        found = self._page()

        listed = found["print_files"][0]

        assert listed["minutes"] == plate_count * minutes_each
        assert listed["grams"] == plate_count * grams_each
        assert listed["time_and_weight_are_for"] == PRINTER

    def test_Given_print_file_whose_ratings_average_between_tenths__Then_listed_with_the_average_to_one_decimal(self):
        ratings, stars_in_all = 9, 41  # 4.555 on average, which rounds to 4.6 and would be 4.5 with the rest cut off
        print_file = _any_print_file(ratingCount=ratings, ratingScoreTotal=stars_in_all)
        self._site_embeds({"design": _model_on_its_page(print_file)})

        found = self._page()

        listed = found["print_files"][0]

        assert listed["rating"] == 4.6  # noqa: PLR2004 # explained where the ratings are defined
        assert listed["ratings"] == ratings

    def test_Given_print_file_that_nobody_has_rated__Then_listed_without_a_rating(self):
        print_file = _any_print_file(ratingCount=0, ratingScoreTotal=0)
        self._site_embeds({"design": _model_on_its_page(print_file)})

        found = self._page()

        listed = found["print_files"][0]

        assert listed["name"] == print_file["title"]
        assert listed["rating"] is None
        assert listed["ratings"] == 0

    def test_Given_model_with_pictures__Then_each_saved_under_its_number_and_all_shown_on_a_sheet_in_that_order(self):
        first_color, second_color = random.sample(COLORS_EASY_TO_TELL_APART, k=2)
        first_address, second_address = _picture_address(), _picture_address()
        self.colors_on_image_host.update({first_address: first_color, second_address: second_color})
        self._site_embeds({"design": _model_on_its_page(pictures_at=[first_address, second_address])})

        found = self._page()

        first_saved, second_saved = _saved(found["pictures"]["1"]), _saved(found["pictures"]["2"])
        colors_in_order = _in_reading_order([second_color, first_color], sheet_path=_saved(found["sheet"]))

        assert Path(first_saved).parent == self.folder
        assert _shows(first_saved, first_color)
        assert _shows(second_saved, second_color)
        assert colors_in_order == [first_color, second_color]

    def test_Given_one_more_picture_than_the_limit_when_none_given__Then_only_that_many_saved_from_the_top(self):
        addresses = [_picture_address() for _ in range(LIMIT_WHEN_NONE_GIVEN + 1)]
        self._site_embeds({"design": _model_on_its_page(pictures_at=addresses)})

        found = self._page()

        fetched = [fetch.args[0].partition("?")[0] for fetch in self.image_host.call_args_list]

        assert fetched == addresses[:LIMIT_WHEN_NONE_GIVEN]
        assert list(found["pictures"]) == [str(number) for number in range(1, LIMIT_WHEN_NONE_GIVEN + 1)]

    def test_Given_one_more_picture_than_the_limit__When_limit_given__Then_only_that_many_saved_from_the_top(self):
        limit = random.randint(1, LIMIT_WHEN_NONE_GIVEN - 1)  # few enough that only the option can cut the list
        addresses = [_picture_address() for _ in range(limit + 1)]
        self._site_embeds({"design": _model_on_its_page(pictures_at=addresses)})

        found = self._page("--limit", str(limit))

        fetched = [fetch.args[0].partition("?")[0] for fetch in self.image_host.call_args_list]

        assert fetched == addresses[:limit]
        assert list(found["pictures"]) == [str(number) for number in range(1, limit + 1)]

    def test_When_address_is_on_a_site_whose_name_only_begins_like_makerworlds__Then_refused_without_a_browser(self):
        address = f"https://makerworld.com.{uuid.uuid4()}.example/en/models/{random.randint(1, 10**7)}"

        with pytest.raises(SystemExit, match=re.escape(address)):
            _ = self._run("page", address, str(self.folder))

        self.chromium.launch.assert_not_called()

    def test_Given_model_with_one_picture__Then_sheet_is_no_wider_than_the_picture(self):
        color = random.choice(COLORS_EASY_TO_TELL_APART)
        address = _picture_address()
        self.colors_on_image_host[address] = color
        self._site_embeds({"design": _model_on_its_page(pictures_at=[address])})

        found = self._page()

        assert _empty_width_right_of(color, sheet_path=_saved(found["sheet"])) == 0

    def test_Given_print_file_whose_time_is_seconds_short_of_whole_minutes__Then_listed_to_the_nearest_minute(self):
        minutes = random.randint(1, 100)
        under_half_a_minute = random.randint(1, SECONDS_PER_MINUTE // 2 - 1)
        plates: Plates = [
            {"prediction": minutes * SECONDS_PER_MINUTE - under_half_a_minute, "weight": random.randint(1, 100)}
        ]
        print_file = _print_file(made_for=str(uuid.uuid4()), plates=plates)
        self._site_embeds({"design": _model_on_its_page(print_file)})

        found = self._page()

        assert found["print_files"][0]["minutes"] == minutes
