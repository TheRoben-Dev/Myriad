"""Runs llama.cpp's own programs: `llama-server` to answer, `llama-fit-params` to estimate."""

import json
import logging
import os
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

import httpx

from .base import Cancelled, EngineError, Load, Need, OutOfMemory, Reply

log = logging.getLogger("myriad.engine")

LOAD_TIMEOUT = 600
CHAT_TIMEOUT = httpx.Timeout(900, connect=10)
_OUT_OF_MEMORY = re.compile(
    r"out of memory|OutOfMemory|insufficient memory|(failed|unable) to allocate"
    r"|failed to create (llama_)?context|not enough memory|bad_alloc"
    # What Metal reports when another program has taken the memory in the meantime.
    r"|compute error",
    re.IGNORECASE,
)


def parse_estimate(output: str, file_mib: int = 0) -> Need:
    """Each line is a device, then MiB for the model, the context and working space.

    The engine leaves out weights that the processor uses, so whatever part of the file is not
    accounted for is added to system memory.
    """
    gpu = system = weights = 0
    found = False
    for line in output.splitlines():
        if match := re.fullmatch(r"\s*(\S+)\s+(\d+)\s+(\d+)\s+(\d+)\s*", line):
            found = True
            amount = sum(int(n) for n in match.groups()[1:])
            weights += int(match[2])
            if match[1] == "Host":
                system += amount
            else:
                gpu += amount
    if not found:
        raise EngineError("the engine gave no memory estimate")
    return Need(gpu=gpu, system=system + max(0, file_mib - weights))


def parse_devices(output: str) -> int:
    """Total graphics memory in MiB. Accelerators without their own memory report 0."""
    return sum(
        int(n) for n in re.findall(r"^\s+\S+: .*\((\d+) MiB, \d+ MiB free\)", output, re.MULTILINE)
    )


def _arguments(model: Path, load: Load) -> list[str]:
    layers = "all" if load.gpu_layers is None else str(load.gpu_layers)
    return ["-m", str(model), "-c", str(load.context), "-ngl", layers, "-np", "1"]


def _environment() -> dict[str, str]:
    # LLAMA_ARG_* variables on the user's computer must not change how Myriad runs the engine.
    return {k: v for k, v in os.environ.items() if not k.startswith(("LLAMA_", "HF_"))}


