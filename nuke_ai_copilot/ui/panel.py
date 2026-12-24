"""
Nuke AI Copilot — Dockable Native PySide2 / PySide6 Chat Panel
Each Nuke window hosts its own panel instance strictly bound to that Nuke process.
"""

import html
import json
import mimetypes
import os
import re
import tempfile
import threading
import time

from ..core import chat_store as chat_store_mod
from ..core import mcp_server as mcp_mod
from ..core import models as models_mod
from ..core import nuke_tools
from ..core import providers as providers_mod
from ..core import settings as settings_mod
from ..qt_compat import QtCore, QtGui, QtWidgets, exec_dialog, get_clipboard_image
from .history_dialog import HistoryDialog
from .settings_dialog import SettingsDialog
from .styles import DARK_STYLESHEET

STAGING_DIR = os.path.join(tempfile.gettempdir(), "nuke-ai-copilot-attachments")


def _render_simple_markdown(text):
    """Lightweight safe HTML formatter for chat bubbles (code blocks, inline code, bold)."""
    escaped = html.escape(text or "")
    # Fenced code blocks ```lang\n...\n```
    def _code_block(match):
        code = match.group(2)
        return (
            "<pre style='background:#15171b;color:#d8dee9;padding:8px;border-radius:5px;"
            "border:1px solid #30343e;white-space:pre-wrap;font-family:Consolas,monospace;font-size:11px;'>"
            f"{code}</pre>"
        )

    escaped = re.sub(r"```([a-zA-Z0-9_-]*)\n(.*?)```", _code_block, escaped, flags=re.DOTALL)
    # Inline code `...`
    escaped = re.sub(
        r"`([^`\n]+)`",
        r"<code style='background:#181a1f;color:#f5b951;padding:1px 4px;border-radius:3px;font-family:Consolas,monospace;'>\1</code>",
        escaped,
    )
    # Bold **...**
    escaped = re.sub(r"\*\*([^\*\n]+)\*\*", r"<b>\1</b>", escaped)
    # Newlines outside <pre>
    parts = re.split(r"(<pre.*?</pre>)", escaped, flags=re.DOTALL)
    for idx in range(len(parts)):
        if not parts[idx].startswith("<pre"):
            parts[idx] = parts[idx].replace("\n", "<br>")
    return "".join(parts)


class _PromptInput(QtWidgets.QPlainTextEdit):
    """Multi-line prompt box: Enter sends, Shift+Enter inserts newline, Ctrl+V pastes images."""

    submit_requested = QtCore.Signal()
    image_pasted = QtCore.Signal(str)

    def keyPressEvent(self, event):
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            if not (event.modifiers() & QtCore.Qt.ShiftModifier):
                self.submit_requested.emit()
                return
        if event.matches(QtGui.QKeySequence.Paste):
            img = get_clipboard_image()
            if img is not None:
                os.makedirs(STAGING_DIR, exist_ok=True)
                out_path = os.path.join(STAGING_DIR, f"paste_{os.getpid()}_{int(time.time() * 1000)}.png")
                if img.save(out_path, "PNG"):
                    self.image_pasted.emit(out_path)
                    return
        super().keyPressEvent(event)


class _AgentSignals(QtCore.QObject):
    text_delta = QtCore.Signal(str, str)
    text_block = QtCore.Signal(str, str)
    tool_start = QtCore.Signal(str, str, object)
    tool_end = QtCore.Signal(str, str, object, object)
    confirm_script_req = QtCore.Signal(str, object)
    turn_done = QtCore.Signal(object)
    turn_error = QtCore.Signal(str)


