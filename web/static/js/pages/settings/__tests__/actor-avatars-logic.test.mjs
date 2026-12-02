import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as logic from '../actor-avatars-logic.js';

test('actorAvatarsRowVisible_mode_table', () => {
    for (const [mode, createFolder, expected] of [
        ['off', true, false], ['unknown', true, false],
        ['kodi', true, true], ['jellyfin', true, false],
        ['emby', true, true],
        ...['off', 'unknown', 'kodi', 'jellyfin', 'emby'].map(mode => [mode, false, false]),
    ]) {
        assert.equal(logic.actorAvatarsRowVisible(mode, createFolder, ['{num}']), expected, mode);
    }
});

test('actorAvatarsRowVisible_emby_layer_rules', () => {
    for (const [layers, expected] of [
        [['{actor}'], false],
        [['{actor}', '{num}'], true],
        [['{num}', '{actor}'], false],
        [['a', 'b', 'c', '{num}'], false],
        [['', '  ', ''], false],
        [[' {actor} ', ' movie-{num} ', ' '], true],
        [['{num}', null], false],
        [[], false],
    ]) {
        assert.equal(logic.actorAvatarsRowVisible('emby', true, layers), expected, JSON.stringify(layers));
    }
});
