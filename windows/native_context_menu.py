"""Filter native desktop context menus without changing page navigation."""

import importlib
import sys

from core.logger import get_logger

logger = get_logger("native_context_menu")


def decide(is_editable: bool, has_selection: bool) -> tuple[str, ...]:
    if is_editable:
        return ("copy", "paste", "selectAll")
    return ("copy",) if has_selection else ()


def _suppress(args):
    try:
        args.Handled = True
    except Exception:
        logger.warning("Failed to suppress native context menu", exc_info=True)
        try:
            items = args.MenuItems
            for index in range(items.Count - 1, -1, -1):
                items.RemoveAt(index)
        except Exception:
            logger.warning("Failed to clear native context menu", exc_info=True)


def _on_context_menu(sender, args):
    try:
        target = args.ContextMenuTarget
        keep = decide(target.IsEditable, target.HasSelection)
        items = args.MenuItems
        for index in range(items.Count - 1, -1, -1):
            if items[index].Name not in keep:
                items.RemoveAt(index)
        if items.Count == 0:
            _suppress(args)
    except Exception:
        logger.warning("Failed to filter native context menu", exc_info=True)
        _suppress(args)


def _wrap_ready(original):
    def on_webview_ready(self, sender, args):
        original(self, sender, args)
        try:
            if args.IsSuccess:
                core = sender.CoreWebView2
                core.ContextMenuRequested += _on_context_menu
                core.Settings.AreDefaultContextMenusEnabled = True
        except Exception:
            logger.warning("Failed to install native context menu handler", exc_info=True)
    return on_webview_ready


def install() -> bool:
    try:
        if sys.platform == "win32":
            edge = importlib.import_module("webview.platforms.edgechromium")
            cls = edge.EdgeChrome
            original = cls.on_webview_ready
            if not callable(original):
                raise TypeError("on_webview_ready is not callable")
            cls.on_webview_ready = _wrap_ready(original)
            return True
        if sys.platform == "darwin":
            from windows import context_menu_mac
            return bool(context_menu_mac.install())
        return False
    except Exception:
        logger.warning("Failed to install native context menu", exc_info=True)
        return False
