"""Look at MakerWorld through a real browser window, and save what it shows.

`uv run python -m bambu_prints.makerworld search WORDS FOLDER` lists the models that match the words, saves each one's
cover picture in the folder, and puts the covers on one sheet with a letter on each, so that a person can choose by
letter.

`uv run python -m bambu_prints.makerworld page ADDRESS FOLDER` describes the model on that page: its print files, each
with its rating and with its time and weight for the P2S where the site has them, and its pictures, saved in the folder
and put on one numbered sheet.

Each prints what it found as JSON, and saves the same text in the folder. `--limit` sets how many models or pictures.

The window opens on a display that shows nothing: MakerWorld answers a browser that has no window with its security
check instead of the page. Titles and names in the output were written by strangers on the site.
"""

import argparse
import io
import json
import math
import os
import string
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TypedDict
from typing import cast

from PIL import Image
from PIL import ImageDraw
from PIL import ImageFont
from PIL import ImageOps
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

SITE = "https://makerworld.com"
PRINTER = "P2S"  # the site lists a time and weight for each printer model that a print file was sliced for
SECONDS_PER_MINUTE = 60
SECONDS_TO_WAIT_FOR_DISPLAY = 5
SECONDS_BETWEEN_LOOKS_FOR_DISPLAY = 0.05
PICTURE_WIDTH = 800  # the originals can be several megabytes each, and the image host resizes them on request
SECONDS_TO_WAIT_FOR_PICTURE = 30
SHEET_COLUMNS = 3
SHEET_CELL_SIZE = 400
SHEET_LABEL_SIZE = 90
SHEET_LABEL_FONT_SIZE = 70


# The classes from here to _PageData describe the parts of MakerWorld's data that this script reads, under the site's
# own field names.
class _Named(TypedDict):
    name: str


class _ListedDesign(TypedDict):
    id: int
    slug: str
    title: str
    cover: str
    designCreator: _Named
    likeCount: int
    downloadCount: int
    printCount: int
    nsfw: bool


class _Plate(TypedDict):
    prediction: int
    weight: int


class _Plates(TypedDict):
    plates: list[_Plate]


class _MadeFor(TypedDict):
    devProductName: str


class _OwnSlicing(_Plates):
    compatibility: _MadeFor


class _SlicingForAnotherPrinter(TypedDict):
    devProductName: str
    modelInfo: _Plates


class _PrintFileDetails(TypedDict):
    modelInfo: _OwnSlicing
    otherCompatibilityModelInfo: list[_SlicingForAnotherPrinter]


class _PrintFile(TypedDict):
    title: str
    prediction: int
    weight: int
    ratingCount: int
    ratingScoreTotal: int
    extention: _PrintFileDetails  # spellchecker:disable-line


class _Picture(TypedDict):
    url: str


class _DesignPictures(TypedDict):
    design_pictures: list[_Picture]


class _Design(TypedDict):
    title: str
    designCreator: _Named
    license: str
    instances: list[_PrintFile]
    designExtension: _DesignPictures


class _PageData(TypedDict):
    # A search page carries the first of these and a model's page the second. Reading the one that a page lacks ends
    # the run the same way as any other missing field.
    designs: list[_ListedDesign]
    design: _Design


class _DisplayError(SystemExit):
    def __init__(self) -> None:
        super().__init__("Weston did not start, so the browser has no display to open its window on")


class _BrowserError(SystemExit):
    def __init__(self, playwright_said: PlaywrightError) -> None:
        super().__init__(
            f"Chromium did not start. If it is not installed, run: uv run playwright install chromium\n{playwright_said}"
        )


class _PageNotShownError(SystemExit):
    def __init__(self, url: str) -> None:
        super().__init__(
            f"MakerWorld did not show the page at {url}: its security check stopped the browser, or the site has "
            "changed and this script needs updating"
        )


class _OtherSiteError(SystemExit):
    def __init__(self, url: str) -> None:
        super().__init__(f"{url} is not a page on {SITE}")


