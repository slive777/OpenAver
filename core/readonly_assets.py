"""Write readonly output assets using the selected filename base.

Existing samples are replaced only when new samples are supplied.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Callable, Optional

from core import readonly_paths
from core.config import STEM_IMAGE_MODES, normalize_external_manager
from core.cover_attributes import effective_tags
from core.cover_signature import read_cover_signature
from core.cover_layout import (
    nfo_image_flag,
    resolve_cover_target,
    same_target_verdict,
)
from core.logger import get_logger
from core.nfo_stat import NFO_MTIME_REFRESH, nfo_mtime_or_none
from core.organizer import crop_to_poster, download_image, generate_jellyfin_images, generate_nfo, have_image
from core.path_utils import to_file_uri
from core.user_tags_write import hold_nfo_write

logger = get_logger(__name__)

def _clean_stale_extrafanart(movie_dir: str) -> None:
    """Remove previous generated samples before replacing them."""
    ef_dir = Path(movie_dir) / 'extrafanart'
    if not ef_dir.is_dir():
        return
    for f in ef_dir.glob('fanart*.jpg'):
        try:
            f.unlink(missing_ok=True)
        except OSError:
            logger.warning("[readonly_producer] stale extrafanart 清除失敗（略過）: %s", f)


def _apply_path_mapping(source_fs_path: str, mappings: dict) -> str:
    """Rewrite a source FS-path prefix to the playback-side namespace.

    strm files are consumed by an external media server (Emby/Jellyfin/Kodi) that
    may see the same physical storage under a DIFFERENT mount path than OpenAver's
    host (e.g. OpenAver on Windows sees ``Z:\\115\\x.mp4`` while the media server
    on the NAS sees ``/volume1/movie/x.mp4``). mappings maps ``local_prefix ->
    remote_prefix``; the matched prefix is swapped and the remainder appended.

    Matching is done in ``file:///`` URI space: both source and each local_prefix
    are converged via ``to_file_uri`` (host-independent, never raises, no
    percent-encoding in this codebase). This fixes two Codex findings:

    - P1 (cross-namespace silent miss): a Windows-display prefix ``C:\\115`` in
      config now matches a WSL-native source ``/mnt/c/115/x.mp4`` (both converge
      to ``file:///C:/115``). Raw-string compare would have silently missed and
      emitted the un-mapped source path.
    - P2 (trailing separator): a local_prefix with a trailing separator
      (``/mnt/z/115/``) no longer misses — the URI form is rstrip'd of ``/``.

    A rule matches when the source URI equals the (trailing-slash-stripped) local
    URI OR the char immediately after it is ``/`` (URIs always use forward-slash,
    so no OS branch). This stops ``file:///Z:/1150/a`` from wrongly matching a
    ``file:///Z:/115`` rule. When several rules match, the LONGEST local URI wins
    (deterministic, independent of dict insertion order). Empty mappings or no
    match returns source_fs_path unchanged (v1 backward compat).

    CD-90a-6: only source/local_prefix are converged (for MATCHING). The remote
    result is written VERBATIM and is NEVER normalized — it is a foreign playback
    namespace (a bare Unix ``/volume1/...`` fed to to_windows_path on a Windows
    host raises). We only rstrip trailing separators off remote_prefix for join
    hygiene; the appended remainder is taken from the URI (always forward-slash).
    """
    if not mappings:
        return source_fs_path
    su = to_file_uri(source_fs_path)  # converge source → file:/// URI (host-independent, no raise)
    matched = []
    for local_prefix, remote_prefix in mappings.items():
        # remote 空的半填規則 skip（PR #93 P2 縱深防禦）：remote='' 會讓下方
        # `remote.rstrip() + su[len(lu):]` 把 local 前綴剝掉只剩後綴（如 /movie.mp4）、
        # 破壞 strm 內容。前端已過濾不存半填規則，此處防手改 config.json。只擋空字串；
        # 非字串 remote 仍照舊流到 rstrip 拋 TypeError → _write_strm best-effort 接（契約不變）。
        if isinstance(remote_prefix, str) and not remote_prefix.strip():
            continue
        lu = to_file_uri(local_prefix).rstrip('/')  # converge + strip trailing sep (P2); URI is always '/'
        if su == lu or (su.startswith(lu) and su[len(lu):len(lu) + 1] == '/'):
            matched.append((lu, remote_prefix))
    if not matched:
        return source_fs_path
    lu, remote_prefix = max(matched, key=lambda kv: len(kv[0]))
    # path-contract-ok: remote 為播放端命名空間、verbatim 寫入不 normalize；僅去尾分隔符做
    # join 衛生（remainder 由 URI 取、恆前導 '/'）。source/local 收斂到 file:/// URI 供比對修
    # Codex P1（跨命名空間 C:\ ↔ /mnt/c/ 靜默失效）+ P2（尾分隔符）。
    return remote_prefix.rstrip('/\\') + su[len(lu):]


def _write_strm(base_stem: str, source_fs_path: str, config: dict, strm_mappings: dict = None) -> bool:
    """Write a single-line ``<base_stem>.strm`` pointing at the source video (best-effort).

    When ``source_fs_path`` itself is a ``.strm`` file (case-insensitive), its
    raw bytes are read into memory and copied verbatim to ``<base_stem>.strm``
    without applying any path mappings.

    Content = _apply_path_mapping(source_fs_path, mappings) written as one UTF-8
    line, no BOM. The REMOTE side is written verbatim / never normalized; matching
    converges source+local_prefix to file:/// URI space (see _apply_path_mapping /
    CD-90a-6).

    config is the scraper section (produce_source passes scraper_cfg at call site);
    the mapping table defaults to a SAME-LEVEL read — ``config.get('strm_path_mappings', {})``,
    NOT via a nested ``config.get('scraper', ...)`` (that would always yield {} and
    silently disable mappings). This mirrors line ~580's same-level
    ``config.get('external_manager', 'off')`` read.

    strm_mappings (PR #93 五審四次 P2, option C): when provided (not None), it OVERRIDES
    ``config['strm_path_mappings']`` — produce_source passes a FRESH per-file read so the
    generate path uses the current mapping, not the run-start frozen snapshot. This closes
    the disconnect-tail residual: the SSE watcher clears the generate token the instant it
    detects a disconnect, but the producer thread only checks should_abort at each per-file
    checkpoint, so it can finish ONE more file's _write_strm after the token is gone → in that
    window another tab's settings save could land a new mapping (the strm-mapping gate no
    longer sees an in-flight generate) and that last file would otherwise write with the STALE
    frozen mapping and never self-heal. A fresh read makes even that last file use the current
    mapping. None preserves the legacy read (rewrite_strm + unit tests pass config verbatim).

    Best-effort (spec-90 §90a.2.2): strm is an EXTRA product for external media
    servers, not an OpenAver-required asset. A write failure logs a warning and
    returns False — it never raises, never marks the whole movie failed (unlike
    NFO, which is OpenAver's own required metadata). Returns True on success.
    """
    strm_fs = base_stem + '.strm'
    try:
        if source_fs_path.lower().endswith('.strm'):
            payload = Path(source_fs_path).read_bytes()
            Path(strm_fs).write_bytes(payload)
            return True
        # mapping + write both inside try: raw config is NOT model_validated on the
        # read path (_load_config_unlocked returns raw dict), so a hand-edited
        # config.json with non-str mapping values could make _apply_path_mapping
        # TypeError. best-effort's promise (§90a.2.2: strm never fails the movie)
        # must hold even then — catch broadly, warn, return False. Any masked bug
        # still surfaces via the warning log.
        mappings = strm_mappings if strm_mappings is not None else config.get('strm_path_mappings', {})
        mapped = _apply_path_mapping(source_fs_path, mappings)
        with open(strm_fs, 'w', encoding='utf-8') as f:
            f.write(mapped)
        return True
    except Exception as e:  # noqa: BLE001 — best-effort auxiliary artifact, must never propagate
        logger.warning("[readonly_producer] strm 寫入失敗（略過，best-effort）: %s (%s)", strm_fs, e)
        return False


# ---------------------------------------------------------------------------
# T-3: write off-flavor assets + DB upsert (plan §5.2 / §6)
# ---------------------------------------------------------------------------

def _copy_curator_sidecar(src: str, dst: str, slot: str) -> Optional[bool]:
    """Curator ``-poster``/``-fanart`` sidecar → the matching output slot,
    VERBATIM. The single preflight-owning choke point for that copy — both
    slots in ``_write_media_images`` go through here, neither calls
    ``shutil.copy2`` on a sidecar itself.

    Tri-state return (there are genuinely three outcomes, and collapsing any
    two of them is what produced the bug below):

    | 回傳 | 意思 | 呼叫端 |
    |---|---|---|
    | ``True``  | ``dst`` 現在持有 curator 原檔的內容 | 記 has_*=True，**不 generate** |
    | ``False`` | 同一檔但無法確認（未知 ``OSError``）| 記 has_*=False，**不 generate**（fail-closed）|
    | ``None``  | 沒複製成功、也沒有 curator 原檔會被蓋掉 | **落回 generate 分支** |

    Codex PR#125 round-2 P1 (2026-08-05) — why the preflight is here at all:
    when the readonly source's output root resolves back onto the source movie
    directory AND the basename lands on the source stem, ``src`` and ``dst``
    are the SAME file (the curator's own sidecar IS the output slot). The old
    code copied first and asked later: ``shutil.copy2`` raised
    ``SameFileError``, the broad ``except`` swallowed it into "copy failed",
    and the slot fell through to the generate branch — whose own
    ``same_target_verdict`` preflight compares ``cover_fs`` vs ``dst``, a
    DIFFERENT pair that is legitimately "not the same file". So
    ``crop_to_poster(cover_fs, poster_path)`` cropped the machine cover
    straight over the curator's hand-picked portrait poster (reproduced:
    379×538 blue → a crop of the 800×538 red cover, md5 changed). OpenAver's
    own UI cannot show this — ``find_cover_image``'s L1.5 prefers ``-fanart``
    — so the damage lands entirely on the Jellyfin/Emby/Kodi side, i.e. the
    exact surface AC5's curator boundary ("**逐位元組保留 curator 原檔**") and
    prd.md 技術決策 #6 ("衍生產物不回寫原檔") exist to protect. It is also a
    REGRESSION of this branch, not a pre-existing bug: before ``_write_cover_copy``
    learned the same-target case (commit 2338c62d/a552f674) the cover step
    itself returned ``has_cover=False`` here and ``_write_media_images`` was
    never reached.

    Why the sidecar copy needs the preflight and not just a ``SameFileError``
    catch: ``shutil.copyfile``'s internal ``_samefile`` swallows ``OSError``
    and returns ``False``, so on a filesystem where ``os.path.samefile`` raises
    (permission denied / some network shares — the case ``same_target_verdict``
    was built for) ``copy2`` proceeds to open the destination ``'wb'`` and
    truncates the very file it is reading from. That is the identical
    corruption CD-112-8 already fenced off at the six ``cover → dst`` write
    sites; the sidecar copies are ``sidecar → dst`` and were therefore
    invisible to that inventory's own ``copy2(cover, *)`` grep (see
    ``core.cover_layout``'s 交棒清單, rows ⑨/⑩).

    ``is_same and certain`` still re-confirms ``dst`` on disk for the same
    reason ``_write_cover_copy`` does (Codex PR#125 round-1 P2): the
    ``src == dst`` cell of ``same_target_verdict`` answers by string comparison
    with zero I/O, and ``src`` here comes from ``resolve_ingest_plan``'s
    ``.exists()`` several I/O hops away. A sidecar that vanished in between is
    NOT a passthrough to report as success — but there is also no curator file
    left to clobber, so that case returns ``None`` (regenerate) rather than
    ``False``.
    """
    is_same, certain = same_target_verdict(src, dst)
    if is_same:
        if not certain:
            logger.warning(
                f"[!] ingest {slot} 無法確認是否為同一檔（fail-closed，不覆寫、不宣稱成功）: {dst}"
            )
            return False
        # 同一檔＝curator 原檔已經就在輸出位置上，本身就是 verbatim passthrough。
        return True if os.path.exists(dst) else None
    try:
        shutil.copy2(src, dst)
        return True
    except shutil.SameFileError:
        # preflight 之後、copy 之前才變成同一檔（別名 race）的 backstop；必須排在
        # 下面的寬 except 之前（SameFileError 是 OSError 子類）。
        return True
    except Exception as e:  # noqa: BLE001 — mirror the generate path's broad catch; any copy failure falls through to generate
        logger.warning(f"[!] ingest {slot} 原樣複製失敗，改由封面重建: {e}")
        return None


def _write_media_images(
    cover_fs: str, base_stem: str, meta: dict, source_media: Optional[dict], only_missing: bool = False
) -> tuple[bool, bool]:
    """Write ``-poster``/``-fanart`` images for one movie. Returns
    ``(has_poster, has_fanart)``.

    ``source_media is None`` (scrape/rescrape, or ingest with no detected
    curator sidecars): delegates to ``generate_jellyfin_images`` EXACTLY as
    before this fix — the ONE source of truth for the "generate from cover"
    path (fanart = copy2(cover); poster = crop_to_poster(cover)) — byte-
    identical for every caller that doesn't carry a 3rd cover_strategy
    element (CD scrape/rescrape byte-identity guarantee).

    ``source_media`` is a dict (ingest, curator sidecars detected — see
    ``resolve_ingest_plan``'s cover-axis docstring): each slot is handled
    independently.
      - A detected sidecar (``source_media['poster']`` / ``['fanart']`` not
        None) is copied VERBATIM via ``_copy_curator_sidecar`` (preflight +
        ``shutil.copy2``) — byte-identical to the source, no crop/focal. An
        ``OSError`` (source vanished mid-run) falls back to the SAME generate
        step the slot would have used had no sidecar been detected at all.
        When the sidecar IS the output slot (collocated curator library — see
        ``_copy_curator_sidecar``'s Codex round-2 P1 note) the copy is a no-op
        that reports success: it must NOT fall through to generate, because
        the generate branch's own preflight compares ``cover_fs`` vs the slot
        — a different pair — and would crop the cover over the curator's file.
      - A missing slot (``None``) always falls back to that generate step —
        this is the pre-fix behaviour for that slot, unchanged.

    ``only_missing``: a slot that already has an image in any supported format
    is left alone and counts as present.
    """
    number = meta['number']
    maker = meta.get('maker', '')

    if source_media is None:
        keep = {'only_missing': True} if only_missing else {}
        imgs = generate_jellyfin_images(cover_fs, base_stem, number=number, maker=maker, **keep)
        return imgs.get('poster', False), imgs.get('fanart', False)

    fanart_path = base_stem + '-fanart.jpg'
    poster_path = base_stem + '-poster.jpg'

    # fanart: verbatim copy of curator sidecar, else generate (copy2 of cover
    # — matches generate_jellyfin_images's own fanart step byte-for-byte).
    src_fanart = source_media.get('fanart')
    if only_missing and have_image(base_stem + '-fanart'):
        has_fanart = True
    else:
        has_fanart = _copy_curator_sidecar(src_fanart, fanart_path, 'fanart') if src_fanart else None
    if has_fanart is None:
        is_same, certain = same_target_verdict(cover_fs, fanart_path)
        if is_same:
            has_fanart = certain
        else:
            try:
                shutil.copy2(cover_fs, fanart_path)
                has_fanart = True
            except shutil.SameFileError:
                has_fanart = True
            except Exception as e:
                logger.warning(f"[!] generate_jellyfin_images fanart 複製失敗: {e}")
                has_fanart = False

    # poster: verbatim copy of curator sidecar, else generate (crop_to_poster
    # of cover — matches generate_jellyfin_images's own poster step).
    src_poster = source_media.get('poster')
    if only_missing and have_image(base_stem + '-poster'):
        has_poster = True
    else:
        has_poster = _copy_curator_sidecar(src_poster, poster_path, 'poster') if src_poster else None
    if has_poster is None:
        is_same, certain = same_target_verdict(cover_fs, poster_path)
        if is_same:
            has_poster = certain
        else:
            has_poster = crop_to_poster(cover_fs, poster_path, number=number, maker=maker)

    return has_poster, has_fanart


def _write_cover_copy(src: str, dst: str) -> bool:
    """``cover_strategy == ('copy', src)`` cover write. Returns whether ``dst``
    now holds a valid cover.

    Pre-existing bug found by red-team during 112b pre-merge (2026-08-04):
    when the readonly source's output root sits inside the source tree AND
    ``movie_dir``/``base`` land back on the source directory/stem, ``src``
    and ``dst`` (``resolve_cover_target``'s canonical position) can be the
    SAME file. This was already reachable pre-112; CD-112-7 (curator
    ``-fanart`` promoted to cover source when no same-stem cover exists)
    opened a second path into it. Bare ``shutil.copyfile`` raises
    ``SameFileError`` (an ``OSError`` subclass) in that case, which the old
    bare ``except OSError:`` swallowed into ``has_cover=False`` — skipping
    ALL of poster/fanart generation and writing an empty DB ``cover_path``
    even though the cover is sitting right there on disk, intact (violates
    AC5b). Same ``same_target_verdict`` preflight shape as
    ``generate_jellyfin_images`` (CD-112b-1): ``certain`` — not a bare
    ``True`` — drives the return value (CD-112-8 safety/honesty split);
    ``SameFileError`` is a race backstop for "still-distinct-at-preflight,
    same-by-copy-time" and MUST stay ahead of ``except OSError`` since it
    subclasses it.

    Codex PR#125 P2 (2026-08-05): the ``is_same`` branch additionally requires
    ``dst`` to still be on disk. ``same_target_verdict``'s ``src == dst`` cell
    answers by string comparison alone with zero I/O — it is the ONE cell of the
    five that can return ``(True, True)`` for a path that does not exist (its own
    docstring names this residual and says it "**必須重新評估**" once T3 makes
    string equality the readonly hot path — this is that re-evaluation). The
    other six ``same_target_verdict`` call sites re-confirm ``dst`` a few lines
    earlier; this one does not — ``src`` comes from ``cover_strategy[1]``, whose
    ``.exists()`` check happened back in ``resolve_ingest_plan`` several I/O hops
    away, so an external delete in between lands here as a **false success**:
    ``has_cover=True`` → poster/fanart "generated" → NFO writes dangling
    ``<thumb>``/``<fanart>`` and the DB records a cover that is not there
    (AC5b/AC7 violation). Reported false success is the categorically worse
    outcome under CD-112-8, so this call site pays one ``os.path.exists``.
    The check is deliberately HERE and not inside ``same_target_verdict``:
    ``os.path.exists`` also returns False on permission errors, which would flip
    a legitimately-True verdict for the other six call sites (that argument is
    verbatim in ``cover_layout.same_target_verdict``'s residual note). It is a
    no-op for the ``samefile``-alias cell, which already proved both paths stat.
    """
    is_same, certain = same_target_verdict(src, dst)
    if is_same:
        return certain and os.path.exists(dst)
    if os.path.exists(dst):
        # Collision policy (Codex PR#125 round-3 P1, 2026-08-05): ``dst`` already
        # holds a cover, so NEVER overwrite it — report the existing file as the
        # cover and write nothing.
        #
        # Why this is required, not merely nice: in a collocated layout (output
        # root resolving back onto the source movie directory) a curator library
        # carrying BOTH ``{stem}.jpg`` and ``{stem}-fanart.jpg`` makes the two
        # halves of the flip disagree. ``find_cover_image``'s L1 picks the plain
        # same-stem cover, so CD-112-7 promotes the curator ``-fanart`` to the
        # copy SOURCE; meanwhile ``resolve_cover_target``'s step ① sees that same
        # ``{stem}.jpg`` already on disk and returns it as the TARGET. Result:
        # ``copyfile(curator -fanart → curator {stem}.jpg)`` permanently destroys
        # the second curator original (reproduced: 800×538 red → 1200×675 blue,
        # md5 becomes the fanart's). That is a straight breach of prd.md 技術決策
        # #6 承重牆「衍生產物不回寫原檔」, and it is a REGRESSION of this branch —
        # ``curator_cover_source`` (the promotion) landed in c4bb5508/T3; before
        # it, source and target were the same file and the copy was a no-op.
        #
        # Blast radius is confined to ingest: ``('copy', …)`` has exactly ONE
        # producer (the ingest branch of ``resolve_ingest_plan``), whose contract
        # is local-first / reuse-first — "有 .nfo／封面就地 ingest 零網路". A
        # deliberate overwrite still has its escape hatch: the gear re-scrape
        # emits ``('download', url)``, which goes through ``download_image`` and
        # never reaches this function.
        #
        # ``resolve_cover_target`` only ever returns an ALREADY-EXISTING path via
        # its steps ① / ② — i.e. exactly "a cover is already sitting at a
        # canonical position". Reusing it is the same 沿用 semantics those two
        # steps encode; overwriting it would contradict them.
        return True
    try:
        shutil.copyfile(src, dst)
        return True
    except shutil.SameFileError:
        return True
    except OSError:
        return False


def _reraise_nfo_stat_error(e: OSError) -> None:
    """S6's on_error callback (CD-113b-5, 不得變體): the `.nfo` just written by
    this same call must exist — a stat failure here means a real filesystem
    problem, not "no NFO". Re-raise so it propagates exactly like the
    unguarded `os.stat()` call it replaces (whole produce fails loudly,
    never gets silently recorded as nfo_mtime=0). Deliberately NOT shared
    with `core.database.migrate._reraise_stat_error` — same shape, different
    module, different caller intent (plan-113b CD-113b-5 / Opus 裁決 1).
    """
    raise e


def _download_sample(url: str, dest: str, previews: list, idx: int) -> bool:
    """逐張取劇照：原址優先，該格有代理才退代理（CD-126-3）。

    **用 index 取值，不用裸 `zip()`**——zip 在長度不等時會靜默截斷，等於少下載幾張圖；
    長度不等的正確語意是「那幾格沒有代理」，不是「少下載」。
    preview 為空時**連 kwarg 都不傳**（AC-5：非 metatube 來源逐字元相同）。
    """
    fallback = previews[idx] if idx < len(previews) else ''
    if fallback:
        return download_image(url, dest, fallback_url=fallback)
    return download_image(url, dest)


def _write_cover_set(cover_strategy, base_stem, meta, external_manager, only_missing: bool = False) -> tuple[str, bool, bool, bool, bool]:
    # 1) Cover: 3-state strategy (CD-104-2) — see docstring above.
    cover_fs = resolve_cover_target(base_stem, external_manager)
    strategy_kind = cover_strategy[0]
    # only_missing：同名或 -fanart 已有任一格式的圖就沿用它（順序同 resolve_cover_target）
    existing = (have_image(base_stem) or have_image(base_stem + '-fanart')) if only_missing else None
    if existing:
        cover_fs, has_cover = existing, True
    sig_before = read_cover_signature(cover_fs)  # 前後不同＝這次真的寫了封面
    if existing:
        pass
    elif strategy_kind == 'copy':
        has_cover = _write_cover_copy(cover_strategy[1], cover_fs)
    elif strategy_kind == 'none':
        has_cover = False
    else:  # 'download' — byte-identical to the pre-T1 unconditional branch (C6)
        remote_url = cover_strategy[1]
        # CD-126-9：fallback 從 `meta` 取，**不動 cover_strategy tuple 的形狀**——
        # `cover_strategy[2]` 在 'copy' 種類下已經是 raw_source_media，同一個索引在不同
        # kind 下代表不同東西，那正是本 branch 要消滅的形狀。
        #
        # ⚠️ 隱含耦合（Stage 2 review P3-5）：primary 來自 `cover_strategy[1]`、fallback
        # 來自 `meta['preview_cover_url']`，**兩個值住在不同容器**。今天成立是因為
        # `('download', ...)` 只在 `resolve_ingest_plan()` 的兩處產生，兩處都是
        # `('download', meta['cover'])`。若日後有人讓 'download' 的網址不再等於
        # `meta['cover']`（例如改吃 NFO 的 <thumb>），直連失敗時會拿**另一張圖**的
        # 代理網址存成封面——使用者拿到錯的封面且看不出來。下面的 assert 是那條的絆線。
        # 不加 runtime assert：它會在唯讀產出跑到一半時崩掉，而這條耦合的破裂後果
        # （封面錯一張）比崩掉輕。真正的防線是「動 resolve_ingest_plan 的人讀到這段」。
        preview_cover = meta.get('preview_cover_url') or ''
        has_cover = bool(remote_url) and (
            download_image(remote_url, cover_fs, fallback_url=preview_cover)
            if preview_cover
            else download_image(remote_url, cover_fs)
        )

    cover_new = read_cover_signature(cover_fs) != sig_before

    # 2) poster/fanart — media-server flavours only (CD-111-2 fail-closed whitelist); off produces none, matching non-readonly parity.
    if has_cover and external_manager in STEM_IMAGE_MODES:
        raw_source_media = (
            cover_strategy[2]
            if strategy_kind == 'copy' and len(cover_strategy) > 2
            else None
        )
        # An ingest source with neither a -poster nor a -fanart sidecar detected
        # (both slots None) is treated identically to "no 3rd element at all" —
        # falls through to the single generate_jellyfin_images source of truth
        # below, keeping that path (and every test that mocks
        # generate_jellyfin_images directly, e.g. TestIngestFourMatrix) byte-
        # /call-identical to before this fix.
        source_media = (
            raw_source_media
            if raw_source_media and (raw_source_media.get('poster') or raw_source_media.get('fanart'))
            else None
        )
        has_poster, has_fanart = _write_media_images(cover_fs, base_stem, meta, source_media, only_missing)
    else:
        has_poster = has_fanart = False

    return cover_fs, has_cover, has_poster, has_fanart, cover_new


def _write_movie_assets(
    movie_dir: str,
    meta: dict,
    format_data: dict,
    source_fs_path: str,
    config: dict,
    cover_strategy,
    assets_mode: str = 'full',
    base: Optional[str] = None,
    strm_mappings_getter=None,
    user_tags: Optional[list[str]] = None,
    only_missing: bool = False,
    user_tags_getter: Optional[Callable[[str], list]] = None,
) -> dict:
    """Write the selected NFO, images, and stream file into the output directory.

    Full mode uses the supplied base, or the naming format for a new set.
    ``only_missing``: images already in the output directory are kept as they are.
    Samples-only mode writes only extrafanart. Cover writes precede NFO writes.
    ``user_tags_getter(nfo_path)``, when given, supplies the NFO's user tags under the
    NFO write lock and takes precedence over ``user_tags``.
    """
    os.makedirs(movie_dir, exist_ok=True)

    if assets_mode == 'samples_only':
        ef_dir = Path(movie_dir) / 'extrafanart'
        os.makedirs(ef_dir, exist_ok=True)
        sample_fs: list = []
        previews = meta.get('preview_sample_images') or []
        for i, url in enumerate(meta.get('sample_images', []), 1):
            dest = str(ef_dir / f'fanart{i}.jpg')
            if _download_sample(url, dest, previews, i - 1):
                sample_fs.append(dest)
        return {'sample_fs': sample_fs}

    if base is None:
        base = readonly_paths._build_basename(format_data, source_fs_path, config)
    base_stem = str(Path(movie_dir) / base)

    external_manager = normalize_external_manager(config.get('external_manager', 'off'))
    cover_fs, has_cover, has_poster, has_fanart, cover_new = _write_cover_set(
        cover_strategy, base_stem, meta, external_manager, only_missing
    )

    # Replace samples only when this run supplies new ones.
    if meta.get('sample_images'):
        _clean_stale_extrafanart(movie_dir)
    sample_fs: list = []
    if config.get('download_sample_images'):
        ef_dir = Path(movie_dir) / 'extrafanart'
        os.makedirs(ef_dir, exist_ok=True)
        previews = meta.get('preview_sample_images') or []
        for i, url in enumerate(meta.get('sample_images', []), 1):
            dest = str(ef_dir / f'fanart{i}.jpg')
            if _download_sample(url, dest, previews, i - 1):
                sample_fs.append(dest)

    # 4) NFO — title/fields use full meta (not truncated format_data).
    # NFO is a REQUIRED off-complete output: a write failure must NOT be silently
    # treated as success (generate_nfo swallows its own I/O error and returns False).
    # Raise so produce_source counts the item as failed and skips _upsert_db — DB never
    # claims a movie was generated when the NFO is missing ("每片成功生成後寫一筆").
    # Cover/poster/fanart stay best-effort: a missing cover is acceptable per C6
    # (cold title with no image) and self-heals on the next incremental run.
    # Always written (P1 revert, round-3 review 2026-07-21) — see the
    # write_nfo paragraph in this function's docstring for why a skip-NFO
    # gate is never reintroduced here.
    meta['tags'] = effective_tags(os.path.basename(source_fs_path), meta.get('tags', []))
    nfo_fs = base_stem + '.nfo'
    with hold_nfo_write():  # 重讀標籤與寫 NFO 同一把鎖
        nfo_ok = generate_nfo(
            number=meta['number'],
            title=meta['title'],
            original_title=meta.get('original_title', ''),
            actors=meta.get('actors', []),
            tags=meta.get('tags', []),
            date=meta.get('date', ''),
            maker=meta.get('maker', ''),
            url=meta.get('url', ''),
            output_path=nfo_fs,
            # only_missing 時 has_* 可能是別種格式的舊圖；NFO 寫的是 .jpg，只認磁碟上的 .jpg
            has_poster=nfo_image_flag(base_stem, '-poster', has_poster and not only_missing),
            has_fanart=nfo_image_flag(base_stem, '-fanart', has_fanart and not only_missing),
            director=meta.get('director', ''),
            duration=meta.get('duration'),
            series=meta.get('series', ''),
            label=meta.get('label', ''),
            summary=meta.get('_summary', ''), original_summary=meta.get('_original_summary', ''), rating=meta.get('_rating'),
            external_manager=external_manager,
            strict=True,
            user_tags=user_tags_getter(nfo_fs) if user_tags_getter else (user_tags or []),
            nfo_title_format=config.get('nfo_title_format', '[{num}]{title}'),
        )
    if not nfo_ok:
        raise RuntimeError(f"NFO write failed: {nfo_fs}")
    from core.actor_avatars import on_nfo_written
    on_nfo_written(nfo_fs, config)
    # CD-104-4 (TASK-104-T1): real write mtime, not a hardcoded 0.0 — nfo_ok is
    # True here so the file is guaranteed to exist (generate_nfo already raised
    # above otherwise). MUTATION LOCK: replacing this stat with a hardcoded 0.0
    # is caught by test_readonly_producer.py::TestUpsertDbAssetsMode's
    # nfo_mtime-positive test (see that file for the mutation-lock comment).
    _NFO_MTIME_POLICY = NFO_MTIME_REFRESH
    nfo_mtime = nfo_mtime_or_none(Path(nfo_fs), on_error=_reraise_nfo_stat_error)

    # Media-server streams use mappings read at the time of the write.
    if external_manager in STEM_IMAGE_MODES:
        _write_strm(
            base_stem, source_fs_path, config,
            strm_mappings=(strm_mappings_getter() if strm_mappings_getter is not None else None),
        )

    return {'cover_fs': cover_fs if has_cover else '', 'cover_new': cover_new, 'sample_fs': sample_fs, 'nfo_mtime': nfo_mtime}
