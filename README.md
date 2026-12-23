# Nuke AI Copilot

内嵌在 **Foundry Nuke（13 / 14 / 15 / 16+）** 内部的多实例 AI 副驾驶面板，彻底解决同时开启多个 Nuke 窗口时外部 MCP 端口冲突、连错工程的问题。

---

## 核心特性

- **多开 Nuke 彻底不打架**：
  - **API Key 模式**：完全在当前 Nuke 进程内通过主线程执行节点操作，**0 端口占用，100% 绑定当前工程**。
  - **账号免 API 登录模式（CLI）**：每个 Nuke 进程启动时向操作系统申请独立的随机空闲端口（`127.0.0.1:<随机端口>/mcp`），并按进程 PID 隔离实例名（`nuke_copilot_<pid>`），退出时自动注销清理。
  - 面板顶部实时显示当前绑定的 `.nk` 工程名与进程 PID，按 `.nk` 路径自动隔离保存各自聊天历史。
- **三大账号免 API 登录（和 OpenAE Copilot 一致）**：
  - **Google Gemini 账号**：Antigravity CLI (`agy`)
  - **Claude 账号**：Claude Code CLI (`claude`)
  - **OpenAI / ChatGPT 账号**：OpenAI Codex CLI (`codex`)
  - 设置页内置**一键安装、一键浏览器登录、实时状态检测、退出登录**。
- **五大 API Key 接口全兼容**：
  - **OpenRouter**、**OpenAI**、**Anthropic (Claude)**、**Google Gemini API**、**自定义 OpenAI 兼容接口**（DeepSeek、OneAPI 中转站、本地 Ollama / LM Studio 等）。
- **专业 Nuke 内置工具集 + 视觉自检**：
  - `scene_overview`、`get_node_info`、`create_nodes`、`connect_nodes`、`set_knobs`、`delete_nodes`、`list_plugins`
  - `run_python`：在独立 `nuke.Undo` 撤销组中运行，报错自动回滚不留脏节点；支持在设置中开启“执行前弹窗确认”。
  - `render_preview`：直接渲染指定节点或当前 Viewer 的画面发给 AI 视觉自检，临时节点自动清理。
  - 支持点击 `📎`、拖拽文件、或在输入框直接 **`Ctrl+V` 粘贴截图**作为参考图。

---

## 安装与使用（Windows）

1. 双击根目录下的 **`一键安装.bat`**（会自动安装到 `~/.nuke/nuke_ai_copilot` 并安全注册到 `~/.nuke/menu.py`）。
2. 重启 Nuke，通过以下任一方式打开面板：
   - 顶部菜单：**`AI Copilot -> 打开 Nuke AI Copilot`**（快捷键 **`Alt+Shift+A`**）
   - 任意 Pane 右上角菜单 -> **`Windows -> Custom -> Nuke AI Copilot`**（可停靠在任意位置并保存 Workspace）
3. 点击面板右上角 **`⚙ 设置`**，登录你的账号或填入 API Key 即可开始对话。
4. 如需卸载，随时双击 **`一键卸载.bat`**。
