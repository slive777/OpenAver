// TASK-224b-T5：半球網格建立與原地縮放（three 由呼叫端注入）。

const RADIUS = 50;
const WIDTH_SEGMENTS = 64;
const HEIGHT_SEGMENTS = 48;

function writeZoomedUv(uv, baseU, baseV, c, Z) {
    for (let i = 0; i < uv.count; i++) {
        uv.setX(i, c + (baseU[i] - c) / Z);
        uv.setY(i, 0.5 + (baseV[i] - 0.5) / Z);
    }
    uv.needsUpdate = true;
}

function writeZoomedPositions(position, Z) {
    const phiLength = Math.PI * Z;
    const thetaLength = Math.PI * Z;
    const phiStart = Math.PI + Math.PI * (1 - Z) / 2;
    const thetaStart = Math.PI * (1 - Z) / 2;
    const cols = WIDTH_SEGMENTS + 1;
    for (let i = 0; i < position.count; i++) {
        const iy = (i / cols) | 0;
        const ix = i - iy * cols;
        const u = ix / WIDTH_SEGMENTS;
        const v = iy / HEIGHT_SEGMENTS;
        const theta = thetaStart + v * thetaLength;
        const y = RADIUS * Math.cos(theta);
        const ringRadius = Math.sqrt(RADIUS * RADIUS - y * y);
        const phi = phiStart + u * phiLength;
        // SphereGeometry x = -ringRadius·cos(phi)；scale(-1,1,1) 後取負
        position.setXYZ(i, ringRadius * Math.cos(phi), y, ringRadius * Math.sin(phi));
    }
    position.needsUpdate = true;
}

function cacheBaseUv(geometry, offset) {
    const uv = geometry.attributes.uv;
    const baseU = new Float32Array(uv.count);
    const baseV = new Float32Array(uv.count);
    for (let i = 0; i < uv.count; i++) {
        baseU[i] = uv.getX(i) * 0.5 + offset;
        baseV[i] = uv.getY(i);
    }
    return { baseU, baseV, c: offset + 0.25 };
}

/** @param {object} three @param {{eye:number,swap:boolean,Z:number}} opts */
export function createEyeGeometry(three, { eye, swap, Z }) {
    const z = typeof Z === 'number' && Number.isFinite(Z) ? Z : 1;
    let geometry;
    if (z >= 1) {
        geometry = new three.SphereGeometry(RADIUS, WIDTH_SEGMENTS, HEIGHT_SEGMENTS, Math.PI, Math.PI);
    } else {
        const phiLength = Math.PI * z;
        const thetaLength = Math.PI * z;
        const phiStart = Math.PI + Math.PI * (1 - z) / 2;
        const thetaStart = Math.PI * (1 - z) / 2;
        geometry = new three.SphereGeometry(
            RADIUS, WIDTH_SEGMENTS, HEIGHT_SEGMENTS, phiStart, phiLength, thetaStart, thetaLength,
        );
    }
    geometry.scale(-1, 1, 1);
    const offset = (eye === 1) !== swap ? 0.5 : 0;
    const { baseU, baseV, c } = cacheBaseUv(geometry, offset);
    // Z<1：UV 取整張半眼（等同 /1）；Z≥1：縮向半眼中心
    writeZoomedUv(geometry.attributes.uv, baseU, baseV, c, z >= 1 ? z : 1);
    geometry.userData.oaVr = { appliedZ: z, baseU, baseV, c, eye, swap };
    return geometry;
}

/** @param {object} geometry @param {{eye:number,swap:boolean,Z:number}} opts */
export function applyZoom(geometry, { eye, swap, Z }) {
    const meta = geometry.userData.oaVr;
    if (!meta) return 'rebuild';
    const z = typeof Z === 'number' && Number.isFinite(Z) ? Z : 1;
    if (meta.appliedZ === z) return;
    if ((meta.appliedZ >= 1) !== (z >= 1)) return 'rebuild';
    if (z >= 1) {
        writeZoomedUv(geometry.attributes.uv, meta.baseU, meta.baseV, meta.c, z);
    } else {
        writeZoomedPositions(geometry.attributes.position, z);
        writeZoomedUv(geometry.attributes.uv, meta.baseU, meta.baseV, meta.c, 1);
    }
    meta.appliedZ = z;
}
