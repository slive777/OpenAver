from types import SimpleNamespace

from windows import native_context_menu as menu


class Event:
    def __init__(self, calls, fail=False):
        self.calls, self.fail, self.handlers = calls, fail, []

    def __iadd__(self, handler):
        self.calls.append("attach")
        if self.fail:
            raise RuntimeError("attach failed")
        self.handlers.append(handler)
        return self


class Settings:
    def __init__(self, calls):
        object.__setattr__(self, "calls", calls)
        object.__setattr__(self, "history", [])

    def __setattr__(self, name, value):
        if name == "AreDefaultContextMenusEnabled":
            self.history.append(value)
            self.calls.append(("set", value))
        object.__setattr__(self, name, value)


class Items:
    def __init__(self, names):
        self.items = [SimpleNamespace(Name=name) for name in names]

    @property
    def Count(self):
        return len(self.items)

    def __getitem__(self, index):
        return self.items[index]

    def RemoveAt(self, index):
        self.items.pop(index)


def setup_edge(monkeypatch, fail=False):
    calls = []
    class EdgeChrome:
        def on_webview_ready(self, sender, args):
            calls.append("original")
    original = EdgeChrome.on_webview_ready
    monkeypatch.setattr(menu.sys, "platform", "win32")
    monkeypatch.setitem(menu.sys.modules, "webview.platforms.edgechromium", SimpleNamespace(EdgeChrome=EdgeChrome))
    settings = Settings(calls)
    event = Event(calls, fail)
    core = SimpleNamespace(Settings=settings, ContextMenuRequested=event)
    return EdgeChrome, original, SimpleNamespace(CoreWebView2=core), settings, event, calls


def test_decide_does_not_keep_extra_items():
    assert menu.decide(False, False) == ()
    assert menu.decide(False, True) == ("copy",)


def test_decide_keeps_editing_and_selection_actions():
    assert menu.decide(True, False) == ("copy", "paste", "selectAll")
    assert menu.decide(True, True) == ("copy", "paste", "selectAll")
    assert menu.decide(False, True) == ("copy",)


def test_attach_failure_never_enables_default_menus(monkeypatch):
    edge, original, sender, settings, event, calls = setup_edge(monkeypatch, fail=True)
    menu.install()
    assert edge.on_webview_ready is not original
    edge().on_webview_ready(sender, SimpleNamespace(IsSuccess=True))
    assert True not in settings.history
    assert calls == ["original", "attach"]
    edge, original, sender, settings, event, calls = setup_edge(monkeypatch)
    assert menu.install()
    assert edge.on_webview_ready is not original
    edge().on_webview_ready(sender, SimpleNamespace(IsSuccess=True))
    assert calls == ["original", "attach", ("set", True)]
    assert len(event.handlers) == 1


def test_handler_exception_never_shows_default_menu(monkeypatch):
    edge, original, sender, settings, event, calls = setup_edge(monkeypatch)
    menu.install()
    assert edge.on_webview_ready is not original
    edge().on_webview_ready(sender, SimpleNamespace(IsSuccess=True))
    assert len(event.handlers) == 1
    called = []
    def boom(*args):
        called.append(True)
        raise RuntimeError("decide failed")
    monkeypatch.setattr(menu, "decide", boom)
    args = SimpleNamespace(ContextMenuTarget=SimpleNamespace(IsEditable=True, HasSelection=False),
                           MenuItems=Items(["copy", "paste", "selectAll"]), Handled=False)
    event.handlers[0](sender, args)
    assert called == [True]
    assert args.Handled is True
