"""The runtime with a fake engine that runs as a real process."""

import threading
import time
from pathlib import Path

import psutil
import pytest
from conftest import wait_for, write_gguf

from myriad.inference.llama import LlamaBackend
from myriad.inference.runtime import Runtime
from myriad.models import ModelError
from myriad.models.catalog import load_catalog
from myriad.models.library import Library

ASK = [{"role": "user", "content": "hi"}]


class Setup:
    def __init__(self, store, engine, tmp_path):
        self.engine = engine
        self.idle = 0
        self.low = False
        self.children = set()
        self.library = Library(store, load_catalog(), tmp_path / "models")
        self.model = self.library.import_file(write_gguf(tmp_path / "tiny.gguf"))
        backend = LlamaBackend(engine.folder, self.children.add, self.children.discard)
        self.runtime = Runtime(
            backend, self.library, load_catalog(),
            unified=lambda: self.unified, idle_seconds=lambda: self.idle,
            low_memory=lambda: self.low, check_every=0.02, grace=0.1,
        )  # fmt: skip
        self.unified = True

    def load(self, state="loaded", **choice):
        self.runtime.request_load(self.model.id, **choice)
        wait_for(lambda: self.runtime.state in ("loaded", "error"))
        assert self.runtime.state == state, self.runtime.error
        return self.runtime.status()


@pytest.fixture
def setup(store, fake_engine, tmp_path):
    setup = Setup(store, fake_engine, tmp_path)
    yield setup
    setup.runtime.close()
    assert setup.children == set(), "an engine process was left behind"


def test_load_answer_unload(setup):
    status = setup.load()
    assert (status["context"], status["gpu_layers"], status["notices"]) == (32768, None, [])
    assert status["need_mib"] == 1000 + 327 + 50 + 10
    pid = next(iter(setup.children))
    reply = setup.runtime.chat(ASK)
    assert (reply.text, reply.tokens_per_second) == ("echo: hi", 42.0)
    setup.runtime.unload()
    assert setup.runtime.state == "unloaded" and not psutil.pid_exists(pid)


def test_engine_is_private(setup):
    setup.load()
    arguments = setup.engine.starts()[0]["args"]
    assert arguments[arguments.index("--host") + 1] == "127.0.0.1"
    assert "--api-key" not in arguments and "--offline" in arguments


def test_out_of_memory_on_mac_shrinks_the_context(setup):
    setup.engine.configure(max_context=8192)
    status = setup.load()
    assert [s["context"] for s in setup.engine.starts()] == [32768, 16384, 8192]
    assert status["notices"] == [
        {"code": "ran_out_of_memory"},
        {"code": "smaller_context", "from": 32768, "to": 8192},
    ]


def test_out_of_memory_on_pc_moves_layers_first(setup):
    setup.unified = False
    setup.engine.configure(max_layers=5)
    status = setup.load()
    assert [s["layers"] for s in setup.engine.starts()] == [10, 7, 5]
    assert status["context"] == 32768
    assert status["notices"][1] == {"code": "fewer_gpu_layers", "to": 5}


def test_out_of_memory_everywhere_suggests_a_smaller_model(setup):
    setup.engine.configure(max_context=1)
    error = setup.load(state="error")["error"]
    assert error["code"] == "out_of_memory" and "suggestion" in error["values"]


def test_model_that_cannot_fit_is_not_started(setup):
    setup.engine.configure(model=10**7)
    assert setup.load(state="error")["error"]["code"] == "too_big"
    assert setup.engine.starts() == []


def test_broken_model_is_not_retried(setup):
    setup.engine.configure(broken=True)
    error = setup.load(state="error")["error"]
    assert error["code"] == "engine_failed" and "architecture" in error["detail"]
    assert len(setup.engine.starts()) == 1


def test_out_of_memory_while_answering_recovers(setup):
    setup.load()
    setup.engine.configure(max_context_when_answering=16384)
    assert setup.runtime.chat(ASK).text == "echo: hi"
    assert setup.runtime.load.context == 16384
    assert setup.runtime.notices[0]["code"] == "ran_out_of_memory"


def test_refused_prompt_keeps_the_model_loaded(setup):
    setup.load()
    setup.engine.configure(refuse=True)
    with pytest.raises(ModelError) as caught:
        setup.runtime.chat(ASK)
    assert (caught.value.code, caught.value.detail) == ("answer_failed", "the prompt is too long")
    assert setup.runtime.state == "loaded"


def test_crash_is_reported_and_the_next_question_reloads(setup):
    setup.load(context=4096)
    setup.engine.configure(crash=True)
    with pytest.raises(ModelError) as caught:
        setup.runtime.chat(ASK)
    assert caught.value.code == "engine_stopped"
    assert setup.runtime.state == "error"
    setup.engine.configure()
    assert setup.runtime.chat(ASK).text == "echo: hi"
    assert setup.runtime.load.context == 4096


def test_killed_engine_is_noticed(setup):
    setup.load()
    psutil.Process(next(iter(setup.children))).kill()
    wait_for(lambda: setup.runtime.state == "error")
    assert setup.runtime.error.code == "engine_stopped"


def test_idle_model_unloads_and_reloads_when_needed(setup):
    setup.idle = 0.3
    assert setup.load()["unload_in_seconds"] is not None
    wait_for(lambda: setup.runtime.state == "unloaded")
    assert setup.runtime.notices == [{"code": "idle"}]
    assert setup.children == set()
    assert setup.runtime.chat(ASK).text == "echo: hi"
    assert setup.runtime.state == "loaded"


def test_active_model_survives_a_restart(setup, store):
    setup.load()
    setup.runtime.unload()
    setup.runtime.model_id = None
    assert store.value("active_model") == setup.model.id
    assert setup.runtime.chat(ASK).text == "echo: hi"


def test_idle_time_does_not_interrupt_an_answer(setup):
    setup.load()
    setup.engine.configure(answer_seconds=0.6)
    setup.idle, setup.low = 0.1, True
    assert setup.runtime.chat(ASK).text == "echo: hi"


def test_low_memory_unloads(setup):
    setup.load()
    setup.low = True
    wait_for(lambda: setup.runtime.state == "unloaded")
    assert setup.runtime.notices == [{"code": "low_memory"}]


def test_loading_can_be_cancelled(setup):
    setup.engine.configure(load_seconds=5)
    setup.runtime.request_load(setup.model.id)
    wait_for(lambda: setup.engine.starts())
    with pytest.raises(ModelError, match="busy"):
        setup.runtime.request_load(setup.model.id)
    before = time.monotonic()
    setup.runtime.unload()
    assert time.monotonic() - before < 2
    assert setup.runtime.state == "unloaded" and setup.runtime.error is None


def test_closing_during_an_answer_leaves_nothing_running(setup):
    setup.load()
    setup.engine.configure(answer_seconds=20)
    asking = threading.Thread(target=lambda: pytest.raises(ModelError, setup.runtime.chat, ASK))
    asking.start()
    wait_for(lambda: setup.runtime.busy)
    setup.runtime.close()
    asking.join(5)
    assert not asking.is_alive() and setup.children == set()


def test_missing_file_and_no_model(setup):
    # Nothing was loaded before, so the installed model is used.
    assert setup.runtime.chat(ASK).text == "echo: hi"
    setup.runtime.unload()
    Path(setup.model.path).unlink()
    with pytest.raises(ModelError) as caught:
        setup.runtime.request_load(setup.model.id)
    assert caught.value.code == "file_missing"
    with pytest.raises(ModelError, match="no_model"):
        setup.runtime.chat(ASK)
