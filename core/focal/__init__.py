"""core.focal — face-aware focal-point detection (TASK-98a-T1, T3, T5).

Public surface:
    detect_focal(fs_path, ratio, work_width) -> (x_ratio, y_ratio) | None
    crop_image_position(img, ratio, pos) -> PIL.Image
    requires_face_detection(number, maker="") -> bool
    gate_verdict(number, maker="") -> (bool, str)
    format_focal(focal) -> str
    parse_focal(s) -> (x_ratio, y_ratio) | None
    submit_focal(kind, id, fs_path, ratio, commit) -> None
    （延後載入：取用公開名稱時才載入對應子模組）
"""
# PEP 562 延後載入：__all__ 名稱由下方 __getattr__ 執行期提供
# ruff: noqa: F822
__all__ = [
    "WORK_WIDTH",
    "crop_image_position",
    "detect_focal",
    "requires_face_detection",
    "gate_verdict",
    "format_focal",
    "parse_focal",
    "submit_focal",
]


def __getattr__(name):
    if name in ("WORK_WIDTH", "crop_image_position", "detect_focal",
                "format_focal", "parse_focal"):
        from . import detector
        value = getattr(detector, name)
        globals()[name] = value
        return value
    if name in ("requires_face_detection", "gate_verdict"):
        from . import gate
        value = getattr(gate, name)
        globals()[name] = value
        return value
    if name == "submit_focal":
        from . import worker
        value = worker.submit_focal
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
