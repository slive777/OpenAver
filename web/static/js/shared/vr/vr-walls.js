// TASK-224b-T9b：牆本體（底板／卡／標籤／星／hover）。
import {
    layoutWall, cardPlane, wallPose, posterUvWindow, boardGridGeometry, containScale,
} from './vr-wall-layout.js';
import { starTier, cardLabelLines } from './vr-work.js';
import { configureUiTexture } from './vr-upload.js';
import { TRAY_FILL_ALPHA } from './vr-tray.js';
import { paintLabel, paintStar } from './vr-wall-load.js';

const VR_COVER_MAX_W = 512;
const FLAT_COVER_MAX_W = 800;
const STILL_MAX_W = 800;

const BOARD_COLOR = 0x0b1016;
const CARD_BG = 0x151b24;

function planeGeo(three, cache, w, h) {
    const key = `${w.toFixed(5)}x${h.toFixed(5)}`;
    let g = cache.get(key);
    if (!g) { g = new three.PlaneGeometry(w, h); cache.set(key, g); }
    return g;
}

function basicMat(three, opts) {
    return new three.MeshBasicMaterial({
        depthTest: false, toneMapped: false, transparent: true, ...opts,
    });
}

export function createWalls({ three, scene, queue, loader, makeCanvas, measureText, t: _t }) {
    const wallRoot = new three.Group();
    wallRoot.rotation.order = 'YXZ';
    scene.add(wallRoot);

    let openName = null, hoverId = null, hoverReq = null, gen = 0;
    let cards = [], hitList = [], hoverMesh = null;
    const geoCache = new Map();
    const owned = { textures: new Set(), geos: new Set(), mats: new Set(), images: new Set() };

    function trackTex(tex) { owned.textures.add(tex); return tex; }
    function trackMat(m) { owned.mats.add(m); return m; }
    function trackGeo(g) { owned.geos.add(g); return g; }

    function release() {
        gen += 1;
        loader.bump();
        queue.clear();
        for (const img of owned.images) img?.close?.();
        owned.images.clear();
        for (const tex of owned.textures) tex.dispose();
        owned.textures.clear();
        for (const m of owned.mats) m.dispose();
        owned.mats.clear();
        for (const g of owned.geos) g.dispose();
        owned.geos.clear();
        geoCache.clear();
        while (wallRoot.children.length) wallRoot.remove(wallRoot.children[0]);
        cards = []; hitList = []; hoverMesh = null; hoverId = null; hoverReq = null;
        openName = null;
    }

    function placeRoot(anchor) {
        const pose = wallPose(anchor);
        wallRoot.position.set(pose.position.x, pose.position.y, pose.position.z);
        wallRoot.rotation.set(pose.rotation.x, pose.rotation.y, pose.rotation.z);
    }

    /** 平面內矩形 → mesh；mat 可為已 track 的 Material。 */
    function addLocal(parent, rect, mat, order, visible = true) {
        const material = mat.isMaterial ? mat : trackMat(basicMat(three, mat));
        const mesh = new three.Mesh(
            trackGeo(planeGeo(three, geoCache, rect.w, rect.h)), material,
        );
        mesh.position.set(rect.x, rect.y, 0);
        mesh.renderOrder = order;
        mesh.visible = visible;
        parent.add(mesh);
        return mesh;
    }

    function open(name, { items, anchor, kind, starColors = {}, more = (n) => '+' + n } = {}) {
        if (!Array.isArray(items) || items.length === 0) return false;
        const current = openName;
        if (current) release();
        gen += 1;
        const myGen = gen;
        openName = name;
        const layoutKind = name === 'stills' ? 'stills' : (kind === 'flat' ? 'flat' : 'vr');
        const layout = layoutWall(layoutKind, items.length);
        const sizeD = layout.distM;
        placeRoot(anchor);

        const grid = boardGridGeometry(layout.board, sizeD);
        const boardGeo = new three.BufferGeometry();
        boardGeo.setAttribute('position', new three.BufferAttribute(grid.positions, 3));
        boardGeo.setIndex(new three.BufferAttribute(grid.indices, 1));
        boardGeo.computeVertexNormals();
        const boardMesh = new three.Mesh(
            trackGeo(boardGeo),
            trackMat(basicMat(three, {
                color: BOARD_COLOR, opacity: TRAY_FILL_ALPHA, side: three.DoubleSide,
            })),
        );
        boardMesh.renderOrder = 8;
        boardMesh.visible = name !== 'stills';
        boardMesh.userData.id = 'wall';
        wallRoot.add(boardMesh);
        hitList.push({ mesh: boardMesh, id: 'wall' });

        const starMeshes = { bronze: [], silver: [], gold: [] };
        const starTex = {};
        function tierTex(tier) {
            const color = starColors?.[tier];
            if (!color) return null;
            if (starTex[tier]) return starTex[tier];
            const tex = trackTex(new three.Texture(paintStar({ makeCanvas, color })));
            configureUiTexture(tex, three, { mipmaps: false });
            starTex[tier] = tex;
            return tex;
        }

        cards = layout.cards.map((slot, i) => {
            const item = items[i];
            const id = slot.id;
            const tier = name === 'stills' ? null : starTier(item?.userRating);
            const url = name === 'stills'
                ? item
                : (layoutKind === 'flat'
                    ? (item.coverFullUrl || item.coverUrl)
                    : (item.coverUrl || item.coverFullUrl));
            const card = { id, status: 'pending', cover: null, url: typeof url === 'string' ? url : null,
                labelLines: name === 'stills' ? [] : cardLabelLines(item, more), starTier: tier };
            const plane = cardPlane(slot, sizeD);
            const group = new three.Group();
            group.rotation.order = plane.pose.order;
            group.position.set(plane.pose.position.x, plane.pose.position.y, plane.pose.position.z);
            group.rotation.set(plane.pose.rotation.x, plane.pose.rotation.y, plane.pose.rotation.z);
            wallRoot.add(group);

            const hit = addLocal(group, plane.box, { color: 0x000000, opacity: 0 }, 8.05, false);
            hit.userData.id = id;
            hitList.push({ mesh: hit, id, group });

            addLocal(group, plane.image, { color: CARD_BG, opacity: 1 }, 8.05);
            const coverMat = trackMat(basicMat(three, { color: 0xffffff, map: null, opacity: 1 }));
            const cover = addLocal(group, plane.image, coverMat, 8.1, false);
            card.cover = cover;
            const slotAspect = plane.image.w / plane.image.h;

            if (plane.label && name !== 'stills') {
                const canvas = paintLabel({
                    makeCanvas, measureText, item, more, kind: layoutKind,
                });
                const lTex = trackTex(new three.Texture(canvas));
                configureUiTexture(lTex, three, { mipmaps: false });
                const lMesh = addLocal(group, plane.label, { map: lTex, opacity: 1 }, 8.2, false);
                queue.enqueue(lTex, 'wall', () => { if (myGen === gen) lMesh.visible = true; });
            }

            if (plane.star && name !== 'stills' && tier) {
                const sTex = tierTex(tier);
                if (sTex) {
                    const sMesh = addLocal(group, plane.star, { map: sTex, opacity: 1 }, 8.3, false);
                    starMeshes[tier].push(sMesh);
                }
            }

            const uploadKind = name === 'stills' ? 'still' : 'wall';
            if (typeof url === 'string' && url) {
                loader.load(url, { maxW: name === 'stills' ? STILL_MAX_W : (layoutKind === 'flat' ? FLAT_COVER_MAX_W : VR_COVER_MAX_W) }).then((result) => {
                    if (myGen !== gen) { result?.image?.close?.(); return; }
                    if (!result.ok) { card.status = 'failed'; return; }
                    const image = result.image;
                    card.imageSize = { w: image.naturalWidth || image.width || 0, h: image.naturalHeight || image.height || 0 };
                    owned.images.add(image);
                    const tex = trackTex(new three.Texture(image));
                    configureUiTexture(tex, three, { mipmaps: name === 'stills' });
                    tex.onUpdate = () => { image?.close?.(); owned.images.delete(image); tex.onUpdate = null; };
                    const aspect = (image.naturalWidth || image.width || 1) / (image.naturalHeight || image.height || 1);
                    if (name !== 'stills' && layoutKind === 'flat') {
                        const uv = posterUvWindow('flat', aspect, item?.focal);
                        tex.repeat.set(uv.repeat.x, uv.repeat.y);
                        tex.offset.set(uv.offset.x, uv.offset.y);
                    }
                    queue.enqueue(tex, uploadKind, () => {
                        if (myGen !== gen) return;
                        coverMat.map = tex;
                        if (layoutKind !== 'flat') {
                            const s = containScale(aspect, slotAspect);
                            cover.scale.set(s.x, s.y, 1);
                        }
                        cover.visible = true;
                        card.status = 'ready';
                    });
                });
            } else {
                card.status = 'failed';
            }
            return card;
        });

        for (const tier of Object.keys(starTex)) {
            const tex = starTex[tier];
            const meshes = starMeshes[tier];
            queue.enqueue(tex, 'wall', () => {
                if (myGen !== gen) return;
                for (const m of meshes) m.visible = true;
            });
        }

        const h0 = cardPlane(layout.cards[0], sizeD);
        hoverMesh = new three.Mesh(
            trackGeo(planeGeo(three, geoCache, h0.box.w, h0.box.h)),
            trackMat(basicMat(three, { color: 0xffffff, opacity: 0.12 })),
        );
        hoverMesh.renderOrder = 8.4;
        hoverMesh.visible = false;
        wallRoot.add(hoverMesh);
        wallRoot.updateMatrixWorld(true);
        return true;
    }

    function close() {
        if (!openName) {
            gen += 1;
            loader.bump();
            queue.clear();
            return;
        }
        release();
    }

    function dispose() {
        close();
        scene.remove(wallRoot);
    }

    function relayout(anchor) {
        if (!openName || !anchor) return;
        placeRoot(anchor);
        wallRoot.updateMatrixWorld(true);
    }

    function setHover(id) {
        if (!openName || !hoverMesh) return;
        if (id === hoverReq) return;
        hoverReq = id;
        const hit = hitList.find((h) => h.id === id);
        if (!hit || typeof id !== 'string' || !id.startsWith('sim:')) {
            hoverMesh.visible = false;
            hoverId = null;
            return;
        }
        const parent = hit.group || hit.mesh.parent || wallRoot;
        parent.add(hoverMesh);
        hoverMesh.position.copy(hit.mesh.position);
        hoverMesh.rotation.set(0, 0, 0);
        hoverMesh.geometry = hit.mesh.geometry;
        hoverMesh.visible = true;
        hoverId = id;
    }

    function targets() {
        if (!openName) return [];
        return hitList;
    }

    function state() {
        return {
            open: openName,
            cards: cards.map((c) => ({ id: c.id, status: c.status })),
            queue: queue.size(),
            hover: hoverId,
        };
    }

    function cardInfo(id, index = 0) {
        const matches = openName ? cards.filter((c) => c.id === id) : [];
        const card = matches[index ?? 0];
        const cover = card?.cover;
        if (!cover) return null;
        cover.updateWorldMatrix(true, false);
        const c = cover.getWorldPosition(new three.Vector3()), map = cover.material?.map;
        return {
            center: { x: c.x, y: c.y, z: c.z },
            size: { w: cover.geometry.parameters.width * Math.abs(cover.scale.x), h: cover.geometry.parameters.height * Math.abs(cover.scale.y) },
            url: typeof card.url === 'string' ? card.url : null,
            map: map ? { repeat: [map.repeat.x, map.repeat.y], offset: [map.offset.x, map.offset.y], image: card.imageSize, colorSpace: map.colorSpace, generateMipmaps: map.generateMipmaps, minFilter: map.minFilter } : null,
            labelLines: card.labelLines, starTier: card.starTier,
        };
    }

    function poseInfo() {
        if (!openName) return null;
        wallRoot.updateMatrixWorld(true);
        const p = wallRoot.getWorldPosition(new three.Vector3()), corners = [], v = new three.Vector3();
        wallRoot.traverse((o) => {
            const a = o.visible && o.geometry?.attributes?.position; if (!a) return;
            for (let i = 0; i < a.count; i++) {
                v.fromBufferAttribute(a, i).applyMatrix4(o.matrixWorld);
                corners.push({ x: v.x, y: v.y, z: v.z });
            }
        });
        return { position: { x: p.x, y: p.y, z: p.z }, yaw: wallRoot.rotation.y, corners };
    }

    return {
        open, close, closeAll: close, dispose, relayout, setHover,
        targets, isOpen: () => openName != null, openKind: () => openName,
        drain: (now, blocked) => queue.drain(now, blocked),
        state, cardInfo, poseInfo,
    };
}
