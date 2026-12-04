/**
 * modal-scroll-lock.js — 全站對話框捲動鎖（213a-T1 / CD-2）
 *
 * 監聽 `.modal` 的 class／open 變化，把「頁面上是否有開著的 modal」寫成
 * `<html class="modal-scroll-lock">`。CSS 變數由 fluent-materials.css 的
 * `:root.modal-scroll-lock` 提供；daisyUI 的 rootscrolllock／rootscrollgutter
 * 仍消費那些變數。不碰 Alpine、不改模板開關函式。
 */
function pageHasOpenModal() {
  return !!document.querySelector('.modal.modal-open, .modal[open]');
}

function syncModalScrollLock() {
  document.documentElement.classList.toggle('modal-scroll-lock', pageHasOpenModal());
}

function isModalRelated(target) {
  return target instanceof Element && target.classList.contains('modal');
}

function startModalScrollLock() {
  syncModalScrollLock(); // I-1：載入當下已開著也要立刻鎖
  const obs = new MutationObserver((records) => {
    if (records.some((r) => isModalRelated(r.target))) {
      syncModalScrollLock();
    }
  });
  obs.observe(document.documentElement, {
    subtree: true,
    attributes: true,
    attributeFilter: ['class', 'open'],
  });
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startModalScrollLock, { once: true });
  } else {
    startModalScrollLock();
  }
}
