"""Downloads run against a real local web server that can misbehave on purpose."""

import errno
import hashlib
import threading
from collections import namedtuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import wait_for, write_gguf

from myriad.models import ModelError, downloads
from myriad.models.catalog import Catalog, CatalogModel, Forecaster
from myriad.models.downloads import CHUNK, Download
from myriad.models.library import Library

SIZE_PAD = 3 * CHUNK


class Source:
    def __init__(self, data: bytes):
        self.data = data
        self.requests: list[str | None] = []
        self.cut_after: list[int] = []  # bytes to send before dropping each connection
        self.status = None
        self.ranges = True
        self.gate: threading.Event | None = None  # holds the connection halfway
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                wanted = self.headers.get("Range")
                outer.requests.append(wanted)
                if outer.status:
                    self.send_response(outer.status)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start = int(wanted[6:-1]) if wanted and outer.ranges else 0
                body = outer.data[start:]
                self.send_response(206 if start else 200)
                if start:
                    total = len(outer.data)
                    self.send_header("Content-Range", f"bytes {start}-{total - 1}/{total}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if outer.cut_after:
                    body = body[: outer.cut_after.pop(0)]
                    self.close_connection = True
                try:
                    if outer.gate:
                        self.wfile.write(body[: len(body) // 2])
                        self.wfile.flush()
                        outer.gate.wait(10)
                        body = body[len(body) // 2 :]
                    self.wfile.write(body)
                except OSError:
                    pass

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/model.gguf"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def source(tmp_path):
    data = write_gguf(tmp_path / "source.gguf", pad=SIZE_PAD).read_bytes()
    source = Source(data)
    yield source
    if source.gate:
        source.gate.set()
    source.server.shutdown()
    source.server.server_close()


@pytest.fixture
def model(source):
    return CatalogModel(
        id="tiny", name="Tiny", repo="a/b", filename="tiny.gguf", revision="0" * 40,
        size=len(source.data), sha256=hashlib.sha256(source.data).hexdigest(),
        license="MIT", license_url="https://example.org", context_limit=4096, vision=False,
        tools=False, memory_mib=10, min_memory_gb=1, recommend_from_gb=1, tested="header",
    )  # fmt: skip


@pytest.fixture
def fetch(tmp_path, source):
    folder = tmp_path / "models"
    folder.mkdir()
    finished = []

    def run(model, wait=True):
        download = Download(
            model, folder, lambda m, p: finished.append(p), url=source.url, retry_wait=0.01
        )
        download.start()
        if wait:
            wait_for(lambda: download.state in ("finished", "error", "paused"))
        return download

    run.folder, run.finished = folder, finished
    return run


def test_download_is_verified_and_renamed(fetch, model, source):
    assert fetch(model).state == "finished"
    assert (fetch.folder / "tiny.gguf").read_bytes() == source.data
    assert not (fetch.folder / "tiny.gguf.part").exists()
    assert fetch.finished == [fetch.folder / "tiny.gguf"]


def test_lost_connections_continue_where_they_stopped(fetch, model, source):
    source.cut_after = [CHUNK, CHUNK]
    assert fetch(model).state == "finished"
    assert source.requests[0] is None
    assert all(r and r != "bytes=0-" for r in source.requests[1:]) and len(source.requests) == 3
    assert (fetch.folder / "tiny.gguf").read_bytes() == source.data


def test_continues_after_the_app_was_closed(fetch, model, source):
    (fetch.folder / "tiny.gguf.part").write_bytes(source.data[:1000])
    assert fetch(model).state == "finished"
    assert source.requests == ["bytes=1000-"]


def test_server_that_cannot_continue_starts_over(fetch, model, source):
    source.ranges = False
    (fetch.folder / "tiny.gguf.part").write_bytes(b"x" * 1000)
    assert fetch(model).state == "finished"
    assert (fetch.folder / "tiny.gguf").read_bytes() == source.data


def test_pause_keeps_the_partial_file(fetch, model, source):
    source.gate = threading.Event()
    download = fetch(model, wait=False)
    wait_for(lambda: download.done > 0)
    threading.Timer(0.1, source.gate.set).start()
    assert download.stop()
    assert download.state == "paused"
    assert 0 < (fetch.folder / "tiny.gguf.part").stat().st_size < model.size
    assert not (fetch.folder / "tiny.gguf").exists()
    source.gate = None
    assert fetch(model).state == "finished"


@pytest.mark.parametrize("kept", [0, 1000])
def test_bad_checksum_is_never_usable(fetch, model, source, kept):
    (fetch.folder / "tiny.gguf.part").write_bytes(b"x" * kept)
    if not kept:
        source.data = b"x" * len(source.data)
    download = fetch(model)
    assert (download.state, download.error.code) == ("error", "checksum")
    assert list(fetch.folder.iterdir()) == []
    assert fetch.finished == []


def test_file_of_the_wrong_size(fetch, model, source):
    source.data += b"extra"
    assert fetch(model).error.code == "wrong_file"
    assert fetch.finished == []


def test_network_and_server_errors(fetch, model, source):
    source.status = 404
    assert fetch(model).error.code == "source_refused"
    assert len(source.requests) == 1
    source.status = 503
    assert fetch(model).error.code == "network"
    assert len(source.requests) == 1 + 1 + downloads.RETRIES


def test_someone_elses_file_is_not_replaced(fetch, model):
    (fetch.folder / "tiny.gguf").write_bytes(b"mine")
    assert fetch(model).error.code == "name_taken"
    assert (fetch.folder / "tiny.gguf").read_bytes() == b"mine"


def test_finished_file_is_adopted_without_downloading(fetch, model, source):
    (fetch.folder / "tiny.gguf").write_bytes(source.data)
    assert fetch(model).state == "finished"
    assert source.requests == []


def test_too_little_space_is_found_first(fetch, model, source, monkeypatch):
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(downloads.shutil, "disk_usage", lambda _: usage(10, 9, 1000))
    assert fetch(model).error.code == "no_space"
    assert source.requests == []


def test_disk_that_fills_up_keeps_the_partial_file(fetch, model, monkeypatch):
    real_open = type(fetch.folder).open

    def limited(self, mode="r", *args, **kwargs):
        file = real_open(self, mode, *args, **kwargs)
        if self.suffix != ".part" or "r" in mode:
            return file

        class Full:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                file.close()

            def write(self, data):
                if file.tell() >= CHUNK:
                    raise OSError(errno.ENOSPC, "No space left on device")
                return file.write(data)

        return Full()

    monkeypatch.setattr(type(fetch.folder), "open", limited)
    assert fetch(model).error.code == "disk_full"
    monkeypatch.undo()
    assert (fetch.folder / "tiny.gguf.part").stat().st_size >= CHUNK
    assert fetch(model).state == "finished"


# The library around the downloads


@pytest.fixture
def library(store, tmp_path, model, source, monkeypatch):
    monkeypatch.setattr(CatalogModel, "url", property(lambda _: source.url))
    catalog = Catalog(version=1, checked="", engine="", models=[model])
    return Library(store, catalog, tmp_path / "library")


def test_install_and_delete(library):
    library.download("tiny")
    installed = wait_for(lambda: library.installed("tiny"))
    assert installed.layers == 10
    library.delete("tiny")
    assert library.installed("tiny") is None
    assert list(library.folder.iterdir()) == []
    with pytest.raises(ModelError, match="not_installed"):
        library.delete("tiny")


def test_cancel_removes_the_partial_file(library, source, model):
    source.gate = threading.Event()
    library.download("tiny")
    wait_for(lambda: library.partial_bytes(model) > 0)
    with pytest.raises(ModelError, match="unfinished_downloads"):
        library.set_folder(None)
    threading.Timer(0.1, source.gate.set).start()
    library.cancel("tiny")
    assert list(library.folder.iterdir()) == []
    assert library.downloads == {}


def test_imported_file_is_never_deleted(library, tmp_path):
    mine = write_gguf(tmp_path / "mine.gguf", name="My model")
    model = library.import_file(mine)
    assert (model.name, model.layers, model.context_limit) == ("My model", 10, 65536)
    assert library.import_file(mine).id == model.id
    library.delete(model.id)
    assert mine.exists() and library.store.models() == []


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"", "not_gguf"),
        (b"hello there", "not_gguf"),
        (b"GGUF\x03\0\0\0" + b"\xff" * 40, "not_gguf"),
    ],
)
def test_import_refuses_other_files(library, tmp_path, content, code):
    bad = tmp_path / "bad.gguf"
    bad.write_bytes(content)
    with pytest.raises(ModelError, match=".*") as caught:
        library.import_file(bad)
    assert caught.value.code == code


def test_import_refuses_vision_parts(library, tmp_path):
    part = write_gguf(tmp_path / "mmproj.gguf", extra=[("general.type", "mmproj")])
    with pytest.raises(ModelError) as caught:
        library.import_file(part)
    assert caught.value.code == "not_a_model"


def test_storage_folder(library, tmp_path):
    other = tmp_path / "other"
    with pytest.raises(ModelError) as caught:
        library.set_folder(str(other))
    assert caught.value.code == "folder_unusable"
    other.mkdir()
    library.set_folder(str(other))
    library.download("tiny")
    wait_for(lambda: library.installed("tiny"))
    assert (other / "tiny.gguf").exists()
    library.set_folder(None)
    assert library.folder == library.default_folder


def test_the_forecasting_model_is_kept_apart(store, tmp_path, monkeypatch, source):
    helper = Forecaster(
        id="chronos", name="Chronos", repo="a/b", filename="chronos.safetensors",
        published_as="model.safetensors", revision="0" * 40, size=len(source.data),
        sha256=hashlib.sha256(source.data).hexdigest(), license="MIT", license_url="https://e.org",
    )  # fmt: skip
    assert helper.url.endswith("/resolve/" + "0" * 40 + "/model.safetensors")
    monkeypatch.setattr(Forecaster, "url", source.url)
    catalog = Catalog(version=1, checked="", engine="", models=[], forecaster=helper)
    library = Library(store, catalog, tmp_path / "models")
    assert library.forecaster() is None
    library.download("chronos")
    path = wait_for(library.forecaster)
    assert path == tmp_path / "models/chronos.safetensors" and path.read_bytes() == source.data
    assert store.models() == []  # it is not one that can be loaded and talked to
    wait_for(lambda: library.downloads["chronos"].state == "finished")
    library.download("chronos")
    assert len(source.requests) == 1
    # Another version in a later Myriad is not mixed up with this one.
    other = helper.model_copy(update={"filename": "chronos-4.safetensors"})
    assert (
        Library(store, catalog.model_copy(update={"forecaster": other}), tmp_path).forecaster()
        is None
    )
    library.delete("chronos")
    assert not path.exists() and library.forecaster() is None
