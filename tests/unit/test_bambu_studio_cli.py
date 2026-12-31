import itertools
import json
import os
import random
import runpy
import signal
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

SCRIPT = Path(__file__).parents[2] / ".devcontainer" / "bambu-studio" / "bambu_studio_cli.py"


def _write_program(path: Path, *, source: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(f"#!{sys.executable}\n{source}")
    path.chmod(0o755)


@dataclass(frozen=True, kw_only=True)
class BambuStudioCall:
    arguments: list[str]
    environment: dict[str, str]
    display_ready: bool


class TestWhenCommandRun:
    @pytest.fixture(autouse=True)
    def _setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mocker: MockerFixture):
        self.mocker = mocker
        self.studio_dir = tmp_path / "bambustudio"
        self.record_path = tmp_path / "bambu-studio-call.json"
        self.first_run_path = tmp_path / "first-run-started"
        self.exit_status = random.randint(0, 255)
        monkeypatch.setenv("BAMBU_STUDIO_DIR", str(self.studio_dir))
        self.bambu_studio_path = self.studio_dir / "bin" / "bambu-studio"
        self.bambu_studio_source = f"""
import json, os, pathlib, sys
display = pathlib.Path(os.environ.get("XDG_RUNTIME_DIR", ""), os.environ.get("WAYLAND_DISPLAY", ""))
call = {{"arguments": sys.argv[1:], "environment": dict(os.environ), "display_ready": display.is_socket()}}
pathlib.Path({str(self.record_path)!r}).write_text(json.dumps(call))
sys.exit({self.exit_status})
"""
        _write_program(self.bambu_studio_path, source=self.bambu_studio_source)
        self.weston_pid_path = tmp_path / "weston.pid"
        self.weston_never_stopped_path = tmp_path / "weston-never-stopped"
        self.weston_message = str(uuid.uuid4())
        self.weston_path = tmp_path / "programs" / "weston"
        monkeypatch.setenv("PATH", str(self.weston_path.parent))
        _write_program(
            self.weston_path,
            source=f"""
import os, pathlib, socket, sys, time
pathlib.Path({str(self.weston_pid_path)!r}).write_text(str(os.getpid()))
print({self.weston_message!r}, flush=True)
print({self.weston_message!r}, file=sys.stderr, flush=True)
options = dict(argument.removeprefix("--").split("=", 1) for argument in sys.argv[1:])
time.sleep(0.2)  # longer than the script takes to go on without waiting for the display
display = socket.socket(socket.AF_UNIX)
display.bind(os.path.join(os.environ["XDG_RUNTIME_DIR"], options["socket"]))
time.sleep(5)  # ends by itself if a failing test leaves it running
pathlib.Path({str(self.weston_never_stopped_path)!r}).touch()
""",
        )

    def _run(self, *arguments: str) -> int | str | None:
        _ = self.mocker.patch.object(sys, "argv", [str(SCRIPT), *arguments])
        with pytest.raises(SystemExit) as exit_info:  # noqa: PT011 # the tests check the exit status, which varies
            _ = runpy.run_path(str(SCRIPT), run_name="__main__")
        return exit_info.value.code

    def _make_first_run_end_by(self, end_signal: signal.Signals) -> None:
        end_first_run = f"""
import os, pathlib
first_run = pathlib.Path({str(self.first_run_path)!r})
if not first_run.exists():
    first_run.touch()
    os.kill(os.getpid(), {end_signal.value})
"""
        _write_program(self.bambu_studio_path, source=end_first_run + self.bambu_studio_source)

    def _bambu_studio_call(self) -> BambuStudioCall:
        return BambuStudioCall(**json.loads(self.record_path.read_text()))

    def test_Then_bambu_studio_gets_the_arguments_and_decides_the_exit_status(self):
        arguments = [f"--{uuid.uuid4()}", f"{uuid.uuid4()} with space.stl"]

        exit_status = self._run(*arguments)

        assert self._bambu_studio_call().arguments == arguments
        assert exit_status == self.exit_status

    def test_Then_bambu_studio_gets_the_environment_its_own_launcher_gives_it(self):
        _ = self._run()

        environment = self._bambu_studio_call().environment

        assert environment["LD_LIBRARY_PATH"] == str(self.studio_dir / "bin")
        assert environment["LC_ALL"] == "C"

    def test_Then_bambu_studio_has_a_display_and_a_driver_to_draw_thumbnails_with(self):
        _ = self._run()

        call = self._bambu_studio_call()

        assert call.display_ready is True
        assert call.environment["LD_PRELOAD"] == f"libOSMesa.so.8 {self.studio_dir}/libglx_osmesa_shim.so"

    def test_Then_nothing_is_left_of_the_display(self):
        _ = self._run()

        runtime_dir = Path(self._bambu_studio_call().environment["XDG_RUNTIME_DIR"])
        weston_pid = int(self.weston_pid_path.read_text())

        assert not runtime_dir.exists()
        with pytest.raises(ProcessLookupError):  # noqa: PT011 # the type alone says that the process is gone
            os.kill(weston_pid, 0)

    def test_Then_messages_from_the_display_are_not_shown(self, capfd: pytest.CaptureFixture[str]):
        _ = self._run()

        output = capfd.readouterr()

        assert self._bambu_studio_call().display_ready is True
        assert self.weston_message not in output.out
        assert self.weston_message not in output.err

    def test_Given_bambu_studio_missing__Then_display_still_stopped(self):
        self.bambu_studio_path.unlink()
        _ = self.mocker.patch.object(sys, "argv", [str(SCRIPT)])

        with pytest.raises(FileNotFoundError, match=str(self.bambu_studio_path)):
            _ = runpy.run_path(str(SCRIPT), run_name="__main__")

        assert self.weston_pid_path.exists()
        assert not self.weston_never_stopped_path.exists()

    def test_Given_display_fails_to_start__Then_model_still_sliced_with_a_warning_about_thumbnails(
        self, capfd: pytest.CaptureFixture[str]
    ):
        _write_program(self.weston_path, source="raise SystemExit(1)")

        exit_status = self._run()

        call = self._bambu_studio_call()

        assert exit_status == self.exit_status
        assert "LD_PRELOAD" not in call.environment
        assert "without thumbnails" in capfd.readouterr().err

    def test_Given_display_never_ready__Then_model_sliced_without_waiting_for_it_any_longer(self):
        _write_program(
            self.weston_path,
            source=f"import pathlib, time; time.sleep(5); pathlib.Path({str(self.weston_never_stopped_path)!r}).touch()",
        )
        minutes_passing_at_each_look = itertools.count(step=60)
        _ = self.mocker.patch.object(time, time.monotonic.__name__, side_effect=minutes_passing_at_each_look)

        exit_status = self._run()

        assert exit_status == self.exit_status
        assert not self.weston_never_stopped_path.exists()

    @pytest.mark.parametrize(
        "crash_signal",
        [
            pytest.param(signal.SIGSEGV, id="invalid-memory-access"),
            pytest.param(signal.SIGBUS, id="unreadable-memory"),
            pytest.param(signal.SIGABRT, id="aborted-by-its-own-code"),
            pytest.param(signal.SIGILL, id="invalid-instruction"),
            pytest.param(signal.SIGFPE, id="invalid-arithmetic"),
        ],
    )
    def test_Given_bambu_studio_crashes_when_drawing_thumbnails__Then_model_sliced_without_them_with_a_warning(
        self, crash_signal: signal.Signals, capfd: pytest.CaptureFixture[str]
    ):
        self._make_first_run_end_by(crash_signal)
        arguments = [f"--{uuid.uuid4()}"]

        exit_status = self._run(*arguments)

        call = self._bambu_studio_call()

        assert exit_status == self.exit_status
        assert call.arguments == arguments
        assert "LD_PRELOAD" not in call.environment
        assert "without thumbnails" in capfd.readouterr().err

    @pytest.mark.parametrize(
        "stop_signal",
        [
            pytest.param(signal.SIGTERM, id="asked-to-stop"),
            pytest.param(signal.SIGINT, id="interrupted-from-keyboard"),
            pytest.param(signal.SIGKILL, id="forced-to-stop-or-out-of-memory"),
        ],
    )
    def test_Given_bambu_studio_stopped_from_outside__Then_failure_reported_without_slicing_again(
        self, stop_signal: signal.Signals
    ):
        self._make_first_run_end_by(stop_signal)

        exit_status = self._run()

        assert self.first_run_path.exists()
        assert not self.record_path.exists()
        assert exit_status == -stop_signal
