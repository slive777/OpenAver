"""Filter WebKit's native context menu in the macOS desktop shell."""

from core import client_settings
from core.i18n import FALLBACK_LOCALE, SUPPORTED_LOCALES, t
from core.logger import get_logger
from windows.native_context_menu import decide

logger = get_logger("context_menu_mac")

_IDENTIFIERS = {
    "WKMenuItemIdentifierCopy": "copy",
    "WKMenuItemIdentifierPaste": "paste",
}
_FALLBACK_TITLES = {"copy": "複製", "paste": "貼上", "selectAll": "全選"}


def _key(item):
    identifier = item.identifier()
    return _IDENTIFIERS.get(str(identifier)) if identifier is not None else None


def _flags(items):
    enabled = {_key(item) for item in items if item.isEnabled()}
    return "paste" in enabled, "copy" in enabled


def _titles():
    try:
        locale = client_settings.tray_locale()
        if locale not in SUPPORTED_LOCALES:
            locale = FALLBACK_LOCALE
        return {
            "copy": t("desktop.context_menu.copy", locale=locale),
            "paste": t("desktop.context_menu.paste", locale=locale),
            "selectAll": t("desktop.context_menu.select_all", locale=locale),
        }
    except Exception:
        logger.warning("Failed to read context menu titles", exc_info=True)
        return _FALLBACK_TITLES.copy()


def _add_select_all(menu, host, title):
    import AppKit

    item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        title, "selectAll:", ""
    )
    item.setTarget_(host)
    menu.addItem_(item)


def _hide_all(menu):
    for item in menu.itemArray():
        item.setHidden_(True)


def _schedule_cancel(menu):
    import AppKit

    timer = AppKit.NSTimer.timerWithTimeInterval_repeats_block_(
        0, False, lambda _timer: menu.cancelTracking()
    )
    loop = AppKit.NSRunLoop.currentRunLoop()
    loop.addTimer_forMode_(timer, AppKit.NSRunLoopCommonModes)
    loop.addTimer_forMode_(timer, AppKit.NSEventTrackingRunLoopMode)


def _filter_menu(host, menu):
    items = list(menu.itemArray())
    editable, selected = _flags(items)
    keep = decide(editable, selected)
    titles = _titles()
    for item in items:
        key = _key(item)
        if key in keep:
            item.setTitle_(titles[key])
        else:
            item.setHidden_(True)
    if editable:
        _add_select_all(menu, host, titles["selectAll"])
    if not any(not item.isHidden() for item in menu.itemArray()):
        _schedule_cancel(menu)


def _will_open_menu(self, menu, event):
    try:
        _filter_menu(self, menu)
    except Exception:
        logger.warning("Failed to filter Mac context menu", exc_info=True)
        try:
            _hide_all(menu)
        except Exception:
            logger.warning("Failed to hide Mac context menu", exc_info=True)
        try:
            _schedule_cancel(menu)
        except Exception:
            logger.warning("Failed to cancel Mac context menu", exc_info=True)


def install() -> bool:
    try:
        from webview.platforms.cocoa import BrowserView

        host = BrowserView.WebKitHost
        if not callable(host.willOpenMenu_withEvent_):
            raise TypeError("willOpenMenu_withEvent_ is not callable")
        host.willOpenMenu_withEvent_ = _will_open_menu
        return True
    except Exception:
        logger.warning("Failed to install Mac context menu", exc_info=True)
        return False
