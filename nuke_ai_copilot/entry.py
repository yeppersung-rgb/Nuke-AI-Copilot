"""
Nuke AI Copilot — Foundry Nuke Startup Entry Point
Loaded automatically from `~/.nuke/menu.py`.
"""

import atexit

PANEL_ID = "com.nuke.ai.copilot.panel"
PANEL_TITLE = "Nuke AI Copilot"
WIDGET_EXPR = "__import__('nuke_ai_copilot.ui.panel', fromlist=['NukeAICopilotPanel']).NukeAICopilotPanel"
_FLOATING_PANEL = None


def _shutdown_cleanup():
    try:
        from .core import mcp_server, providers
        providers.cleanup_cli_registrations()
        srv = mcp_server.get_mcp_server()
        if srv.running:
            srv.stop()
    except Exception:
        pass


atexit.register(_shutdown_cleanup)


def show_copilot_panel():
    """Open or dock the Nuke AI Copilot panel inside the current Nuke window."""
    global _FLOATING_PANEL
    try:
        import nuke
        import nukescripts
        pane = nuke.getPaneFor("Properties.1") or nuke.getPaneFor("DAG.1")
        if pane is not None:
            panel = nukescripts.panels.registerWidgetAsPanel(
                WIDGET_EXPR,
                PANEL_TITLE,
                PANEL_ID,
                create=True,
            )
            panel.addToPane(pane)
            return panel
    except Exception:
        pass

    from .ui.panel import NukeAICopilotPanel
    if _FLOATING_PANEL is None:
        _FLOATING_PANEL = NukeAICopilotPanel()
        _FLOATING_PANEL.resize(440, 680)
    _FLOATING_PANEL.show()
    _FLOATING_PANEL.raise_()
    _FLOATING_PANEL.activateWindow()
    return _FLOATING_PANEL


def register_nuke_ui():
    """Register dockable panel, Nuke top menu command, and shortcut (Alt+Shift+A)."""
    try:
        import nuke
        import nukescripts
    except ImportError:
        return False

    try:
        nukescripts.panels.registerWidgetAsPanel(
            WIDGET_EXPR,
            PANEL_TITLE,
            PANEL_ID,
        )
    except Exception:
        pass

    try:
        top_menu = nuke.menu("Nuke")
        ai_menu = top_menu.addMenu("AI Copilot")
        ai_menu.addCommand("打开 Nuke AI Copilot", show_copilot_panel, "alt+shift+a")
    except Exception:
        pass

    return True
