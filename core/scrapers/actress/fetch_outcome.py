"""Per-thread fetch outcomes and aggregation of text source status."""

from threading import local

_slot = local()
_SOURCES = ("wiki", "xcity", "graphis", "avbase")
_KIND_OUT = {
    "not_found": "not_found",
    "unreachable": "unreachable",
    "timeout": "timeout",
    "unknown": "unreachable",
}


def note(kind):
    _slot.kind = kind


def run(fn, *args):
    _slot.kind = None
    result = fn(*args)
    return result, "ok" if result else (_slot.kind or "unknown")


def summarize_sources(status):
    if not status:
        return None
    if "ok" in status.values():
        return None
    return {name: _KIND_OUT.get(status.get(name), "unreachable") for name in _SOURCES}


def should_cache(status):
    vals = list((status or {}).values())
    if "ok" in vals:
        return True
    return not any(v in ("timeout", "unreachable", "unknown") for v in vals)
