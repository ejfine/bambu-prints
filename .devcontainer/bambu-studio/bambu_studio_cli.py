#!/usr/bin/env python3
"""Run Bambu Studio's command line where there is no screen, passing all arguments on to it."""

import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def _wait_until_ready(display_socket: Path, *, weston: subprocess.Popen[bytes]) -> bool:
    deadline = time.monotonic() + 5
    while not display_socket.is_socket():
        if weston.poll() is not None:
            return False
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


@contextmanager
def _thumbnail_environment(studio_dir: Path) -> Iterator[dict[str, str]]:
    """Run a display that shows nothing, and yield the variables Bambu Studio needs to draw thumbnails with it.

    Yields no variables if the display fails to start, because Bambu Studio can slice without thumbnails.
    """
    with tempfile.TemporaryDirectory() as runtime_dir:
        display = {"XDG_RUNTIME_DIR": runtime_dir, "WAYLAND_DISPLAY": "bambu-studio"}
        with subprocess.Popen(  # noqa: S603 # none of this comes from the caller
            ["weston", "--backend=headless", f"--socket={display['WAYLAND_DISPLAY']}", "--idle-time=0"],  # noqa: S607 # apt decides where Weston is installed
            env={**os.environ, "XDG_RUNTIME_DIR": runtime_dir},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as weston:
            try:
                if _wait_until_ready(Path(runtime_dir) / display["WAYLAND_DISPLAY"], weston=weston):
                    yield {**display, "LD_PRELOAD": f"libOSMesa.so.8 {studio_dir / 'libglx_osmesa_shim.so'}"}
                else:
                    _ = sys.stderr.write("Weston did not start, so slicing without thumbnails\n")
                    yield {}
            finally:
                weston.terminate()


def _run_bambu_studio(arguments: list[str], *, studio_dir: Path, thumbnail_environment: dict[str, str]) -> int:
    bin_dir = studio_dir / "bin"
    environment = {
        **os.environ,
        **thumbnail_environment,
        # Bambu Studio's own launcher, AppRun, sets both; it uses the C locale because others can crash the program
        "LD_LIBRARY_PATH": str(bin_dir),
        "LC_ALL": "C",
    }
    return subprocess.run(  # noqa: S603 # passing on the caller's own arguments is this command's purpose
        [bin_dir / "bambu-studio", *arguments], check=False, env=environment
    ).returncode


def _crashed(status: int) -> bool:
    for crash_signal in (signal.SIGSEGV, signal.SIGBUS, signal.SIGABRT, signal.SIGILL, signal.SIGFPE):
        if status == -crash_signal:
            return True
    return False  # any other signal means that something stopped Bambu Studio, such as a person or a lack of memory


def main(arguments: list[str]) -> int:
    studio_dir = Path(os.environ["BAMBU_STUDIO_DIR"])
    with _thumbnail_environment(studio_dir) as thumbnail_environment:
        status = _run_bambu_studio(arguments, studio_dir=studio_dir, thumbnail_environment=thumbnail_environment)
    if _crashed(status):
        _ = sys.stderr.write("Bambu Studio crashed, so slicing again without thumbnails; see glx_osmesa_shim.c\n")
        status = _run_bambu_studio(arguments, studio_dir=studio_dir, thumbnail_environment={})
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
