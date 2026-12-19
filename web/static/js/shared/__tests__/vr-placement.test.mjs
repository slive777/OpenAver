import test from 'node:test';
import assert from 'node:assert/strict';
import { placeInFront } from '../vr/vr-player.js';
import { Euler, Quaternion, Vector3 } from '../../../vendor/three/three.module.js';

test('PR1-placement-follows-yaw-pitch-and-position', () => {
    const yaw = 3 * Math.PI / 4, pitch = 40 * Math.PI / 180, drop = 0.5, dist = 1.4;
    const head = new Vector3(2, 1.2, -3);
    const q = new Quaternion().setFromEuler(new Euler(pitch, yaw, 0, 'YXZ'));
    const actual = new Vector3().copy(placeInFront(head, q, { drop, dist }).position).sub(head);
    const expected = new Vector3(0, 0, -1).applyEuler(new Euler(pitch - drop, yaw, 0, 'YXZ'));
    assert.ok(Math.abs(actual.length() - dist) < 1e-6);
    assert.ok(actual.normalize().angleTo(expected) < 1e-6);
    const headDirection = new Vector3(0, 0, -1).applyQuaternion(q);
    assert.ok(Math.abs(actual.angleTo(headDirection) - drop) < 1e-6);
});
