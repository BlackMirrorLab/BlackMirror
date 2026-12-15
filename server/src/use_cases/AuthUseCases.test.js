import test from 'node:test';
import assert from 'node:assert/strict';
import { AuthUseCases } from './AuthUseCases.js';
import { verifyPassword } from '../infrastructure/auth/passwords.js';
import { verifySessionToken } from '../infrastructure/auth/sessionToken.js';

const secret = 'test-auth-secret-that-is-at-least-32-bytes';

class MemoryUserRepository {
    users = new Map();

    async findByEmail(email) {
        return [...this.users.values()].find((user) => user.email === email) ?? null;
    }

    async findById(id) {
        return this.users.get(id) ?? null;
    }

    async save(user) {
        if (await this.findByEmail(user.email)) throw new Error('UNIQUE constraint failed: users.email');
        this.users.set(user.id, user);
    }

    async updatePasswordHash(id, passwordHash) {
        const user = this.users.get(id);
        user.passwordHash = passwordHash;
        user.legacyPassword = '';
    }
}

test('registration stores a password hash and returns an authenticated session', async () => {
    const repository = new MemoryUserRepository();
    const auth = new AuthUseCases(repository);
    const session = await auth.register('Example User', 'USER@example.test', 'a strong password', secret);
    const stored = await repository.findByEmail('user@example.test');

    assert.equal(stored.name, 'Example User');
    assert.equal(stored.legacyPassword, null);
    assert.equal(await verifyPassword('a strong password', stored.passwordHash), true);
    assert.deepEqual(await verifySessionToken(session.token, secret), {
        id: stored.id,
        email: stored.email,
    });
});

test('legacy plaintext passwords are upgraded after successful login', async () => {
    const repository = new MemoryUserRepository();
    const legacyUser = {
        id: 'usr_legacy',
        name: 'Legacy User',
        email: 'legacy@example.test',
        passwordHash: null,
        legacyPassword: 'old legacy password',
    };
    repository.users.set(legacyUser.id, legacyUser);

    const session = await new AuthUseCases(repository).login(
        legacyUser.email,
        legacyUser.legacyPassword,
        secret
    );

    assert.equal(legacyUser.legacyPassword, '');
    assert.equal(await verifyPassword('old legacy password', legacyUser.passwordHash), true);
    assert.equal((await verifySessionToken(session.token, secret)).id, legacyUser.id);
});

test('registration rejects weak passwords and invalid email addresses', async () => {
    const auth = new AuthUseCases(new MemoryUserRepository());
    await assert.rejects(auth.register('User', 'user@example.test', 'short', secret), /12 and 128/);
    await assert.rejects(auth.register('User', 'not-an-email', 'a strong password', secret), /valid name and email/);
});
