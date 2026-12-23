"""
Nuke AI Copilot — Chat History Dialog
Browse, search, switch to, or delete saved conversation sessions.
"""

import datetime

from ..qt_compat import QtCore, QtWidgets
from .styles import DARK_STYLESHEET


def _fmt_time(ts):
    if not ts:
        return ""
    try:
        dt = datetime.datetime.fromtimestamp(int(ts))
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ""


class HistoryDialog(QtWidgets.QDialog):
    """Modal dialog displaying saved Nuke AI Copilot conversations."""

    def __init__(self, chat_store, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nuke AI Copilot — 历史对话记录")
        self.resize(560, 440)
        self.setStyleSheet(DARK_STYLESHEET)

        self._store = chat_store
        self.selected_session_id = None
        self.request_new_session = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # Top filter row
        top_row = QtWidgets.QHBoxLayout()
        self._search_edit = QtWidgets.QLineEdit()
        self._search_edit.setPlaceholderText("搜索对话标题或 .nk 工程名...")
        self._search_edit.textChanged.connect(self._refresh_list)
        top_row.addWidget(self._search_edit, 1)

        self._only_cur_cb = QtWidgets.QCheckBox("仅当前工程")
        self._only_cur_cb.toggled.connect(self._refresh_list)
        top_row.addWidget(self._only_cur_cb)
        layout.addLayout(top_row)

        # Session list
        self._list = QtWidgets.QListWidget()
        self._list.setStyleSheet(
            "QListWidget { background:#1c1e22; border:1px solid #383d47; border-radius:6px; padding:4px; }"
            "QListWidget::item { padding:8px; border-bottom:1px solid #2b2f38; border-radius:4px; }"
            "QListWidget::item:selected { background:#333c4d; color:#ffffff; }"
        )
        self._list.itemDoubleClicked.connect(self._on_open_selected)
        layout.addWidget(self._list, 1)

        # Bottom actions
        btn_row = QtWidgets.QHBoxLayout()
        new_btn = QtWidgets.QPushButton("＋ 新对话")
        new_btn.clicked.connect(self._on_new_session)
        del_btn = QtWidgets.QPushButton("删除所选")
        del_btn.clicked.connect(self._on_delete_selected)
        btn_row.addWidget(new_btn)
        btn_row.addWidget(del_btn)
        btn_row.addStretch(1)

        close_btn = QtWidgets.QPushButton("关闭")
        close_btn.clicked.connect(self.reject)
        open_btn = QtWidgets.QPushButton("打开对话")
        open_btn.setObjectName("PrimaryButton")
        open_btn.clicked.connect(self._on_open_selected)
        btn_row.addWidget(close_btn)
        btn_row.addWidget(open_btn)
        layout.addLayout(btn_row)

        self._refresh_list()

    def _refresh_list(self):
        self._list.clear()
        query = self._search_edit.text().strip().lower()
        only_cur = self._only_cur_cb.isChecked()
        sessions = self._store.list_sessions(only_current_script=only_cur)
        cur_id = self._store.session_id

        shown = 0
        for s in sessions:
            title = s["title"]
            sname = s["scriptName"]
            if query and query not in title.lower() and query not in sname.lower():
                continue
            tag = " [当前]" if s["id"] == cur_id else ""
            text = f"{title}{tag}\n{sname}  ·  {s['messageCount']} 条消息  ·  {_fmt_time(s['updatedAt'])}"
            item = QtWidgets.QListWidgetItem(text)
            item.setData(QtCore.Qt.UserRole, s["id"])
            self._list.addItem(item)
            if s["id"] == cur_id:
                self._list.setCurrentItem(item)
            shown += 1

        if shown == 0:
            empty = QtWidgets.QListWidgetItem("暂无历史对话记录")
            empty.setFlags(QtCore.Qt.NoItemFlags)
            self._list.addItem(empty)

    def _current_id(self):
        item = self._list.currentItem()
        if item is None:
            return None
        return item.data(QtCore.Qt.UserRole)

    def _on_open_selected(self):
        sid = self._current_id()
        if not sid:
            return
        self.selected_session_id = sid
        self.accept()

    def _on_new_session(self):
        self.request_new_session = True
        self.accept()

    def _on_delete_selected(self):
        sid = self._current_id()
        if not sid:
            return
        self._store.delete_session(sid)
        self._refresh_list()
