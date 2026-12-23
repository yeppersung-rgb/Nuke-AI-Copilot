"""Dark theme stylesheet tailored for Foundry Nuke's native UI."""

DARK_STYLESHEET = """
QWidget {
    background-color: #24262b;
    color: #e4e7ec;
    font-family: "Segoe UI", "Microsoft YaHei UI", sans-serif;
    font-size: 12px;
}

QFrame#HeaderBar {
    background-color: #1c1e22;
    border-bottom: 1px solid #343841;
}

QLabel#TitleLabel {
    font-size: 13px;
    font-weight: 600;
    color: #f4f6fa;
    background: transparent;
}

QLabel#InstanceBadge {
    background-color: #2b333e;
    color: #8fd3ff;
    border: 1px solid #3c4d63;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
}

QTextBrowser#ChatView {
    background-color: #1f2126;
    border: none;
    padding: 8px;
    selection-background-color: #3a6ea5;
}

QFrame#InputContainer {
    background-color: #1c1e22;
    border-top: 1px solid #343841;
}

QPlainTextEdit#PromptInput {
    background-color: #2a2d34;
    color: #f0f2f5;
    border: 1px solid #3d424d;
    border-radius: 6px;
    padding: 6px 8px;
    font-size: 12px;
}

QPlainTextEdit#PromptInput:focus {
    border: 1px solid #f09a36;
}

QPushButton {
    background-color: #32363f;
    color: #e4e7ec;
    border: 1px solid #454b57;
    border-radius: 5px;
    padding: 5px 10px;
}

QPushButton:hover {
    background-color: #3d424d;
    border-color: #5a6272;
}

QPushButton:pressed {
    background-color: #282b32;
}

QPushButton:disabled {
    color: #777d8a;
    background-color: #292c33;
    border-color: #363a42;
}

QPushButton#PrimaryButton {
    background-color: #e68a2e;
    color: #15171a;
    border: 1px solid #f09a36;
    font-weight: 600;
}

QPushButton#PrimaryButton:hover {
    background-color: #f29b42;
}

QPushButton#DangerButton {
    background-color: #b83b3b;
    color: #ffffff;
    border: 1px solid #d14b4b;
    font-weight: 600;
}

QPushButton#DangerButton:hover {
    background-color: #cc4545;
}

QComboBox, QLineEdit, QTextEdit {
    background-color: #2a2d34;
    color: #eceff4;
    border: 1px solid #3d424d;
    border-radius: 4px;
    padding: 4px 6px;
}

QComboBox:hover, QLineEdit:focus, QTextEdit:focus {
    border-color: #f09a36;
}

QComboBox QAbstractItemView {
    background-color: #2a2d34;
    color: #eceff4;
    selection-background-color: #e68a2e;
    selection-color: #15171a;
    border: 1px solid #454b57;
}

QTabWidget::pane {
    border: 1px solid #383d47;
    border-radius: 4px;
    background-color: #24262b;
}

QTabBar::tab {
    background-color: #1c1e22;
    color: #a6adbb;
    padding: 7px 14px;
    border: 1px solid #343841;
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    margin-right: 2px;
}

QTabBar::tab:selected {
    background-color: #2b2f36;
    color: #f5f7fa;
    border-bottom: 2px solid #f09a36;
}

QGroupBox {
    border: 1px solid #383d47;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 12px;
    font-weight: 600;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: #d8dee9;
}

QLabel#StatusOk {
    color: #5ad48b;
    font-weight: 600;
}

QLabel#StatusWarn {
    color: #f5b951;
    font-weight: 600;
}

QLabel#StatusMuted {
    color: #8f96a3;
}
"""