class NukeAICopilotPanel(QtWidgets.QWidget):
    """Main Nuke AI Copilot dockable panel widget."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NukeAICopilotPanel")
        self.setWindowTitle("Nuke AI Copilot")
        self.setAcceptDrops(True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.setMinimumSize(320, 420)
        self.setStyleSheet(DARK_STYLESHEET)

        self._settings = settings_mod.load_settings(auto_detect=False)
        info = nuke_tools.get_current_script_info()
        self._current_script_path = info.get("scriptPath", "")
        self._chat_store = chat_store_mod.ChatStore(self._current_script_path)

        self._attachments = []
        self._busy = False
        self._busy_started_at = 0.0
        self._cancel_event = None
        self._live_stream_chunks = {}
        self._live_tools = []
        self._render_pending = False
        self._signals = _AgentSignals(self)
        self._connect_signals()

        self._render_timer = QtCore.QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(60)
        self._render_timer.timeout.connect(self._flush_render)

        self._build_ui()
        self._sync_provider_controls()
        self._refresh_instance_badge()
        self._render_chat_view()

        # Background prewarm for CLI providers (starts ephemeral MCP + registers PID instance early)
        threading.Thread(
            target=providers_mod.prewarm_cli_provider,
            args=(settings_mod.deep_merge(self._settings, {}),),
            daemon=True,
        ).start()

        # Periodically sync active script badge (detects File -> Open / Save As)
        self._sync_timer = QtCore.QTimer(self)
        self._sync_timer.setInterval(3000)
        self._sync_timer.timeout.connect(self._check_script_changed)
        self._sync_timer.start()

    def _connect_signals(self):
        self._signals.text_delta.connect(self._on_text_delta)
        self._signals.text_block.connect(self._on_text_block)
        self._signals.tool_start.connect(self._on_tool_start)
        self._signals.tool_end.connect(self._on_tool_end)
        self._signals.confirm_script_req.connect(self._on_confirm_script_req)
        self._signals.turn_done.connect(self._on_turn_done)
        self._signals.turn_error.connect(self._on_turn_error)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Header Bar
        header = QtWidgets.QFrame()
        header.setObjectName("HeaderBar")
        h_layout = QtWidgets.QHBoxLayout(header)
        h_layout.setContentsMargins(10, 8, 10, 8)
        h_layout.setSpacing(8)

        title = QtWidgets.QLabel("Nuke AI Copilot")
        title.setObjectName("TitleLabel")
        h_layout.addWidget(title)

        self._instance_badge = QtWidgets.QLabel("")
        self._instance_badge.setObjectName("InstanceBadge")
        h_layout.addWidget(self._instance_badge)
        h_layout.addStretch(1)

        new_btn = QtWidgets.QPushButton("＋ 新对话")
        new_btn.setToolTip("新建一段对话（原对话会保留在历史记录中）")
        new_btn.clicked.connect(self._on_new_chat)
        h_layout.addWidget(new_btn)

        history_btn = QtWidgets.QPushButton("🕘 历史")
        history_btn.setToolTip("查看并切换历史对话记录")
        history_btn.clicked.connect(self._on_open_history)
        h_layout.addWidget(history_btn)

        settings_btn = QtWidgets.QPushButton("⚙ 设置")
        settings_btn.clicked.connect(self._on_open_settings)
        h_layout.addWidget(settings_btn)

        root.addWidget(header)

        # Chat Display Area
        self._chat_view = QtWidgets.QTextBrowser()
        self._chat_view.setObjectName("ChatView")
        self._chat_view.setOpenExternalLinks(True)
        root.addWidget(self._chat_view, 1)

        # Input Container
        input_frame = QtWidgets.QFrame()
        input_frame.setObjectName("InputContainer")
        in_layout = QtWidgets.QVBoxLayout(input_frame)
        in_layout.setContentsMargins(10, 8, 10, 10)
        in_layout.setSpacing(6)

        # Attachment Chips Bar
        self._attach_bar = QtWidgets.QHBoxLayout()
        self._attach_bar.setSpacing(6)
        self._attach_container = QtWidgets.QWidget()
        self._attach_container.setLayout(self._attach_bar)
        self._attach_container.setVisible(False)
        in_layout.addWidget(self._attach_container)

        # Prompt Text Box
        self._prompt_input = _PromptInput()
        self._prompt_input.setObjectName("PromptInput")
        self._prompt_input.setPlaceholderText(
            "输入指令（例如：帮我检查当前节点图 / 给选中节点加一个可调色温的 Grade / 渲染当前帧预览）\n"
            "Enter 发送 · Shift+Enter 换行 · 支持拖入或 Ctrl+V 粘贴参考图"
        )
        self._prompt_input.setFixedHeight(74)
        self._prompt_input.submit_requested.connect(self._on_send_clicked)
        self._prompt_input.image_pasted.connect(self._add_attachment_path)
        in_layout.addWidget(self._prompt_input)

        # Bottom Controls Row
        ctrl_row = QtWidgets.QHBoxLayout()
        ctrl_row.setSpacing(6)

        attach_btn = QtWidgets.QPushButton("📎")
        attach_btn.setToolTip("添加参考图片或文件")
        attach_btn.setFixedWidth(34)
        attach_btn.clicked.connect(self._on_pick_attachment)
        ctrl_row.addWidget(attach_btn)

        self._provider_combo = QtWidgets.QComboBox()
        self._provider_combo.setToolTip("切换 AI 引擎")
        self._provider_combo.setMinimumWidth(130)
        for pid, label in settings_mod.PROVIDER_LABELS.items():
            self._provider_combo.addItem(label, pid)
        self._provider_combo.currentIndexChanged.connect(self._on_provider_changed)
        ctrl_row.addWidget(self._provider_combo)

        self._model_combo = QtWidgets.QComboBox()
        self._model_combo.setToolTip("切换当前引擎模型")
        self._model_combo.setEditable(True)
        self._model_combo.setMinimumWidth(150)
        self._model_combo.currentIndexChanged.connect(self._on_model_changed)
        self._model_combo.lineEdit().editingFinished.connect(self._on_model_changed)
        ctrl_row.addWidget(self._model_combo, 1)

        self._send_btn = QtWidgets.QPushButton("发送")
        self._send_btn.setObjectName("PrimaryButton")
        self._send_btn.setMinimumWidth(68)
        self._send_btn.clicked.connect(self._on_send_or_stop)
        ctrl_row.addWidget(self._send_btn)

        in_layout.addLayout(ctrl_row)
        root.addWidget(input_frame)

    # ------------------------------------------------------------------
    # Drag & Drop Attachments
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local = url.toLocalFile()
                if local and os.path.isfile(local):
                    self._add_attachment_path(local)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def _on_pick_attachment(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self,
            "选择参考图片或文件",
            "",
            "All Files (*.*);;Images (*.png *.jpg *.jpeg *.webp *.exr *.tif)",
        )
        for p in paths:
            self._add_attachment_path(p)

    def _add_attachment_path(self, path):
        if not path or not os.path.isfile(path):
            return
        if any(a["path"] == path for a in self._attachments):
            return
        mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
        self._attachments.append({"path": path, "name": os.path.basename(path), "mimeType": mime})
        self._rebuild_attach_bar()

    def _remove_attachment(self, path):
        self._attachments = [a for a in self._attachments if a["path"] != path]
        self._rebuild_attach_bar()

    def _rebuild_attach_bar(self):
        while self._attach_bar.count():
            item = self._attach_bar.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not self._attachments:
            self._attach_container.setVisible(False)
            return
        for att in self._attachments:
            chip = QtWidgets.QPushButton(f"📎 {att['name']}  ✕")
            chip.setStyleSheet("padding:2px 7px;font-size:11px;border-radius:10px;")
            chip.clicked.connect(lambda _=False, p=att["path"]: self._remove_attachment(p))
            self._attach_bar.addWidget(chip)
        self._attach_bar.addStretch(1)
        self._attach_container.setVisible(True)

    # ------------------------------------------------------------------
    # Provider / Model Sync & Project Isolation
    # ------------------------------------------------------------------
    def _sync_provider_controls(self):
        active_pid = self._settings.get("activeProvider", "gemini-cli")
        self._provider_combo.blockSignals(True)
        for idx in range(self._provider_combo.count()):
            if self._provider_combo.itemData(idx) == active_pid:
                self._provider_combo.setCurrentIndex(idx)
                break
        self._provider_combo.blockSignals(False)
        self._populate_models_for_active()

    def _populate_models_for_active(self):
        pid = self._settings.get("activeProvider", "gemini-cli")
        cur_model = (self._settings.get("providers", {}).get(pid) or {}).get("model", "")
        self._model_combo.blockSignals(True)
        self._model_combo.clear()
        items = models_mod.get_models_for_provider(pid)
        found = -1
        for idx, item in enumerate(items):
            display = item["label"]
            self._model_combo.addItem(display, item["id"])
            if item["id"] == cur_model:
                found = idx
        if found >= 0:
            self._model_combo.setCurrentIndex(found)
        elif cur_model:
            self._model_combo.addItem(cur_model, cur_model)
            self._model_combo.setCurrentIndex(self._model_combo.count() - 1)
        self._model_combo.blockSignals(False)

    def _on_provider_changed(self):
        pid = self._provider_combo.currentData()
        if not pid:
            return
        self._settings["activeProvider"] = pid
        self._settings = settings_mod.save_settings(self._settings)
        self._populate_models_for_active()

    def _on_model_changed(self):
        pid = self._settings.get("activeProvider", "gemini-cli")
        idx = self._model_combo.currentIndex()
        text = self._model_combo.currentText().strip()
        if idx >= 0 and text == self._model_combo.itemText(idx):
            model_id = self._model_combo.itemData(idx) or ""
        else:
            model_id = text
        self._settings["providers"][pid]["model"] = model_id
        self._settings = settings_mod.save_settings(self._settings)

    def _refresh_instance_badge(self):
        info = nuke_tools.get_current_script_info()
        name = info.get("scriptName", "Untitled")
        srv = mcp_mod.get_mcp_server()
        port_part = f" · :{srv.port}" if srv.running else ""
        self._instance_badge.setText(f"{name} · PID {os.getpid()}{port_part}")
        self._instance_badge.setToolTip(
            f"当前面板专属绑定到此 Nuke 进程 (PID {os.getpid()})\n"
            f"工程路径：{info.get('scriptPath') or '未保存'}\n"
            f"动态 MCP：{srv.url if srv.running else '按需启动'}"
        )

    def _check_script_changed(self):
        info = nuke_tools.get_current_script_info()
        new_path = info.get("scriptPath", "")
        if new_path != self._current_script_path and not self._busy:
            self._current_script_path = new_path
            self._chat_store.load(new_path)
            self._render_chat_view()
        self._refresh_instance_badge()

    def _schedule_render(self):
        if not self._render_pending:
            self._render_pending = True
            self._render_timer.start()

    def _flush_render(self):
        self._render_pending = False
        self._render_chat_view()

    # ------------------------------------------------------------------
    # Chat Rendering
    # ------------------------------------------------------------------
    def _render_chat_view(self):
        parts = []
        if not self._chat_store.messages and not self._busy:
            parts.append(
                "<div style='color:#9aa1ae;padding:18px 10px;line-height:1.6;'>"
                "<b style='color:#f09a36;font-size:13px;'>Nuke AI Copilot 已就绪</b><br>"
                "本对话窗口直接运行在当前 Nuke 进程内，多开多个 Nuke 工程时各自独立工作、绝不串台。<br><br>"
                "你可以这样开始：<br>"
                "• <i>「查看当前节点图结构，帮我梳理一下合成链路」</i><br>"
                "• <i>「在选中节点后面加一套电影感辉光和暗角调色，暴露总控参数」</i><br>"
                "• <i>「渲染当前帧预览图，帮我检查抠像边缘有没有溢色」</i>"
                "</div>"
            )

        for msg in self._chat_store.messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "user":
                att_html = ""
                atts = msg.get("attachments") or []
                if atts:
                    chips = " ".join(
                        f"<span style='background:#3a4252;color:#cfe2ff;padding:1px 6px;border-radius:4px;font-size:11px;'>📎 {html.escape(a.get('name', ''))}</span>"
                        for a in atts
                    )
                    att_html = f"<div style='margin-bottom:4px;'>{chips}</div>"
                parts.append(
                    "<div style='margin:8px 0 8px 24px;padding:8px 11px;background:#2e3542;"
                    "border:1px solid #404b5e;border-radius:8px;'>"
                    "<div style='font-size:10px;color:#8fd3ff;margin-bottom:3px;font-weight:600;'>你</div>"
                    f"{att_html}"
                    f"<div style='line-height:1.5;'>{_render_simple_markdown(content)}</div>"
                    "</div>"
                )
            else:
                tools_html = ""
                tcs = msg.get("toolCalls") or []
                if tcs:
                    rows = []
                    for t in tcs:
                        icon = "✓" if t.get("ok", True) else "✗"
                        color = "#5ad48b" if t.get("ok", True) else "#f06a6a"
                        rows.append(
                            f"<div style='color:{color};font-size:11px;'>{icon} {html.escape(t.get('name', ''))}</div>"
                        )
                    tools_html = (
                        "<div style='background:#181a1f;border:1px solid #2e323c;border-radius:5px;"
                        "padding:5px 8px;margin-bottom:6px;'>" + "".join(rows) + "</div>"
                    )
                parts.append(
                    "<div style='margin:8px 24px 8px 0;padding:8px 11px;background:#262930;"
                    "border:1px solid #383d47;border-radius:8px;'>"
                    "<div style='font-size:10px;color:#f09a36;margin-bottom:3px;font-weight:600;'>Nuke AI Copilot</div>"
                    f"{tools_html}"
                    f"<div style='line-height:1.5;'>{_render_simple_markdown(content)}</div>"
                    "</div>"
                )

        if self._busy:
            tool_rows = []
            for t in self._live_tools:
                if t["status"] == "running":
                    tool_rows.append(
                        f"<div style='color:#f5b951;font-size:11px;'>⚙ 正在执行 {html.escape(t['name'])}...</div>"
                    )
                else:
                    icon = "✓" if t.get("ok", True) else "✗"
                    color = "#5ad48b" if t.get("ok", True) else "#f06a6a"
                    tool_rows.append(
                        f"<div style='color:{color};font-size:11px;'>{icon} {html.escape(t['name'])}</div>"
                    )
            live_tools_html = (
                "<div style='background:#181a1f;border:1px solid #2e323c;border-radius:5px;"
                "padding:5px 8px;margin-bottom:6px;'>" + "".join(tool_rows) + "</div>"
                if tool_rows
                else ""
            )
            live_text = "\n\n".join(v for v in self._live_stream_chunks.values() if v).strip()
            body_html = (
                _render_simple_markdown(live_text)
                if live_text
                else "<span style='color:#8f96a3;'>正在思考与调用 Nuke 工具...</span>"
            )
            parts.append(
                "<div style='margin:8px 24px 8px 0;padding:8px 11px;background:#262930;"
                "border:1px solid #e68a2e;border-radius:8px;'>"
                "<div style='font-size:10px;color:#f09a36;margin-bottom:3px;font-weight:600;'>Nuke AI Copilot · 处理中</div>"
                f"{live_tools_html}"
                f"<div style='line-height:1.5;'>{body_html}</div>"
                "</div>"
            )

        self._chat_view.setHtml("<html><body>" + "".join(parts) + "</body></html>")
        sb = self._chat_view.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    # ------------------------------------------------------------------
    # Actions & Agent Execution
    # ------------------------------------------------------------------
    def _on_open_settings(self):
        dlg = SettingsDialog(self._settings, parent=self)
        if exec_dialog(dlg) == QtWidgets.QDialog.Accepted:
            self._settings = dlg.get_settings()
            self._sync_provider_controls()
            self._refresh_instance_badge()

    def _on_new_chat(self):
        if self._busy:
            return
        self._chat_store.new_session(self._current_script_path)
        self._render_chat_view()

    def _on_open_history(self):
        if self._busy:
            return
        dlg = HistoryDialog(self._chat_store, parent=self)
        if exec_dialog(dlg) == QtWidgets.QDialog.Accepted:
            if dlg.request_new_session:
                self._chat_store.new_session(self._current_script_path)
            elif dlg.selected_session_id:
                self._chat_store.load_session(dlg.selected_session_id)
            self._render_chat_view()

    def _on_clear_chat(self):
        self._on_new_chat()

    def _on_send_or_stop(self):
        if self._busy:
            if self._cancel_event:
                self._cancel_event.set()
            return
        self._on_send_clicked()

    def _on_send_clicked(self):
        if self._busy:
            return
        text = self._prompt_input.toPlainText().strip()
        if not text and not self._attachments:
            return

        # Sync project path & active dropdowns before sending
        self._check_script_changed()
        self._on_model_changed()

        atts = list(self._attachments)
        self._attachments = []
        self._rebuild_attach_bar()
        self._prompt_input.clear()

        self._chat_store.append_message("user", text, attachments=atts)

        self._busy = True
        self._busy_started_at = time.time()
        self._cancel_event = threading.Event()
        self._live_stream_chunks = {}
        self._live_tools = []
        self._send_btn.setText("停止")
        self._send_btn.setObjectName("DangerButton")
        self._send_btn.style().unpolish(self._send_btn)
        self._send_btn.style().polish(self._send_btn)
        self._render_chat_view()

        history_snapshot = list(self._chat_store.messages)
        settings_snapshot = settings_mod.deep_merge(self._settings, {})
        active_pid = settings_snapshot.get("activeProvider", "gemini-cli")
        resume_sid = self._chat_store.get_cli_session(active_pid)
        cancel_ev = self._cancel_event

        def _confirm_script_blocking(code_str):
            holder = {"event": threading.Event(), "approved": False}
            self._signals.confirm_script_req.emit(code_str, holder)
            holder["event"].wait()
            return holder["approved"]

        callbacks = {
            "on_text_delta": lambda cid, delta: self._signals.text_delta.emit(cid, delta),
            "on_text_block": lambda cid, blk: self._signals.text_block.emit(cid, blk),
            "on_tool_start": lambda cid, name, args: self._signals.tool_start.emit(cid, name, args),
            "on_tool_end": lambda cid, name, args, res: self._signals.tool_end.emit(cid, name, args, res),
            "confirm_script": _confirm_script_blocking,
        }

        def _worker():
            try:
                res = providers_mod.run_agent_turn(
                    settings_snapshot,
                    history_snapshot,
                    callbacks=callbacks,
                    cancel_event=cancel_ev,
                    resume_session_id=resume_sid,
                )
                self._signals.turn_done.emit({"provider": active_pid, "result": res})
            except Exception as exc:
                self._signals.turn_error.emit(str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Signal Slots (Main GUI Thread)
    # ------------------------------------------------------------------
    def _on_text_delta(self, chunk_id, delta):
        self._live_stream_chunks[chunk_id] = self._live_stream_chunks.get(chunk_id, "") + delta
        self._schedule_render()

    def _on_text_block(self, chunk_id, block):
        self._live_stream_chunks[chunk_id] = block
        self._schedule_render()

    def _on_tool_start(self, call_id, name, _args):
        self._live_tools.append({"id": call_id, "name": name, "status": "running", "ok": True})
        self._refresh_instance_badge()
        self._schedule_render()

    def _on_tool_end(self, call_id, name, _args, res):
        ok = not (isinstance(res, dict) and res.get("ok") is False)
        for item in self._live_tools:
            if item["id"] == call_id:
                item["status"] = "done"
                item["ok"] = ok
                break
        self._schedule_render()

    def _on_confirm_script_req(self, code_str, holder):
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("确认执行 Nuke Python 脚本")
        box.setText("AI 请求在当前 Nuke 工程中执行以下 Python 脚本，是否允许？")
        box.setDetailedText(code_str)
        box.setStandardButtons(QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        box.setDefaultButton(QtWidgets.QMessageBox.Yes)
        holder["approved"] = exec_dialog(box) == QtWidgets.QMessageBox.Yes
        holder["event"].set()

    def _finish_busy_state(self):
        self._busy = False
        self._cancel_event = None
        self._send_btn.setText("发送")
        self._send_btn.setObjectName("PrimaryButton")
        self._send_btn.style().unpolish(self._send_btn)
        self._send_btn.style().polish(self._send_btn)
        self._refresh_instance_badge()

    def _on_turn_done(self, payload):
        provider_id = payload.get("provider", "")
        res = payload.get("result") or {}
        reply_text = (res.get("text") or "").strip() or "操作已完成。"
        session_id = res.get("sessionId") or ""
        if session_id and provider_id:
            self._chat_store.set_cli_session(provider_id, session_id)
        tool_summary = [{"name": t["name"], "ok": t.get("ok", True)} for t in self._live_tools]
        self._chat_store.append_message("assistant", reply_text, tool_calls=tool_summary)
        self._finish_busy_state()
        self._render_chat_view()

    def _on_turn_error(self, err_msg):
        tool_summary = [{"name": t["name"], "ok": t.get("ok", True)} for t in self._live_tools]
        self._chat_store.append_message("assistant", f"**执行出错：**\n`{err_msg}`", tool_calls=tool_summary)
        self._finish_busy_state()
        self._render_chat_view()
