"""
Nuke AI Copilot — Settings Dialog
Tab 1: Account Login (Zero API Key) — Google agy, Claude Code, OpenAI Codex
Tab 2: API Key Providers — OpenRouter, OpenAI, Anthropic, Gemini, Custom
Tab 3: General & Security + Multi-Instance MCP Info
"""

import copy
import threading

from ..core import mcp_server as mcp_mod
from ..core import models as models_mod
from ..core import providers as providers_mod
from ..core import settings as settings_mod
from ..qt_compat import QtCore, QtWidgets
from .styles import DARK_STYLESHEET

API_PROVIDERS = [
    ("openrouter", "OpenRouter"),
    ("openai", "OpenAI"),
    ("anthropic", "Anthropic (Claude)"),
    ("gemini", "Google Gemini API"),
    ("custom", "自定义 OpenAI 兼容接口 (DeepSeek / Ollama / 中转)"),
]


class _WorkerSignals(QtCore.QObject):
    finished = QtCore.Signal(object)
    progress = QtCore.Signal(str)


class SettingsDialog(QtWidgets.QDialog):
    """Modal settings dialog for configuring accounts, API keys, and security."""

    def __init__(self, current_settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nuke AI Copilot — 设置")
        self.resize(680, 560)
        self.setStyleSheet(DARK_STYLESHEET)

        self._settings = copy.deepcopy(current_settings)
        self._cli_widgets = {}
        self._api_widgets = {}
        self._active_workers = []

        root_layout = QtWidgets.QVBoxLayout(self)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(10)

        self._tabs = QtWidgets.QTabWidget()
        self._tabs.addTab(self._build_cli_tab(), "账号免 API 登录")
        self._tabs.addTab(self._build_api_tab(), "API Key 接口")
        self._tabs.addTab(self._build_general_tab(), "通用与多开信息")
        root_layout.addWidget(self._tabs, 1)

        btn_row = QtWidgets.QHBoxLayout()
        self._active_label = QtWidgets.QLabel()
        self._refresh_active_label()
        btn_row.addWidget(self._active_label)
        btn_row.addStretch(1)

        cancel_btn = QtWidgets.QPushButton("取消")
        cancel_btn.clicked.connect(self.reject)
        save_btn = QtWidgets.QPushButton("保存设置")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        root_layout.addLayout(btn_row)

        # Trigger async status check for all 3 CLIs on open
        QtCore.QTimer.singleShot(50, self._refresh_all_cli_status)

    def get_settings(self):
        return self._settings

    def _refresh_active_label(self):
        pid = self._settings.get("activeProvider", "gemini-cli")
        label = settings_mod.PROVIDER_LABELS.get(pid, pid)
        self._active_label.setText(f"当前默认引擎：{label}")

    def _run_bg(self, fn, on_done, on_progress=None):
        sig = _WorkerSignals()
        sig.finished.connect(on_done)
        if on_progress:
            sig.progress.connect(on_progress)
        self._active_workers.append(sig)

        def _target():
            try:
                res = fn(sig.progress.emit)
            except Exception as exc:
                res = {"ok": False, "error": str(exc)}
            sig.finished.emit(res)

        threading.Thread(target=_target, daemon=True).start()

    # ------------------------------------------------------------------
    # Tab 1: Account Login (CLI)
    # ------------------------------------------------------------------
    def _build_cli_tab(self):
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        container = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(container)
        layout.setSpacing(10)

        tip = QtWidgets.QLabel(
            "直接登录你自己的 Google / Claude / OpenAI 订阅账号，无需填写 API Key。\n"
            "每个 Nuke 窗口会自动分配独立本地 MCP 端口，多开工程互不干扰。"
        )
        tip.setWordWrap(True)
        tip.setObjectName("StatusMuted")
        layout.addWidget(tip)

        for cli_id in ("gemini-cli", "claude-cli", "codex-cli"):
            meta = settings_mod.CLI_PACKAGES[cli_id]
            cfg = self._settings["providers"][cli_id]
            box = QtWidgets.QGroupBox(meta["label"])
            vbox = QtWidgets.QVBoxLayout(box)

            status_lbl = QtWidgets.QLabel("正在检测状态...")
            status_lbl.setObjectName("StatusMuted")
            vbox.addWidget(status_lbl)

            path_row = QtWidgets.QHBoxLayout()
            path_row.addWidget(QtWidgets.QLabel("可执行路径:"))
            path_edit = QtWidgets.QLineEdit(cfg.get("binaryPath", meta["defaultBin"]))
            path_row.addWidget(path_edit, 1)
            vbox.addLayout(path_row)

            btn_row = QtWidgets.QHBoxLayout()
            install_btn = QtWidgets.QPushButton("一键安装")
            login_btn = QtWidgets.QPushButton("登录账号")
            logout_btn = QtWidgets.QPushButton("退出登录")
            default_btn = QtWidgets.QPushButton("设为默认")
            default_btn.setObjectName("PrimaryButton")

            install_btn.clicked.connect(lambda _=False, cid=cli_id: self._on_cli_install(cid))
            login_btn.clicked.connect(lambda _=False, cid=cli_id: self._on_cli_login(cid))
            logout_btn.clicked.connect(lambda _=False, cid=cli_id: self._on_cli_logout(cid))
            default_btn.clicked.connect(lambda _=False, cid=cli_id: self._set_active_provider(cid))

            btn_row.addWidget(install_btn)
            btn_row.addWidget(login_btn)
            btn_row.addWidget(logout_btn)
            btn_row.addStretch(1)
            btn_row.addWidget(default_btn)
            vbox.addLayout(btn_row)

            self._cli_widgets[cli_id] = {
                "status": status_lbl,
                "path": path_edit,
                "install": install_btn,
                "login": login_btn,
                "logout": logout_btn,
                "default": default_btn,
            }
            layout.addWidget(box)

        refresh_btn = QtWidgets.QPushButton("刷新全部账号状态")
        refresh_btn.clicked.connect(self._refresh_all_cli_status)
        layout.addWidget(refresh_btn, 0, QtCore.Qt.AlignLeft)
        layout.addStretch(1)
        scroll.setWidget(container)
        return scroll

    def _refresh_all_cli_status(self):
        for cli_id in ("gemini-cli", "claude-cli", "codex-cli"):
            self._refresh_single_cli_status(cli_id)

    def _refresh_single_cli_status(self, cli_id):
        w = self._cli_widgets[cli_id]
        custom_bin = w["path"].text().strip()
        w["status"].setText("检测中...")

        def _work(_emit):
            return settings_mod.check_cli_auth_status(cli_id, custom_bin)

        def _done(st):
            if not isinstance(st, dict):
                w["status"].setText("检测失败")
                return
            if not st.get("installed"):
                w["status"].setText("未安装 — 请点击「一键安装」")
                w["status"].setObjectName("StatusWarn")
            elif st.get("loggedIn"):
                acc = st.get("account") or "已授权"
                w["status"].setText(f"已登录：{acc}  ({st.get('path', '')})")
                w["status"].setObjectName("StatusOk")
            else:
                w["status"].setText(f"已安装但未登录  ({st.get('path', '')})")
                w["status"].setObjectName("StatusWarn")
            w["status"].style().unpolish(w["status"])
            w["status"].style().polish(w["status"])

        self._run_bg(_work, _done)

    def _on_cli_install(self, cli_id):
        w = self._cli_widgets[cli_id]
        w["install"].setEnabled(False)
        w["status"].setText("正在安装，请稍候...")

        def _work(emit):
            return settings_mod.install_cli_package(cli_id, on_output=lambda s: emit(s.strip()))

        def _done(res):
            w["install"].setEnabled(True)
            if isinstance(res, dict) and res.get("ok"):
                w["status"].setText("安装完成，正在检测状态...")
                self._refresh_single_cli_status(cli_id)
            else:
                err = res.get("error", "安装失败") if isinstance(res, dict) else str(res)
                QtWidgets.QMessageBox.warning(self, "安装失败", err)
                self._refresh_single_cli_status(cli_id)

        self._run_bg(_work, _done, on_progress=lambda txt: w["status"].setText(txt[-80:] or "安装中..."))

    def _on_cli_login(self, cli_id):
        w = self._cli_widgets[cli_id]
        custom_bin = w["path"].text().strip()
        w["login"].setEnabled(False)
        w["status"].setText("正在拉起浏览器登录，请在浏览器中完成授权...")

        def _work(emit):
            return settings_mod.run_cli_login(cli_id, custom_bin=custom_bin, on_url=lambda u: emit(f"登录链接: {u}"))

        def _done(res):
            w["login"].setEnabled(True)
            if isinstance(res, dict) and res.get("ok"):
                self._refresh_single_cli_status(cli_id)
            else:
                err = res.get("error", "登录失败") if isinstance(res, dict) else str(res)
                QtWidgets.QMessageBox.warning(self, "登录未完成", err)
                self._refresh_single_cli_status(cli_id)

        self._run_bg(_work, _done, on_progress=lambda txt: w["status"].setText(txt))

    def _on_cli_logout(self, cli_id):
        w = self._cli_widgets[cli_id]
        custom_bin = w["path"].text().strip()

        def _work(_emit):
            return settings_mod.logout_cli(cli_id, custom_bin=custom_bin)

        self._run_bg(_work, lambda _r: self._refresh_single_cli_status(cli_id))

    # ------------------------------------------------------------------
    # Tab 2: API Key Providers
    # ------------------------------------------------------------------
    def _build_api_tab(self):
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        container = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(container)
        layout.setSpacing(10)

        for pid, title in API_PROVIDERS:
            cfg = self._settings["providers"][pid]
            box = QtWidgets.QGroupBox(title)
            form = QtWidgets.QFormLayout(box)

            key_edit = QtWidgets.QLineEdit(cfg.get("apiKey", ""))
            key_edit.setEchoMode(QtWidgets.QLineEdit.Password)
            key_edit.setPlaceholderText("填写 API Key（本地 Ollama 可留空）")

            url_edit = QtWidgets.QLineEdit(cfg.get("baseUrl", ""))

            model_row = QtWidgets.QHBoxLayout()
            model_combo = QtWidgets.QComboBox()
            model_combo.setEditable(True)
            self._populate_model_combo(model_combo, pid, cfg.get("model", ""))
            fetch_btn = QtWidgets.QPushButton("拉取模型")
            fetch_btn.clicked.connect(lambda _=False, p=pid: self._on_fetch_models(p))
            model_row.addWidget(model_combo, 1)
            model_row.addWidget(fetch_btn)

            form.addRow("API Key:", key_edit)
            form.addRow("Base URL:", url_edit)
            form.addRow("模型:", model_row)

            action_row = QtWidgets.QHBoxLayout()
            test_lbl = QtWidgets.QLabel("")
            test_lbl.setObjectName("StatusMuted")
            test_btn = QtWidgets.QPushButton("测试连接")
            test_btn.clicked.connect(lambda _=False, p=pid: self._on_test_api(p))
            default_btn = QtWidgets.QPushButton("设为默认")
            default_btn.setObjectName("PrimaryButton")
            default_btn.clicked.connect(lambda _=False, p=pid: self._set_active_provider(p))

            action_row.addWidget(test_btn)
            action_row.addWidget(test_lbl, 1)
            action_row.addWidget(default_btn)
            form.addRow(action_row)

            self._api_widgets[pid] = {
                "apiKey": key_edit,
                "baseUrl": url_edit,
                "model": model_combo,
                "status": test_lbl,
                "fetch": fetch_btn,
                "test": test_btn,
            }
            layout.addWidget(box)

        layout.addStretch(1)
        scroll.setWidget(container)
        return scroll

    def _populate_model_combo(self, combo, provider_id, selected_id):
        combo.blockSignals(True)
        combo.clear()
        items = models_mod.get_models_for_provider(provider_id)
        found_idx = -1
        for idx, item in enumerate(items):
            combo.addItem(f"{item['label']} ({item['id']})" if item["id"] else item["label"], item["id"])
            if item["id"] == selected_id:
                found_idx = idx
        if found_idx >= 0:
            combo.setCurrentIndex(found_idx)
        elif selected_id:
            combo.setEditText(selected_id)
        combo.blockSignals(False)

    def _collect_api_cfg(self, pid):
        w = self._api_widgets[pid]
        combo = w["model"]
        idx = combo.currentIndex()
        data_id = combo.itemData(idx) if idx >= 0 else None
        text = combo.currentText().strip()
        if data_id is not None and (text == combo.itemText(idx)):
            model_id = data_id
        else:
            model_id = text
        return {
            "apiKey": w["apiKey"].text().strip(),
            "baseUrl": w["baseUrl"].text().strip(),
            "model": model_id,
        }

    def _on_fetch_models(self, pid):
        w = self._api_widgets[pid]
        cfg = self._collect_api_cfg(pid)
        w["fetch"].setEnabled(False)
        w["status"].setText("正在拉取模型列表...")

        def _work(_emit):
            return models_mod.fetch_live_models(pid, cfg)

        def _done(res):
            w["fetch"].setEnabled(True)
            if isinstance(res, dict) and res.get("ok"):
                self._populate_model_combo(w["model"], pid, cfg.get("model", ""))
                w["status"].setText(f"已更新 {len(res.get('models', []))} 个模型")
            else:
                w["status"].setText(f"拉取失败: {res.get('error', '') if isinstance(res, dict) else res}")

        self._run_bg(_work, _done)

    def _on_test_api(self, pid):
        w = self._api_widgets[pid]
        cfg = self._collect_api_cfg(pid)
        w["test"].setEnabled(False)
        w["status"].setText("测试连接中...")

        def _work(_emit):
            return providers_mod.test_provider_connection(pid, cfg)

        def _done(res):
            w["test"].setEnabled(True)
            if isinstance(res, dict) and res.get("ok"):
                w["status"].setText(res.get("message", "连接成功"))
                w["status"].setObjectName("StatusOk")
            else:
                w["status"].setText(res.get("message", "连接失败") if isinstance(res, dict) else str(res))
                w["status"].setObjectName("StatusWarn")
            w["status"].style().unpolish(w["status"])
            w["status"].style().polish(w["status"])

        self._run_bg(_work, _done)

    # ------------------------------------------------------------------
    # Tab 3: General & Security
    # ------------------------------------------------------------------
    def _build_general_tab(self):
        widget = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(widget)
        layout.setSpacing(12)

        sec_box = QtWidgets.QGroupBox("脚本安全与偏好")
        form = QtWidgets.QFormLayout(sec_box)

        self._security_combo = QtWidgets.QComboBox()
        self._security_combo.addItem("自动执行（报错时自动 Undo 回滚）", "auto")
        self._security_combo.addItem("执行 Python 脚本前弹窗确认", "confirm_scripts")
        cur_sec = (self._settings.get("general") or {}).get("securityMode", "auto")
        self._security_combo.setCurrentIndex(1 if cur_sec == "confirm_scripts" else 0)

        self._lang_combo = QtWidgets.QComboBox()
        self._lang_combo.addItem("简体中文", "zh")
        self._lang_combo.addItem("English", "en")
        cur_lang = (self._settings.get("general") or {}).get("language", "zh")
        self._lang_combo.setCurrentIndex(1 if cur_lang == "en" else 0)

        self._custom_instr = QtWidgets.QTextEdit()
        self._custom_instr.setPlaceholderText("例如：所有新建的 Grade 节点请统一命名为 GRD_xxx；默认输出 EXR DWAA...")
        self._custom_instr.setPlainText((self._settings.get("general") or {}).get("customInstructions", ""))
        self._custom_instr.setMaximumHeight(110)

        form.addRow("脚本执行模式:", self._security_combo)
        form.addRow("默认回复语言:", self._lang_combo)
        form.addRow("自定义指令:", self._custom_instr)
        layout.addWidget(sec_box)

        mcp_box = QtWidgets.QGroupBox("多开实例隔离状态（只读）")
        mcp_layout = QtWidgets.QVBoxLayout(mcp_box)
        srv = mcp_mod.get_mcp_server()
        port_txt = f"http://127.0.0.1:{srv.port}/mcp" if srv.running else "尚未启动（使用 CLI 账号模式时自动启动）"
        info_lbl = QtWidgets.QLabel(
            f"当前 Nuke 进程专属实例名：{srv.instance_name}\n"
            f"本窗口动态 MCP 端点：{port_txt}\n"
            f"配置文件路径：{settings_mod.SETTINGS_FILE}\n\n"
            "每个 Nuke 窗口拥有完全独立的动态端口和进程内工具上下文，可放心同时开启多个 Nuke 工程。"
        )
        info_lbl.setWordWrap(True)
        info_lbl.setObjectName("StatusMuted")
        mcp_layout.addWidget(info_lbl)
        layout.addWidget(mcp_box)

        layout.addStretch(1)
        return widget

    def _set_active_provider(self, provider_id):
        self._settings["activeProvider"] = provider_id
        self._refresh_active_label()

    def _on_save(self):
        for cli_id, w in self._cli_widgets.items():
            self._settings["providers"][cli_id]["binaryPath"] = w["path"].text().strip() or settings_mod.CLI_PACKAGES[cli_id]["defaultBin"]
        for pid in self._api_widgets:
            self._settings["providers"][pid] = self._collect_api_cfg(pid)

        self._settings["general"]["securityMode"] = self._security_combo.currentData()
        self._settings["general"]["language"] = self._lang_combo.currentData()
        self._settings["general"]["customInstructions"] = self._custom_instr.toPlainText().strip()

        self._settings = settings_mod.save_settings(self._settings)
        self.accept()
