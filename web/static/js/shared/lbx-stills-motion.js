/* Shared stills stage and transitions. */
(function () {
    'use strict';
    var sessions = new WeakMap();
    var SHIFT = 28;
    function skip() { return typeof gsap === 'undefined' || window.OpenAver?.prefersReducedMotion; }
    function duration() { return window.OpenAver.motion.DURATION.medium; }
    function stageOf(root) { return root?.querySelector('.lbx-stills-stage'); }
    function clear(root) {
        var stage = stageOf(root);
        if (!stage) return;
        if (typeof gsap !== 'undefined') {
            stage.querySelectorAll('*').forEach(function (node) { gsap.killTweensOf(node); });
            gsap.killTweensOf(stage);
            var rail = root.querySelector('.lbx-stills-rail');
            var selection = rail?.querySelector('.lbx-stills-sel');
            if (rail) gsap.killTweensOf(rail);
            if (selection) gsap.killTweensOf(selection);
        }
        stage.replaceChildren();
        stage.style.removeProperty('opacity');
    }
    function kill(root) {
        if (!root) return;
        sessions.get(root)?.reset();
        sessions.delete(root);
        clear(root);
    }
    function create(deps) {
        function mark(root, idx) {
            deps.afterAlpinePatch(function () {
                var rail = root?.querySelector('.lbx-stills-rail');
                var cell = rail?.querySelectorAll('.lbx-stills-cell')[idx];
                var sel = rail?.querySelector('.lbx-stills-sel');
                if (!cell || !sel) return;
                function place() {
                    if (!cell.isConnected) return;
                    var left = cell.offsetLeft;
                    var target = Math.max(0, Math.min(left - (rail.clientWidth - cell.offsetWidth) / 2, rail.scrollWidth - rail.clientWidth));
                    sel.style.width = cell.offsetWidth + 'px';
                    sel.style.height = cell.offsetHeight + 'px';
                    if (skip()) { sel.style.transform = 'translateX(' + left + 'px)'; rail.scrollLeft = target; }
                    else {
                        gsap.to(sel, { x: left, duration: duration(), ease: 'fluent' });
                        gsap.to(rail, { scrollLeft: target, duration: duration(), ease: 'fluent' });
                    }
                }
                if (!cell.offsetWidth) requestAnimationFrame(place); else place();
            });
        }
        function loader(root) {
            var existing = sessions.get(root);
            if (existing) return existing;
            var result = deps.createStillsLoader({
                load: function (src) {
                    return new Promise(function (resolve) {
                        var img = new Image();
                        img.onload = function () {
                            var decoded = img.decode ? img.decode() : Promise.resolve();
                            decoded.then(function () { resolve({ ok: true, node: img }); }, function () { resolve({ ok: false }); });
                        };
                        img.onerror = function () { resolve({ ok: false }); };
                        img.src = src;
                    });
                },
                mount: function (spec) {
                    var stage = stageOf(root);
                    if (!stage) return;
                    var layer = document.createElement('div');
                    layer.className = 'lbx-stills-layer';
                    if (spec.ok) layer.appendChild(spec.node);
                    else { layer.classList.add('lbx-stills-bad'); layer.textContent = stage.dataset.failText || ''; }
                    var old = Array.from(stage.children);
                    old.slice(0, -1).forEach(function (node) { node.remove(); });
                    var previous = old[old.length - 1];
                    if (!skip() && previous) gsap.killTweensOf(previous);
                    stage.appendChild(layer);
                    if (skip()) { if (previous) previous.remove(); return; }
                    gsap.fromTo(layer, { opacity: 0, x: spec.dir ? spec.dir * SHIFT : 0 }, {
                        opacity: 1, x: 0, duration: duration(), ease: 'fluent-decel', clearProps: 'opacity,transform',
                        onComplete: function () { if (previous) previous.remove(); },
                    });
                    if (previous) gsap.to(previous, { x: -(spec.dir || 0) * SHIFT, duration: duration(), ease: 'fluent' });
                },
            });
            sessions.set(root, result);
            return result;
        }
        return {
            enter: function (root, spec) {
                if (!root) return;
                kill(root);
                var stage = stageOf(root);
                if (!stage) return;
                var placeholder = document.createElement('div');
                placeholder.className = 'lbx-stills-layer';
                var cover = root.querySelector('.lightbox-cover > img');
                if (cover) {
                    var coverCopy = document.createElement('img');
                    coverCopy.src = cover.currentSrc || cover.src;
                    coverCopy.alt = '';
                    placeholder.appendChild(coverCopy);
                }
                stage.appendChild(placeholder);
                loader(root).request(spec.urls[spec.idx], 0);
                mark(root, spec.idx);
                if (!skip()) deps.afterAlpinePatch(function () {
                    if (!sessions.has(root)) return;
                    var cells = Array.from(root.querySelectorAll('.lbx-stills-cell')).slice(0, 14);
                    if (cells.length) gsap.fromTo(cells, { opacity: 0, y: SHIFT }, {
                        opacity: 1, y: 0, duration: duration(), stagger: 0.03,
                        ease: 'fluent-decel', clearProps: 'opacity,transform',
                    });
                });
            },
            step: function (root, spec) {
                if (!root) return;
                loader(root).request(spec.urls[spec.idx], spec.dir);
                mark(root, spec.idx);
            },
            exit: function (root) {
                if (!root) return;
                sessions.get(root)?.reset();
                sessions.delete(root);
                var stage = stageOf(root);
                var strip = root.querySelector('.lbx-stills-strip');
                var focus = document.activeElement === document.body || strip?.contains(document.activeElement);
                function finish() {
                    clear(root);
                    if (focus) root.querySelector('.lbx-sg-btn')?.focus();
                }
                if (!stage || skip()) { finish(); return; }
                gsap.killTweensOf(stage);
                gsap.to(stage, { opacity: 0, duration: duration(), ease: 'fluent', onComplete: finish });
            },
            kill: kill,
            resize: function (root, spec) { mark(root, spec.idx); },
        };
    }
    window.LbxStillsMotion = { create: create, kill: kill };
}());
