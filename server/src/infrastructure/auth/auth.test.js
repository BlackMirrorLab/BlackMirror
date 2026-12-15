import test from 'node:test';
import assert from 'node:assert/strict';
import { hashPassword, verifyPassword } from './passwords.js';
import { createSessionToken, verifySessionToken } from './sessionToken.js';

const secret = 'test-secret-with-more-than-32-bytes';

test('password hashes verify only the matching password', async () => {
    const encoded = await hashPassword('correct horse battery staple');
    assert.match(encoded, /^pbkdf2-sha256\$600000\$/);
    assert.equal(await verifyPassword('correct horse battery staple', encoded), true);
    assert.equal(await verifyPassword('wrong password', encoded), false);
});

test('session tokens are signed, expire, and reject tampering', async () => {
    const user = { id: 'usr_test', email: 'user@example.test' };
    const now = Math.floor(Date.now() / 1000);
    const token = await createSessionToken(user, secret, now);

    assert.deepEqual(await verifySessionToken(token, secret, now), user);
    assert.equal(await verifySessionToken(token, secret, now + 4 * 60 * 60), null);
    assert.equal(await verifySessionToken(token, 'a-different-secret-with-over-32-bytes'), null);
    const [header, payload, signature] = token.split('.');
    const changedSignature = `${signature[0] === 'a' ? 'b' : 'a'}${signature.slice(1)}`;
    assert.equal(await verifySessionToken(`${header}.${payload}.${changedSignature}`, secret), null);
    assert.equal(await verifySessionToken('not-a-token', secret), null);
});
