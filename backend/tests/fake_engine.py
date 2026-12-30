"""Behaves like the parts of llama.cpp that Myriad uses. Copied into place by conftest.py."""

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import TCPServer

here = Path(__file__).parent
config = {"gpu": 25000, "model": 1000, "layers": 10} | json.loads(
    (here / "config.json").read_text()
)
arguments = sys.argv[1:]


def option(name, default=None):
    return arguments[arguments.index(name) + 1] if name in arguments else default


def fail(message):
    print(f"0.00.100.000 E {message}", file=sys.stderr, flush=True)
    sys.exit(1)


if "--list-devices" in arguments:
    print("Available devices:")
    if config["gpu"]:
        print(f"  MTL0: Fake GPU ({config['gpu']} MiB, {config['gpu']} MiB free)")
    print("  BLAS: Accelerate (0 MiB, 0 MiB free)")
    sys.exit()

context = int(option("-c"))
layers = option("-ngl")
layers = config["layers"] if layers == "all" else int(layers)

if Path(sys.argv[0]).name == "llama-fit-params":
    on_gpu = config["model"] * layers // config["layers"]
    print(f"MTL0 {on_gpu} {context // 100} 50")
    print(f"Host {config['model'] - on_gpu} 0 10")
    sys.exit()

with (here / "starts.jsonl").open("a") as log:
    log.write(json.dumps({"context": context, "layers": layers, "args": arguments}) + "\n")
time.sleep(config.get("load_seconds", 0))
if context > config.get("max_context", 10**9) or layers > config.get("max_layers", 10**9):
    fail("ggml_metal_buffer: failed to allocate buffer, size = 9999 MiB")
if config.get("broken"):
    fail("llama_model_load: error loading model: unknown model architecture")
key = Path(option("--api-key-file")).read_text().strip()


class Handler(BaseHTTPRequestHandler):
    def answer(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.answer(200, {"status": "ok"})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        now = json.loads((here / "config.json").read_text())
        if self.headers["Authorization"] != f"Bearer {key}":
            return self.answer(401, {"error": {"message": "wrong key"}})
        time.sleep(now.get("answer_seconds", 0))
        if now.get("crash"):
            os._exit(11)
        if context > now.get("max_context_when_answering", 10**9):
            print(
                "0.01 E ggml_metal: kIOGPUCommandBufferCallbackErrorOutOfMemory",
                file=sys.stderr,
                flush=True,
            )
            time.sleep(0.05)
            return self.answer(500, {"error": {"message": "Compute error."}})
        if now.get("refuse"):
            return self.answer(400, {"error": {"message": "the prompt is too long"}})
        self.send_response(200)
        self.end_headers()
        content = "echo: " + body["messages"][-1]["content"]
        for piece in (content[:4], content[4:]):
            self.part({"choices": [{"delta": {"content": piece}, "finish_reason": None}]})
            time.sleep(now.get("piece_seconds", 0))
        self.part({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        usage = {"completion_tokens": 3}
        self.part({"choices": [], "usage": usage, "timings": {"predicted_per_second": 42.0}})
        self.wfile.write(b"data: [DONE]\n\n")

    def part(self, body):
        self.wfile.write(b"data: " + json.dumps(body).encode() + b"\n\n")
        self.wfile.flush()

    def log_message(self, *_):
        pass


class Server(HTTPServer):
    def server_bind(self):
        # HTTPServer also looks up the computer's name, which takes many seconds on some networks.
        TCPServer.server_bind(self)


Server((option("--host"), int(option("--port"))), Handler).serve_forever()
