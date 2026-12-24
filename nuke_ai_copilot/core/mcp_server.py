"""
Nuke AI Copilot — Per-Instance Local MCP Server (JSON-RPC 2.0 over HTTP)

Binds to `127.0.0.1:0` so the OS assigns a guaranteed-free ephemeral port per Nuke
process. Multiple Nuke windows run completely independent MCP endpoints and never
collide on a fixed port.
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import nuke_tools


class LocalMCPServer:
    """Ephemeral-port HTTP MCP Server bound strictly to this Nuke process."""

    def __init__(self, tool_executor=None):
        self._server = None
        self._thread = None
        self._port = 0
        self._running = False
        self._observer = None
        self._call_seq = 0
        self._seq_lock = threading.Lock()
        self._tool_executor = tool_executor or nuke_tools.execute_tool
        self.instance_name = f"nuke_copilot_{os.getpid()}"

    @property
    def port(self):
        return self._port

    @property
    def running(self):
        return self._running

    @property
    def url(self):
        return f"http://127.0.0.1:{self._port}/mcp" if self._port else ""

    def set_tool_observer(self, observer):
        self._observer = observer

    def start(self):
        if self._running and self._server is not None:
            return self._port

        parent = self

        class MCPHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                # Silence noisy stdout logs inside Nuke script editor
                return

            def _send_json(self, status_code, payload):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                if self.path.rstrip("/") in ("", "/health"):
                    info = nuke_tools.get_current_script_info()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "instance": parent.instance_name,
                            "pid": os.getpid(),
                            "port": parent.port,
                            "scriptName": info.get("scriptName", ""),
                            "scriptPath": info.get("scriptPath", ""),
                        },
                    )
                    return
                self._send_json(404, {"ok": False, "error": "Not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length > 0 else b""
                try:
                    msg = json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    self._send_json(
                        400,
                        {
                            "jsonrpc": "2.0",
                            "id": None,
                            "error": {"code": -32700, "message": f"Parse error: {exc}"},
                        },
                    )
                    return

                resp = parent._handle_jsonrpc(msg)
                if resp is None:
                    self.send_response(202)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self._send_json(200, resp)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), MCPHandler)
        self._server.daemon_threads = True
        self._port = int(self._server.server_address[1])
        self._running = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self._port

    def stop(self):
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        self._running = False
        self._port = 0

    def _next_call_id(self):
        with self._seq_lock:
            self._call_seq += 1
            return f"mcp_{self._call_seq}"

    def _handle_jsonrpc(self, msg):
        if not isinstance(msg, dict):
            return {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32600, "message": "Invalid Request"},
            }

        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": self.instance_name, "version": "1.3.1"},
                },
            }

        if method in ("notifications/initialized", "ping"):
            return {"jsonrpc": "2.0", "id": req_id, "result": {}} if req_id is not None else None

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {
                            "name": t["name"],
                            "description": t["description"],
                            "inputSchema": t["inputSchema"],
                        }
                        for t in nuke_tools.TOOL_DEFINITIONS
                    ]
                },
            }

        if method == "tools/call":
            tool_name = params.get("name")
            tool_args = params.get("arguments") or {}
            call_id = self._next_call_id()
            obs = self._observer

            if obs and obs.get("confirm_script") and tool_name == "run_python":
                approved = obs["confirm_script"](tool_args.get("code", ""))
                if not approved:
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": json.dumps(
                                        {"ok": False, "error": "User declined to execute this Python script."},
                                        ensure_ascii=False,
                                    ),
                                }
                            ],
                            "isError": True,
                        },
                    }

            if obs and obs.get("on_tool_start"):
                try:
                    obs["on_tool_start"](call_id, tool_name, tool_args)
                except Exception:
                    pass

            res = self._tool_executor(tool_name, tool_args)

            if obs and obs.get("on_tool_end"):
                try:
                    obs["on_tool_end"](call_id, tool_name, tool_args, res)
                except Exception:
                    pass

            content = []
            if isinstance(res, dict) and "_image" in res:
                img = res["_image"]
                rest = {k: v for k, v in res.items() if k != "_image"}
                content.append({"type": "text", "text": json.dumps(rest, ensure_ascii=False, indent=2)})
                content.append(
                    {"type": "image", "data": img["base64"], "mimeType": img.get("mimeType", "image/jpeg")}
                )
            else:
                content.append({"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)})

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": content, "isError": isinstance(res, dict) and res.get("ok") is False},
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }


_GLOBAL_MCP_SERVER = None


def get_mcp_server():
    global _GLOBAL_MCP_SERVER
    if _GLOBAL_MCP_SERVER is None:
        _GLOBAL_MCP_SERVER = LocalMCPServer()
    return _GLOBAL_MCP_SERVER