class _SiteChangedError(SystemExit):
    def __init__(self, missing_field: KeyError) -> None:
        super().__init__(
            f"MakerWorld's page data has no {missing_field}: the site has changed, and this script needs updating"
        )


def _started(weston: subprocess.Popen[bytes], *, display_socket: Path) -> bool:
    for _ in range(round(SECONDS_TO_WAIT_FOR_DISPLAY / SECONDS_BETWEEN_LOOKS_FOR_DISPLAY)):
        if display_socket.is_socket():
            return True
        if weston.poll() is not None:
            return False
        time.sleep(SECONDS_BETWEEN_LOOKS_FOR_DISPLAY)
    return False


@contextmanager
def _display() -> Generator[dict[str, str]]:
    """Run a display that shows nothing, for as long as the caller needs it.

    Yields the variables that a program needs in its environment to open its window on that display.
    """
    with tempfile.TemporaryDirectory() as runtime_dir:
        display = {"XDG_RUNTIME_DIR": runtime_dir, "WAYLAND_DISPLAY": "makerworld"}
        command = ["weston", "--backend=headless", f"--socket={display['WAYLAND_DISPLAY']}"]
        environment = {**os.environ, "XDG_RUNTIME_DIR": runtime_dir}
        with subprocess.Popen(  # noqa: S603 # none of this comes from the caller
            command, env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as weston:
            try:
                if not _started(weston, display_socket=Path(runtime_dir, display["WAYLAND_DISPLAY"])):
                    raise _DisplayError
                yield display
            finally:
                weston.terminate()


def _page_data(url: str) -> _PageData:
    """Open the page in a browser window, and return the data that the site embeds in it for its own scripts.

    That data is read instead of the page's layout because it changes less often, and it holds the facts as numbers.
    """
    with _display() as display, sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(
                headless=False, args=["--ozone-platform=wayland"], env={**os.environ, **display}
            )
        except PlaywrightError as error:
            raise _BrowserError(error) from error
        try:
            page = browser.new_page()
            _ = page.goto(url)
            try:
                embedded_text = page.locator("script#__NEXT_DATA__").evaluate("element => element.textContent")
            except PlaywrightTimeoutError as error:
                raise _PageNotShownError(url) from error
        finally:
            browser.close()
    # What the site embeds is whatever its servers sent, so its shape cannot be proven here, only stated. Stating it is
    # safe because this script only reads from it: a missing field ends the run with a message (see main), a field of
    # another type ends it with an error, and a picture's address is checked before anything is fetched from it.
    return cast(_PageData, json.loads(embedded_text)["props"]["pageProps"])


def _save_picture(url: str, *, path: Path) -> Path | None:
    if not url.startswith("https://"):
        return None
    try:
        with urllib.request.urlopen(  # noqa: S310 # the check above allows only https
            f"{url}?x-oss-process=image/resize,w_{PICTURE_WIDTH}", timeout=SECONDS_TO_WAIT_FOR_PICTURE
        ) as response:
            Image.open(io.BytesIO(response.read())).convert("RGB").save(path, "JPEG")
    except OSError:  # a download that was refused or failed, or content that is not a picture
        return None
    return path


def _save_sheet(cells: list[tuple[str, Path | None]], *, path: Path) -> Path | None:
    if len(cells) == 0:
        return None
    rows = math.ceil(len(cells) / SHEET_COLUMNS)
    columns = min(len(cells), SHEET_COLUMNS)
    sheet = Image.new("RGB", (columns * SHEET_CELL_SIZE, rows * SHEET_CELL_SIZE), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=SHEET_LABEL_FONT_SIZE)
    for index, (label, picture_path) in enumerate(cells):
        row, column = divmod(index, SHEET_COLUMNS)
        left, top = column * SHEET_CELL_SIZE, row * SHEET_CELL_SIZE
        if picture_path is not None:
            with Image.open(picture_path) as picture:
                sheet.paste(ImageOps.contain(picture, (SHEET_CELL_SIZE, SHEET_CELL_SIZE)), (left, top))
        draw.rectangle(
            (left, top, left + SHEET_LABEL_SIZE, top + SHEET_LABEL_SIZE), fill="white", outline="black", width=4
        )
        draw.text(
            (left + SHEET_LABEL_SIZE / 2, top + SHEET_LABEL_SIZE / 2), label, fill="black", font=font, anchor="mm"
        )
    sheet.save(path)
    return path


def _search(words: str, *, folder: Path, limit: int) -> dict[str, object]:
    page_data = _page_data(f"{SITE}/en/search/models?keyword={urllib.parse.quote(words)}")
    results: list[dict[str, object]] = []
    cells: list[tuple[str, Path | None]] = []
    for design in page_data["designs"]:
        if len(results) == limit:
            break
        if design["nsfw"]:
            continue
        label = string.ascii_uppercase[len(results)]
        picture = _save_picture(design["cover"], path=folder / f"{label}.jpg")
        cells.append((label, picture))
        results.append(
            {
                "label": label,
                "picture": picture,
                "title": design["title"].strip(),
                "url": f"{SITE}/en/models/{design['id']}-{design['slug']}",
                "designer": design["designCreator"]["name"],
                "likes": design["likeCount"],
                "downloads": design["downloadCount"],
                "prints": design["printCount"],
            }
        )
    return {"sheet": _save_sheet(cells, path=folder / "sheet.png"), "results": results}


def _print_file(instance: _PrintFile) -> dict[str, object]:
    details = instance["extention"]  # spellchecker:disable-line
    plates = details["modelInfo"]["plates"]
    seconds = instance["prediction"]
    grams = instance["weight"]
    printer = details["modelInfo"]["compatibility"]["devProductName"]
    for other_slicing in details["otherCompatibilityModelInfo"]:
        if other_slicing["devProductName"] == PRINTER:
            plates = other_slicing["modelInfo"]["plates"]
            seconds = sum(plate["prediction"] for plate in plates)
            grams = sum(plate["weight"] for plate in plates)
            printer = PRINTER
    rating = None
    if instance["ratingCount"] > 0:
        rating = round(instance["ratingScoreTotal"] / instance["ratingCount"], 1)
    return {
        "name": instance["title"].strip(),
        "plates": len(plates),
        "minutes": round(seconds / SECONDS_PER_MINUTE),
        "grams": grams,
        "time_and_weight_are_for": printer,
        "rating": rating,
        "ratings": instance["ratingCount"],
    }


def _page(url: str, *, folder: Path, limit: int) -> dict[str, object]:
    if not url.startswith(f"{SITE}/"):
        raise _OtherSiteError(url)
    design = _page_data(url)["design"]
    pictures: dict[str, Path | None] = {}
    for picture in design["designExtension"]["design_pictures"][:limit]:
        number = str(len(pictures) + 1)
        pictures[number] = _save_picture(picture["url"], path=folder / f"{number}.jpg")
    return {
        "title": design["title"].strip(),
        "url": url,
        "designer": design["designCreator"]["name"],
        "license": design["license"],
        "print_files": [_print_file(instance) for instance in design["instances"]],
        "sheet": _save_sheet(list(pictures.items()), path=folder / "sheet.png"),
        "pictures": pictures,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    subcommands = parser.add_subparsers(dest="subcommand", required=True)
    search = subcommands.add_parser("search")
    _ = search.add_argument("words")
    page = subcommands.add_parser("page")
    _ = page.add_argument("url")
    for subcommand in (search, page):
        _ = subcommand.add_argument("output_folder", type=Path)
        _ = subcommand.add_argument("--limit", type=int, default=6)
    arguments = parser.parse_args()
    arguments.output_folder.mkdir(parents=True, exist_ok=True)
    try:
        if arguments.subcommand == "search":
            found = _search(arguments.words, folder=arguments.output_folder, limit=arguments.limit)
            record_name = "results.json"
        else:
            found = _page(arguments.url, folder=arguments.output_folder, limit=arguments.limit)
            record_name = "page.json"
    except KeyError as error:
        raise _SiteChangedError(error) from error
    text = json.dumps(found, default=str)
    _ = (arguments.output_folder / record_name).write_text(text)
    _ = sys.stdout.write(text)


if __name__ == "__main__":
    main()
