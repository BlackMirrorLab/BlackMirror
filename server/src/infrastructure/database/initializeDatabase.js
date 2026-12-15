import { hashPassword } from '../auth/passwords.js';

const CONTENT_TABLE_SQL = `
    CREATE TABLE IF NOT EXISTS content (
        slug TEXT NOT NULL,
        content_type TEXT NOT NULL,
        title TEXT NOT NULL,
        poster TEXT,
        total_episodes INTEGER DEFAULT 1,
        details TEXT NOT NULL,
        PRIMARY KEY (slug, content_type)
    )
`;

const CONTENT_MIGRATION_TABLE_SQL = `
    CREATE TABLE content_migrating (
        slug TEXT NOT NULL,
        content_type TEXT NOT NULL,
        title TEXT NOT NULL,
        poster TEXT,
        total_episodes INTEGER DEFAULT 1,
        details TEXT NOT NULL,
        PRIMARY KEY (slug, content_type)
    )
`;

const columnInfo = (row) => ({
    name: row.name ?? row[1],
    primaryKeyOrder: Number(row.pk ?? row[5] ?? 0),
});

export const initializeDatabase = async (db) => {
    await db.execute(`
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL DEFAULT '',
            password_hash TEXT
        )
    `);

    let userColumns = (await db.execute('PRAGMA table_info(users)')).rows.map(columnInfo);
    if (!userColumns.some((column) => column.name === 'password')) {
        await db.execute("ALTER TABLE users ADD COLUMN password TEXT NOT NULL DEFAULT ''");
    }
    if (!userColumns.some((column) => column.name === 'password_hash')) {
        await db.execute('ALTER TABLE users ADD COLUMN password_hash TEXT');
    }

    const legacyUsers = await db.execute(
        "SELECT id, password FROM users WHERE password_hash IS NULL AND password <> ''"
    );
    for (const row of legacyUsers.rows) {
        const id = row.id ?? row[0];
        const password = row.password ?? row[1];
        const passwordHash = await hashPassword(String(password));
        await db.execute({
            sql: "UPDATE users SET password_hash = ?, password = '' WHERE id = ?",
            args: [passwordHash, id],
        });
    }
    await db.execute("UPDATE users SET password = '' WHERE password_hash IS NOT NULL AND password <> ''");

    await db.execute(CONTENT_TABLE_SQL);
    const contentColumns = (await db.execute('PRAGMA table_info(content)')).rows.map(columnInfo);
    const slugKeyOrder = contentColumns.find((column) => column.name === 'slug')?.primaryKeyOrder ?? 0;
    const typeKeyOrder = contentColumns.find((column) => column.name === 'content_type')?.primaryKeyOrder ?? 0;

    if (slugKeyOrder !== 1 || typeKeyOrder !== 2) {
        const transaction = await db.transaction('write');
        try {
            await transaction.execute('DROP TABLE IF EXISTS content_migrating');
            await transaction.execute(CONTENT_MIGRATION_TABLE_SQL);
            await transaction.execute(`
                INSERT OR REPLACE INTO content_migrating
                    (slug, content_type, title, poster, total_episodes, details)
                SELECT slug, content_type, title, poster, total_episodes, details
                FROM content
            `);
            await transaction.execute('DROP TABLE content');
            await transaction.execute('ALTER TABLE content_migrating RENAME TO content');
            await transaction.commit();
        } catch (error) {
            await transaction.rollback();
            throw error;
        }
    }

    const typeMigration = await db.transaction('write');
    try {
        await typeMigration.execute(`
            INSERT OR IGNORE INTO content (slug, content_type, title, poster, total_episodes, details)
            SELECT slug,
                   CASE lower(content_type)
                       WHEN 'movie' THEN 'Pelicula'
                       WHEN 'series' THEN 'Serie'
                   END,
                   title, poster, total_episodes, details
            FROM content
            WHERE lower(content_type) IN ('movie', 'series')
        `);
        await typeMigration.execute("DELETE FROM content WHERE lower(content_type) IN ('movie', 'series')");
        await typeMigration.commit();
    } catch (error) {
        await typeMigration.rollback();
        throw error;
    }

    await db.execute('CREATE INDEX IF NOT EXISTS idx_content_type_title ON content(content_type, title)');
};
