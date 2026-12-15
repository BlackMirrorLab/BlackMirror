import test from 'node:test';
import assert from 'node:assert/strict';
import { initializeDatabase } from './initializeDatabase.js';

class LegacySchemaDatabase {
    constructor() {
        this.users = [{ id: 'user-1', password: 'legacy plaintext' }];
        this.userColumns = [
            { name: 'id', pk: 1 },
            { name: 'name', pk: 0 },
            { name: 'email', pk: 0 },
            { name: 'password', pk: 0 },
        ];
        this.contentColumns = [
            { name: 'slug', pk: 1 },
            { name: 'content_type', pk: 0 },
            { name: 'title', pk: 0 },
            { name: 'poster', pk: 0 },
            { name: 'total_episodes', pk: 0 },
            { name: 'details', pk: 0 },
        ];
        this.contentRows = [
            { slug: 'same-slug', content_type: 'anime', title: 'Example' },
            { slug: 'movie-one', content_type: 'movie', title: 'Legacy Movie' },
            { slug: 'series-one', content_type: 'series', title: 'Legacy Series' },
        ];
    }

    async transaction() {
        return {
            execute: (statement) => this.execute(statement),
            commit: async () => {},
            rollback: async () => {},
        };
    }

    async execute(statement) {
        const sql = typeof statement === 'string' ? statement : statement.sql;
        const args = typeof statement === 'string' ? [] : statement.args;

        if (sql.includes('PRAGMA table_info(users)')) return { rows: this.userColumns };
        if (sql.includes('PRAGMA table_info(content)')) return { rows: this.contentColumns };
        if (sql.includes('SELECT id, password FROM users')) return { rows: this.users };

        if (sql.startsWith('ALTER TABLE users ADD COLUMN password_hash')) {
            this.userColumns.push({ name: 'password_hash', pk: 0 });
        }
        if (sql.startsWith('UPDATE users SET password_hash')) {
            this.users[0].password_hash = args[0];
            this.users[0].password = '';
        }
        if (sql.startsWith('CREATE TABLE content_migrating')) {
            this.contentMigrating = [];
        }
        if (sql.includes('INSERT OR REPLACE INTO content_migrating')) {
            this.contentMigrating = [...this.contentRows];
        }
        if (sql.includes('CASE lower(content_type)')) {
            for (const row of [...this.contentRows]) {
                const mappedType = row.content_type === 'movie' ? 'Pelicula'
                    : row.content_type === 'series' ? 'Serie' : null;
                if (mappedType && !this.contentRows.some((existing) => existing.slug === row.slug && existing.content_type === mappedType)) {
                    this.contentRows.push({ ...row, content_type: mappedType });
                }
            }
        }
        if (sql.startsWith('DELETE FROM content WHERE lower(content_type)')) {
            this.contentRows = this.contentRows.filter((row) => !['movie', 'series'].includes(row.content_type));
        }
        if (sql === 'DROP TABLE content') this.contentRows = [];
        if (sql === 'ALTER TABLE content_migrating RENAME TO content') {
            this.contentRows = this.contentMigrating;
            this.contentColumns = [
                { name: 'slug', pk: 1 },
                { name: 'content_type', pk: 2 },
                { name: 'title', pk: 0 },
                { name: 'poster', pk: 0 },
                { name: 'total_episodes', pk: 0 },
                { name: 'details', pk: 0 },
            ];
        }
        return { rows: [] };
    }
}

test('database setup hashes old passwords and migrates content to a composite key', async () => {
    const db = new LegacySchemaDatabase();
    await initializeDatabase(db);

    assert.match(db.users[0].password_hash, /^pbkdf2-sha256\$100000\$/);
    assert.equal(db.users[0].password, '');
    assert.deepEqual(db.contentRows.map((row) => row.slug), ['same-slug', 'movie-one', 'series-one']);
    assert.equal(db.contentColumns.find((column) => column.name === 'content_type').pk, 2);
    assert.ok(db.contentRows.some((row) => row.slug === 'movie-one' && row.content_type === 'Pelicula'));
    assert.ok(db.contentRows.some((row) => row.slug === 'series-one' && row.content_type === 'Serie'));
    assert.ok(!db.contentRows.some((row) => row.content_type === 'movie' || row.content_type === 'series'));
});
