"""Unit & integration tests for Nuke AI Copilot core modules."""

import json
import os
import sys
import tempfile
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from nuke_ai_copilot.core import chat_store, mcp_server, models, nuke_tools, providers, settings


class TestNukeAICopilotCore(unittest.TestCase):
    def test_settings_merge_and_defaults(self):
        merged = settings.deep_merge(
            settings.DEFAULT_SETTINGS,
            {"activeProvider": "openrouter", "providers": {"openrouter": {"model": "openai/gpt-5"}}},
        )
        self.assertEqual(merged["activeProvider"], "openrouter")
        self.assertEqual(merged["providers"]["openrouter"]["model"], "openai/gpt-5")
        self.assertEqual(merged["providers"]["openai"]["model"], "gpt-5")

    def test_models_catalog_all_providers(self):
        for pid in settings.PROVIDER_LABELS:
            items = models.get_models_for_provider(pid)
            self.assertTrue(len(items) > 0, f"Provider {pid} should have preset models")

    def test_chat_store_isolation_by_script(self):
        orig_dir = chat_store.CHATS_DIR
        with tempfile.TemporaryDirectory() as tmp:
            chat_store.CHATS_DIR = tmp
            try:
                s1 = chat_store.ChatStore("D:/shots/sh010/comp_v01.nk")
                s1.append_message("user", "hello shot 10")
                s1.set_cli_session("claude-cli", "sess_010")
                sid1 = s1.session_id

                # Create second session for same script without losing first
                s1.new_session("D:/shots/sh010/comp_v01.nk")
                s1.append_message("user", "second chat for shot 10")
                sid2 = s1.session_id
                self.assertNotEqual(sid1, sid2)
                self.assertEqual(len(s1.list_sessions(only_current_script=True)), 2)

                s2 = chat_store.ChatStore("D:/shots/sh020/comp_v01.nk")
                self.assertEqual(len(s2.messages), 0)
                s2.append_message("user", "hello shot 20")
                self.assertEqual(len(s2.list_sessions(only_current_script=False)), 3)

                # Reload first session explicitly by ID
                s1_reload = chat_store.ChatStore("D:/shots/sh010/comp_v01.nk")
                self.assertTrue(s1_reload.load_session(sid1))
                self.assertEqual(s1_reload.messages[0]["content"], "hello shot 10")
                self.assertEqual(s1_reload.get_cli_session("claude-cli"), "sess_010")

                # Delete session
                s1_reload.delete_session(sid1)
                self.assertEqual(len(s1_reload.list_sessions(only_current_script=True)), 1)
            finally:
                chat_store.CHATS_DIR = orig_dir

    def test_multi_instance_mcp_servers_do_not_collide(self):
        def fake_exec(name, args):
            return {"ok": True, "echo": name, "args": args}

        srv1 = mcp_server.LocalMCPServer(tool_executor=fake_exec)
        srv2 = mcp_server.LocalMCPServer(tool_executor=fake_exec)
        try:
            p1 = srv1.start()
            p2 = srv2.start()
            self.assertGreater(p1, 0)
            self.assertGreater(p2, 0)
            self.assertNotEqual(p1, p2, "Two instances must bind distinct ephemeral ports")

            # Verify JSON-RPC tools/list and tools/call on srv1
            req_list = urllib.request.Request(
                srv1.url,
                data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_list, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                tool_names = [t["name"] for t in body["result"]["tools"]]
                self.assertIn("scene_overview", tool_names)
                self.assertIn("run_python", tool_names)
                self.assertIn("render_preview", tool_names)

            req_call = urllib.request.Request(
                srv2.url,
                data=json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": "scene_overview", "arguments": {"limit": 10}},
                    }
                ).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_call, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
                payload = json.loads(body["result"]["content"][0]["text"])
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["echo"], "scene_overview")
        finally:
            srv1.stop()
            srv2.stop()

    def test_system_prompt_includes_instance_lock(self):
        prompt = providers.build_system_prompt(
            settings.DEFAULT_SETTINGS,
            is_cli=True,
            mcp_instance_name="nuke_copilot_99999",
        )
        self.assertIn("nuke_copilot_99999", prompt)
        self.assertIn("scene_overview", prompt)

    def test_tool_definitions_complete(self):
        names = {t["name"] for t in nuke_tools.TOOL_DEFINITIONS}
        self.assertEqual(names, set(nuke_tools.TOOL_HANDLERS.keys()))

    def test_codex_models_cache_chatgpt_only(self):
        tmp = tempfile.mkdtemp(prefix="nuke_copilot_codex_")
        cache_path = os.path.join(tmp, "models_cache.json")
        old_env = os.environ.get("CODEX_HOME")
        try:
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump({
                    "models": [
                        {"slug": "gpt-6-luna", "display_name": "GPT-6 Luna", "supported_in_api": False, "visibility": "list", "priority": 3},
                        {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2 Sol", "supported_in_api": False, "visibility": "list", "priority": 0},
                        {"slug": "hidden-internal", "display_name": "Hidden", "supported_in_api": False, "visibility": "hide", "priority": 1},
                    ]
                }, f)
            os.environ["CODEX_HOME"] = tmp
            res = models._read_codex_local_models()
            self.assertEqual([m["id"] for m in res], ["gpt-6.2-sol", "gpt-6-luna"])
        finally:
            if old_env is None:
                os.environ.pop("CODEX_HOME", None)
            else:
                os.environ["CODEX_HOME"] = old_env
            try:
                os.remove(cache_path)
                os.rmdir(tmp)
            except Exception:
                pass

    def test_windows_cmd_wrapper(self):
        if sys.platform != "win32":
            return
        tmp = tempfile.mkdtemp(prefix="nuke_copilot_cmd_")
        bat = os.path.join(tmp, "mock cli.cmd")
        try:
            with open(bat, "w", encoding="utf-8") as f:
                f.write("@echo off\r\necho ARGS:%*\r\n")
            r = settings.run_cli_sync(bat, ["exec", "--json", "hello world"], timeout_sec=5.0)
            self.assertEqual(r["returncode"], 0, r)
            self.assertIn("exec --json", r["stdout"])
        finally:
            try:
                os.remove(bat)
                os.rmdir(tmp)
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