class LlamaBackend:
    def __init__(self, folder: Path, on_start=lambda pid: None, on_stop=lambda pid: None):
        self.folder = folder
        self._on_start = on_start
        self._on_stop = on_stop
        self._gpu: int | None = None

    def _run(self, program: str, *arguments: str) -> str:
        try:
            done = subprocess.run(
                [self.folder / program, *arguments],
                check=False,  # The exit code is handled below.
                capture_output=True,
                text=True,
                errors="replace",
                timeout=60,
                env=_environment(),
                stdin=subprocess.DEVNULL,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise EngineError(str(error)) from error
        if done.returncode != 0:
            errors = re.findall(r"^\S+ E (.*)$", done.stderr, re.MULTILINE)
            raise EngineError(errors[0] if errors else f"{program} stopped ({done.returncode})")
        return done.stdout + done.stderr if program == "llama-server" else done.stdout

    def gpu_memory(self) -> int:
        if self._gpu is None:
            self._gpu = parse_devices(self._run("llama-server", "--list-devices"))
        return self._gpu

    def estimate(self, model: Path, load: Load) -> Need:
        output = self._run("llama-fit-params", *_arguments(model, load), "-fitp", "on")
        return parse_estimate(output, model.stat().st_size // 1024**2)

    def start(self, model: Path, load: Load, cancelled: threading.Event) -> "LlamaSession":
        session = LlamaSession(self.folder, model, load, self._on_stop)
        self._on_start(session.pid)
        try:
            session.wait_until_ready(cancelled)
        except BaseException:
            session.close()
            raise
        return session


class LlamaSession:
    def __init__(self, folder: Path, model: Path, load: Load, on_stop):
        self._on_stop = on_stop
        self._closed = False
        self._answering = threading.Lock()
        key = secrets.token_hex(32)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        # The key goes in a private file, because arguments are visible in the process list.
        handle, self._key_file = tempfile.mkstemp(prefix="myriad-")
        with os.fdopen(handle, "w") as file:
            file.write(key)
        command = [
            folder / "llama-server",
            *_arguments(model, load),
            *("--host", "127.0.0.1", "--port", str(port), "--api-key-file", self._key_file),
            # The load is already planned, so the engine must not change it on its own.
            *("-fit", "off"),
            # Without these the engine may keep several GB of old prompts in memory.
            *("--cache-ram", "0", "--ctx-checkpoints", "4"),
            *("--offline", "--no-ui", "--no-slots", "--log-colors", "off"),
        ]
        self.tail: deque[str] = deque(maxlen=200)
        try:
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                env=_environment(),
            )
        except OSError as error:
            os.unlink(self._key_file)
            raise EngineError(str(error)) from error
        self.pid = self._process.pid
        self._reader = threading.Thread(target=self._read_log, daemon=True)
        self._reader.start()
        self._client = httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers={"Authorization": f"Bearer {key}"},
            timeout=CHAT_TIMEOUT,
            trust_env=False,
        )

    def _read_log(self) -> None:
        # Kept in memory only. The engine's log could contain parts of a prompt.
        for line in self._process.stderr:
            self.tail.append(line.rstrip())

    def alive(self) -> bool:
        return self._process.poll() is None

    def _failure(self, fallback: str) -> EngineError:
        if not self.alive():
            self._reader.join(2)
        text = "\n".join(self.tail)
        errors = [m[1] for line in self.tail if (m := re.match(r"\S+ E (.*)", line))]
        reason = errors[0] if errors else fallback
        return (OutOfMemory if _OUT_OF_MEMORY.search(text) else EngineError)(reason)

    def wait_until_ready(self, cancelled: threading.Event) -> None:
        deadline = time.monotonic() + LOAD_TIMEOUT
        try:
            while time.monotonic() < deadline:
                if not self.alive():
                    raise self._failure("the engine stopped while loading")
                try:
                    if self._client.get("/health", timeout=2).status_code == 200:
                        return
                except httpx.TransportError:
                    pass
                if cancelled.wait(0.1):
                    raise EngineError("cancelled")
            raise EngineError("loading took too long")
        finally:
            Path(self._key_file).unlink(missing_ok=True)

    def chat(
        self,
        messages: list[dict],
        *,
        max_tokens: int,
        schema: dict | None = None,
        temperature: float | None = None,
        cancelled: threading.Event | None = None,
    ) -> Reply:
        body = {
            "messages": messages,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
            # Streamed, because closing the connection is how an answer is stopped.
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if temperature is not None:
            body["temperature"] = temperature
        if schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            }
        self.tail.clear()
        try:
            with (
                self._answering,
                self._client.stream("POST", "/v1/chat/completions", json=body) as response,
            ):
                if response.status_code != 200:
                    response.read()
                    raise self._refused(response)
                return self._read_answer(response, cancelled)
        except httpx.HTTPError as error:
            time.sleep(0.2)  # Let the process finish stopping, so its reason can be read.
            raise self._failure(str(error) or type(error).__name__) from error

    def _refused(self, response: httpx.Response) -> EngineError:
        try:
            message = response.json()["error"]["message"]
        except (json.JSONDecodeError, KeyError, TypeError):
            message = f"the engine answered {response.status_code}"
        # The log is only needed to recognise the kind of failure.
        return type(self._failure(message))(message)

    def _read_answer(self, response: httpx.Response, cancelled: threading.Event | None) -> Reply:
        text, tokens, speed, reason = [], 0, None, None
        for line in response.iter_lines():
            if cancelled and cancelled.is_set():
                raise Cancelled
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            part = json.loads(line[6:])
            if "error" in part:
                message = part["error"].get("message", "the engine stopped answering")
                raise type(self._failure(message))(message)
            for choice in part.get("choices", []):
                text.append(choice.get("delta", {}).get("content") or "")
                reason = choice.get("finish_reason") or reason
            tokens = (part.get("usage") or {}).get("completion_tokens", tokens)
            speed = part.get("timings", {}).get("predicted_per_second", speed)
        if reason is None:
            raise self._failure("the answer ended early")
        return Reply("".join(text), tokens, speed, finished=reason == "stop")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._process.terminate()
        try:
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        # The one who waits for an answer notices that the engine is gone. Closing the connection
        # before that can leave them waiting until the time limit.
        noticed = self._answering.acquire(timeout=5)
        self._client.close()
        if noticed:
            self._answering.release()
        Path(self._key_file).unlink(missing_ok=True)
        self._on_stop(self.pid)
