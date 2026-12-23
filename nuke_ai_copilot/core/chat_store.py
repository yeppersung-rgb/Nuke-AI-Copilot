"""
Nuke AI Copilot — Multi-Session Chat History Store
Stores multiple named conversations under `~/.nuke-ai-copilot/chats/sessions/`.
Automatically binds the latest session to the active `.nk` script path while allowing
users to create new chats, browse all past sessions, switch back to any session,
and delete sessions. Backward-compatible with legacy single-file chat logs.
"""

import hashlib
import json
import os
import time
import uuid

from .settings import CONFIG_DIR, ensure_config_dir

CHATS_DIR = os.path.join(CONFIG_DIR, "chats")


def _project_key(script_path):
    raw = (script_path or "").strip()
    if not raw or raw.lower() == "root":
        return "untitled"
    norm = os.path.normcase(os.path.abspath(raw))
    digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]
    stem = os.path.splitext(os.path.basename(norm))[0]
    safe_stem = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in stem)[:32]
    return f"{safe_stem}_{digest}"


def _derive_title(messages, fallback="新对话"):
    for m in messages:
        if m.get("role") == "user":
            txt = " ".join(str(m.get("content") or "").split())
            if txt:
                return txt[:28] + ("…" if len(txt) > 28 else "")
    return fallback


class ChatStore:
    """Manages multi-session chat history persisted locally as JSON files."""

    def __init__(self, script_path=""):
        self.script_path = script_path or ""
        self.session_id = ""
        self.title = "新对话"
        self.created_at = int(time.time())
        self.updated_at = int(time.time())
        self.messages = []
        self.cli_sessions = {}
        self.load_for_script(self.script_path)

    def _sessions_dir(self):
        path = os.path.join(CHATS_DIR, "sessions")
        os.makedirs(path, exist_ok=True)
        return path

    def _session_file(self, session_id):
        return os.path.join(self._sessions_dir(), f"{session_id}.json")

    def _legacy_file(self, script_path):
        return os.path.join(CHATS_DIR, f"{_project_key(script_path)}.json")

    def _read_session_file(self, path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return None

    def _migrate_legacy_if_needed(self, script_path):
        legacy = self._legacy_file(script_path)
        if not os.path.isfile(legacy):
            return None
        data = self._read_session_file(legacy)
        if not data or not data.get("messages"):
            return None
        sid = f"sess_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        migrated = {
            "id": sid,
            "title": _derive_title(data.get("messages", [])),
            "scriptPath": data.get("scriptPath") or script_path or "",
            "projectKey": _project_key(script_path),
            "createdAt": data.get("updatedAt") or int(time.time()),
            "updatedAt": data.get("updatedAt") or int(time.time()),
            "cliSessions": data.get("cliSessions") or {},
            "messages": data.get("messages") or [],
        }
        try:
            with open(self._session_file(sid), "w", encoding="utf-8") as f:
                json.dump(migrated, f, indent=2, ensure_ascii=False)
            os.remove(legacy)
        except Exception:
            pass
        return migrated

    def load_for_script(self, script_path=""):
        """Load the most recent session for `script_path`, or start a fresh unsaved one."""
        ensure_config_dir()
        self.script_path = script_path or ""
        self._migrate_legacy_if_needed(self.script_path)

        pkey = _project_key(self.script_path)
        matching = [s for s in self.list_sessions() if s.get("projectKey") == pkey]
        if matching:
            self.load_session(matching[0]["id"])
            return

        self.new_session(self.script_path)

    # Keep backwards-compatible alias
    def load(self, script_path=""):
        self.load_for_script(script_path)

    def new_session(self, script_path=None):
        """Start a brand-new empty session without deleting previous ones."""
        if script_path is not None:
            self.script_path = script_path or ""
        now = int(time.time())
        self.session_id = f"sess_{now}_{uuid.uuid4().hex[:6]}"
        self.title = "新对话"
        self.created_at = now
        self.updated_at = now
        self.messages = []
        self.cli_sessions = {}
        return self.session_id

    def load_session(self, session_id):
        """Load a specific saved session by ID."""
        data = self._read_session_file(self._session_file(session_id))
        if not data:
            return False
        self.session_id = data.get("id") or session_id
        self.title = data.get("title") or _derive_title(data.get("messages", []))
        self.script_path = data.get("scriptPath") or self.script_path
        self.created_at = int(data.get("createdAt") or time.time())
        self.updated_at = int(data.get("updatedAt") or time.time())
        self.messages = list(data.get("messages") or [])
        self.cli_sessions = dict(data.get("cliSessions") or {})
        return True

    def list_sessions(self, only_current_script=False):
        """Return metadata list of saved sessions sorted by updatedAt desc."""
        ensure_config_dir()
        sdir = self._sessions_dir()
        cur_pkey = _project_key(self.script_path)
        results = []
        try:
            for fname in os.listdir(sdir):
                if not fname.endswith(".json"):
                    continue
                data = self._read_session_file(os.path.join(sdir, fname))
                if not data:
                    continue
                msgs = data.get("messages") or []
                if not msgs:
                    continue
                pkey = data.get("projectKey") or _project_key(data.get("scriptPath", ""))
                if only_current_script and pkey != cur_pkey:
                    continue
                sp = data.get("scriptPath") or ""
                results.append({
                    "id": data.get("id") or os.path.splitext(fname)[0],
                    "title": data.get("title") or _derive_title(msgs),
                    "scriptPath": sp,
                    "scriptName": os.path.basename(sp) if sp else "未保存工程",
                    "projectKey": pkey,
                    "messageCount": len(msgs),
                    "createdAt": int(data.get("createdAt") or 0),
                    "updatedAt": int(data.get("updatedAt") or 0),
                })
        except Exception:
            pass
        results.sort(key=lambda x: x["updatedAt"], reverse=True)
        return results

    def delete_session(self, session_id):
        """Delete a saved session by ID."""
        path = self._session_file(session_id)
        try:
            if os.path.isfile(path):
                os.remove(path)
        except Exception:
            pass
        if session_id == self.session_id:
            self.new_session(self.script_path)

    def save(self):
        ensure_config_dir()
        if not self.messages:
            return
        if not self.session_id:
            self.session_id = f"sess_{int(time.time())}_{uuid.uuid4().hex[:6]}"
        self.updated_at = int(time.time())
        self.title = _derive_title(self.messages, fallback=self.title or "新对话")
        payload = {
            "id": self.session_id,
            "title": self.title,
            "scriptPath": self.script_path,
            "projectKey": _project_key(self.script_path),
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "cliSessions": self.cli_sessions,
            "messages": self.messages[-80:],
        }
        try:
            with open(self._session_file(self.session_id), "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def append_message(self, role, content, attachments=None, tool_calls=None):
        entry = {
            "role": role,
            "content": content,
            "timestamp": int(time.time()),
        }
        if attachments:
            entry["attachments"] = [
                {k: v for k, v in a.items() if k != "base64"}
                for a in attachments
            ]
        if tool_calls:
            entry["toolCalls"] = tool_calls
        self.messages.append(entry)
        self.save()
        return entry

    def get_cli_session(self, provider_id):
        return self.cli_sessions.get(provider_id, "")

    def set_cli_session(self, provider_id, session_id):
        if session_id:
            self.cli_sessions[provider_id] = session_id
            self.save()

    def clear(self):
        """Start a fresh session (preserves past sessions in history)."""
        self.new_session(self.script_path)
