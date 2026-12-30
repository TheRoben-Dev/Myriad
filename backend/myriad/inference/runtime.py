"""Keeps at most one model in memory: loads, unloads, recovers and reloads it."""

import logging
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

import psutil

from ..config.memory import PRESSURE_CHECKS, PRESSURE_GRACE_SECONDS
from ..db.store import InstalledModel
from ..models import ModelError
from ..models.catalog import MIB, Catalog, smaller_than
from ..models.library import Library
from .base import EngineError, InferenceBackend, Limits, Load, Need, OutOfMemory, Reply, Session
from .planning import attempts, fitting
from .pressure import memory_is_low

log = logging.getLogger("myriad.runtime")


class Runtime:
    def __init__(
        self,
        engine: InferenceBackend,
        library: Library,
        catalog: Catalog,
        *,
        unified: Callable[[], bool],
        idle_seconds: Callable[[], float],
        low_memory: Callable[[], bool] = memory_is_low,
        check_every: float = 1.0,
        grace: float = PRESSURE_GRACE_SECONDS,
    ):
        self.engine = engine
        self.library = library
        self.catalog = catalog
        self._unified = unified
        self._idle_seconds = idle_seconds
        self._low_memory = low_memory
        self._grace = grace
        # Held while a model is loading, unloading or answering, so these never overlap.
        self._work = threading.RLock()
        self._cancel = threading.Event()
        self._closing = threading.Event()
        self._session: Session | None = None
        self._choice: dict = {}  # The user's own context and GPU layers, kept for reloads.
        self._last_use = time.monotonic()
        self._pressure_count = 0
        self._remaining = iter(())
        self.state = "unloaded"
        self.model_id: str | None = None
        self.load: Load | None = None
        self.need: Need | None = None
        self.busy = False
        self.tight = False
        self.error: ModelError | None = None
        self.notices: list[dict] = []
        self._monitor = threading.Thread(target=self._watch, args=(check_every,), daemon=True)
        self._monitor.start()

    def limits(self) -> Limits:
        try:
            gpu = self.engine.gpu_memory()
        except EngineError as error:
            raise ModelError("engine_failed", str(error)) from error
        return Limits(gpu=gpu, system=psutil.virtual_memory().total // MIB, unified=self._unified())

    def status(self) -> dict:
        idle = self._idle_seconds()
        unload_in = None
        if self.state == "loaded" and idle and not self.busy:
            unload_in = max(0, round(idle - (time.monotonic() - self._last_use)))
        return {
            "state": self.state,
            "model_id": self.model_id,
            "context": self.load.context if self.load else None,
            "gpu_layers": self.load.gpu_layers if self.load else None,
            "need_mib": self.need.total if self.need else None,
            "used_mib": self._used_mib(),
            "busy": self.busy,
            "tight": self.tight,
            "unload_in_seconds": unload_in,
            "notices": self.notices,
            "error": self.error.as_dict() if self.error else None,
        }

    def _used_mib(self) -> int | None:
        session = self._session
        if not session:
            return None
        try:
            return psutil.Process(session.pid).memory_info().rss // MIB
        except psutil.Error:
            return None

    # Loading and unloading

    def request_load(self, model_id: str, **choice) -> None:
        """Starts loading in the background. Progress is in `status`."""
        self.library.require(model_id)
        if self.busy or self.state in ("loading", "unloading"):
            raise ModelError("busy")
        self.state, self.model_id, self.error, self.notices = "loading", model_id, None, []
        self._cancel.clear()

        def work():
            try:
                self._load(model_id, choice)
            except ModelError:
                pass  # Already in `status`.

        threading.Thread(target=work, daemon=True, name="load").start()

    def unload(self, reason: str | None = None) -> None:
        """Frees the memory. Also cancels a load, but waits for a running answer."""
        self._cancel.set()
        with self._work:
            self._close_session()
            self.state, self.load, self.need, self.tight = "unloaded", None, None, False
            self.error = None
            self.notices = [{"code": reason}] if reason else []

    def _close_session(self) -> None:
        if self._session:
            self.state = "unloading"
            self._session.close()
            self._session = None

    def _load(self, model_id: str, choice: dict) -> None:
        with self._work:
            self._close_session()
            self.state, self.model_id, self.error, self.notices = "loading", model_id, None, []
            self._choice = choice
            try:
                model = self.library.require(model_id)
                self._remaining = self._plan(model, choice)
                self._start_next(model, wanted=None)
                self.library.store.set_value("active_model", model_id)
            except ModelError as error:
                self.load = self.need = None
                if self._cancel.is_set():
                    self.state = "unloaded"
                else:
                    self.state, self.error = "error", error
                    log.warning("Loading %s failed: %s %s", model_id, error.code, error.detail)
                raise

    def _plan(self, model: InstalledModel, choice: dict):
        limits = self.limits()
        loads = attempts(limits, model.layers, model.context_limit, **choice)
        self._first = next(attempts(limits, model.layers, model.context_limit, **choice))
        return fitting(loads, limits, lambda load: self.engine.estimate(Path(model.path), load))

    def _start_next(self, model: InstalledModel, wanted: Load | None) -> None:
        """Tries the remaining ways to load the model, best first."""
        out_of_memory = wanted is not None
        while True:
            try:
                option = next(self._remaining, None)
                if option is None:
                    raise self._too_big(model, "out_of_memory" if out_of_memory else "too_big")
                self.load, self.need = option
                available = psutil.virtual_memory().available // MIB
                self.tight = self.need.total > available
                log.info("Loading %s: %s, needs %s", model.id, self.load, self.need)
                self._session = self.engine.start(Path(model.path), self.load, self._cancel)
                break
            except OutOfMemory as error:
                log.warning("Out of memory with %s: %s", self.load, error)
                out_of_memory = True
            except EngineError as error:
                raise ModelError("engine_failed", str(error)) from error
        self.notices = self._changes(out_of_memory)
        self.state = "loaded"
        self._pressure_count = 0
        self._last_use = time.monotonic()

    def _changes(self, out_of_memory: bool) -> list[dict]:
        """What differs from the first choice, so the user can be told."""
        notices = []
        if self.load.gpu_layers != self._first.gpu_layers:
            notices.append({"code": "fewer_gpu_layers", "to": self.load.gpu_layers})
        if self.load.context != self._first.context:
            notices.append(
                {"code": "smaller_context", "from": self._first.context, "to": self.load.context}
            )
        if notices and out_of_memory:
            notices.insert(0, {"code": "ran_out_of_memory"})
        return notices

    def _too_big(self, model: InstalledModel, code: str) -> ModelError:
        known = self.catalog.find(model.id)
        size = known.memory_mib if known else model.size // MIB
        smaller = smaller_than(self.catalog, size)
        return ModelError(code, suggestion=smaller.id if smaller else None)

    # Use

    @contextmanager
    def _using(self):
        with self._work:
            if self.state != "loaded" or not (self._session and self._session.alive()):
                model_id = self._preferred()
                if not model_id:
                    raise ModelError("no_model")
                self._cancel.clear()
                self._load(model_id, self._choice if model_id == self.model_id else {})
            self.busy = True
            try:
                yield self._session
            finally:
                self.busy = False
                self._last_use = time.monotonic()

    def chat(
        self,
        messages: list[dict],
        *,
        max_tokens: int = 1024,
        schema: dict | None = None,
        temperature: float | None = None,
        cancelled: threading.Event | None = None,
    ) -> Reply:
        """Answers with the active model, loading it first if needed."""
        with self._using() as session:
            while True:
                try:
                    return session.chat(
                        messages,
                        max_tokens=max_tokens,
                        schema=schema,
                        temperature=temperature,
                        cancelled=cancelled,
                    )
                except OutOfMemory as error:
                    log.warning("Out of memory while answering: %s", error)
                    session = self._recover()
                except EngineError as error:
                    if session.alive():
                        raise ModelError("answer_failed", str(error)) from error
                    self._stopped_unexpectedly(str(error))
                    raise self.error from error

    def _preferred(self) -> str | None:
        """The model used last, or else the largest installed one."""
        ready = [m for m in self.library.store.models() if Path(m.path).is_file()]
        for model_id in (self.model_id, self.library.store.value("active_model")):
            if any(m.id == model_id for m in ready):
                return model_id
        return max(ready, key=lambda m: m.size).id if ready else None

    def _recover(self) -> Session:
        model = self.library.require(self.model_id)
        failed = self.load
        self._close_session()
        self.state = "loading"
        try:
            self._start_next(model, wanted=failed)
        except ModelError as error:
            self.state, self.error, self.load, self.need = "error", error, None, None
            raise
        return self._session

    def _stopped_unexpectedly(self, detail: str) -> None:
        self._close_session()
        self.load = self.need = None
        self.state, self.error = "error", ModelError("engine_stopped", detail)

    # Watching

    def _watch(self, every: float) -> None:
        while not self._closing.wait(every):
            # Never wait here: if the lock is taken, the model is in use or changing.
            if not self._work.acquire(blocking=False):
                continue
            try:
                self._check()
            except Exception:
                log.exception("Watching the model failed")
            finally:
                self._work.release()

    def _check(self) -> None:
        if self.state != "loaded":
            return
        if not self._session.alive():
            self._stopped_unexpectedly("")
            return
        unused = time.monotonic() - self._last_use
        idle = self._idle_seconds()
        if idle and unused >= idle:
            self.unload("idle")
            return
        self._pressure_count = self._pressure_count + 1 if self._low_memory() else 0
        if self._pressure_count >= PRESSURE_CHECKS and unused >= self._grace:
            self.unload("low_memory")

    def close(self) -> None:
        self._closing.set()
        self._cancel.set()
        if self._work.acquire(timeout=3):
            try:
                self._close_session()
            finally:
                self._work.release()
        elif self._session:
            self._session.close()  # An answer is running. The app is closing, so stop it.
