"""Publish runs on one log repository wait for each other."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]


def _wait_for_file(path: Path, process: subprocess.Popen, timeout: float = 10) -> None:
    deadline = time.time() + timeout
    while not path.exists():
        if process.poll() is not None:
            _output, error = process.communicate()
            raise AssertionError(error.decode())
        if time.time() > deadline:
            raise AssertionError(f"timed out waiting for {path.name}")
        time.sleep(0.02)


def _release(process: subprocess.Popen | None, release: Path) -> None:
    if process is None or process.poll() is not None:
        return
    release.write_text("go\n", encoding="utf-8")
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=2)


def test_two_concurrent_publish_runs_on_one_repo_serialize(tmp_path):
    """A second publish run waits while the first still holds the repo lock."""
    repo = tmp_path / "log-repo"
    repo.mkdir()
    first_entered = tmp_path / "first.entered"
    first_release = tmp_path / "first.release"
    second_entered = tmp_path / "second.entered"
    second_release = tmp_path / "second.release"
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(WORKSPACE), env["PYTHONPATH"]]
        if env.get("PYTHONPATH")
        else [str(WORKSPACE)]
    )
    command = [
        sys.executable,
        "-c",
        "import sys\n"
        "from pathlib import Path\n"
        "from src.git.publish_lock import hold_until_released\n"
        "hold_until_released(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))\n",
        str(repo),
    ]
    first = subprocess.Popen(
        [*command, str(first_entered), str(first_release)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    second = None
    try:
        _wait_for_file(first_entered, first)

        second = subprocess.Popen(
            [*command, str(second_entered), str(second_release)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(0.4)

        assert not second_entered.exists()
        first_release.write_text("go\n", encoding="utf-8")
        first_code = first.wait(timeout=10)
        _wait_for_file(second_entered, second)
        second_release.write_text("go\n", encoding="utf-8")
        second_code = second.wait(timeout=10)
        assert first_code == 0
        assert second_code == 0
    finally:
        _release(first, first_release)
        _release(second, second_release)
