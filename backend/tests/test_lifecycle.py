"""These tests start the real backend process."""

import json
import os
import subprocess
import sys
import time

import httpx
import psutil
import pytest

from myriad.lifecycle import RunRecord, find, identify

TOKEN = "a" * 64


def start(data_dir, token=TOKEN):
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "myriad",
            "--data-dir",
            str(data_dir),
            "--engine-dir",
            str(data_dir),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    process.stdin.write(token + "\n")
    process.stdin.flush()
    return process, json.loads(process.stdout.readline())


def sleeper():
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])


def test_serves_locally_and_stops_when_the_pipe_closes(tmp_path):
    process, hello = start(tmp_path)
    try:
        url = f"http://127.0.0.1:{hello['port']}/health"
        assert httpx.get(url).status_code == 401
        assert httpx.get(url, headers={"Authorization": f"Bearer {TOKEN}"}).json()["status"] == "ok"
        addresses = {
            c.laddr.ip
            for c in psutil.Process(process.pid).net_connections()
            if c.status == "LISTEN"
        }
        assert addresses == {"127.0.0.1"}
        assert (tmp_path / "running.json").exists()
        process.stdin.close()
        assert process.wait(timeout=10) == 0
        assert not (tmp_path / "running.json").exists()
    finally:
        process.kill()


def test_second_copy_is_refused(tmp_path):
    first, _ = start(tmp_path)
    try:
        second, hello = start(tmp_path)
        assert hello["error"] == "already_running"
        assert second.wait(timeout=10) == 3
        assert first.poll() is None
        assert (tmp_path / "running.json").exists()
    finally:
        first.kill()


def test_missing_token_is_refused(tmp_path):
    process, hello = start(tmp_path, token="")
    assert hello["error"] == "no_token"
    assert process.wait(timeout=10) == 2


def test_leftover_children_are_stopped_at_next_launch(tmp_path):
    child = sleeper()
    try:
        record = {
            "backend": {"pid": 999_999, "started": 1.0},
            "owner": None,
            "children": [identify(child.pid)],
        }
        (tmp_path / "running.json").write_text(json.dumps(record))
        assert RunRecord(tmp_path).claim(os.getpid()) == 1
        assert child.wait(timeout=5) is not None
    finally:
        child.kill()


def test_a_reused_process_id_is_left_alone(tmp_path):
    stranger = sleeper()
    try:
        old = {"pid": stranger.pid, "started": time.time() - 9999}
        (tmp_path / "running.json").write_text(json.dumps({"backend": old, "children": [old]}))
        assert RunRecord(tmp_path).claim(os.getpid()) == 0
        assert stranger.poll() is None
    finally:
        stranger.kill()


@pytest.mark.parametrize("content", ["", "nonsense", "[]", '{"backend": 5, "children": null}'])
def test_damaged_record_is_ignored(tmp_path, content):
    (tmp_path / "running.json").write_text(content)
    assert RunRecord(tmp_path).claim(os.getpid()) == 0


def test_find_needs_matching_start_time():
    me = identify(os.getpid())
    assert find(me).pid == os.getpid()
    assert find(me | {"started": me["started"] - 5}) is None
