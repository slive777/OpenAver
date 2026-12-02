import { test } from 'node:test';
import assert from 'node:assert/strict';
import { actorAvatarsRowState } from '../actor-avatars-logic.js';

test('actorAvatarsRowState_mode_table', () => {
    for (const [mode, createFolder, expected] of [
        ['off', true, 'hidden'], ['unknown', true, 'hidden'],
        ['kodi', true, 'enabled'], ['jellyfin', true, 'disabled'],
        ['emby', true, 'enabled'],
        ...['off', 'kodi', 'jellyfin', 'emby'].map(mode => [mode, false, 'hidden']),
    ]) {
        assert.equal(actorAvatarsRowState(mode, createFolder, ['{num}']), expected, mode);
    }
});

test('actorAvatarsRowState_emby_layer_rules', () => {
    for (const [layers, expected] of [
        [['{actor}'], 'layer_hint'],
        [['{actor}', '{num}'], 'enabled'],
        [['{num}', '{actor}'], 'layer_hint'],
        [['a', 'b', 'c', '{num}'], 'layer_hint'],
        [['', '  ', ''], 'layer_hint'],
        [[' {actor} ', ' movie-{num} ', ' '], 'enabled'],
        [['{num}', null], 'layer_hint'],
        [[], 'layer_hint'],
    ]) {
        assert.equal(actorAvatarsRowState('emby', true, layers), expected, JSON.stringify(layers));
    }
});
