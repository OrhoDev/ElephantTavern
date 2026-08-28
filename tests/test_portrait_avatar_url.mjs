import assert from 'node:assert/strict';
import test from 'node:test';
import { withChatAvatarSize } from '../frontend/src/utils/portraitUrl.js';

test('withChatAvatarSize adds size=avatar to studio portrait URLs', () => {
    const out = withChatAvatarSize('/api/studio/portrait?char_id=mira');
    assert.match(out, /size=avatar/);
    assert.match(out, /char_id=mira/);
});

test('withChatAvatarSize adds size=avatar to world cover URLs', () => {
    const out = withChatAvatarSize('http://127.0.0.1:8000/api/studio/world/cover?world_id=ashfall_crossing');
    assert.ok(out.includes('size=avatar'));
    assert.ok(out.includes('world_id=ashfall_crossing'));
});

test('withChatAvatarSize leaves data URLs alone', () => {
    const data = 'data:image/png;base64,aaa';
    assert.equal(withChatAvatarSize(data), data);
});
