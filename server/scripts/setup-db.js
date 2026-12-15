import { config } from 'dotenv';
import { createClient } from '@libsql/client';
import { initializeDatabase } from '../src/infrastructure/database/initializeDatabase.js';

config();
config({ path: '.dev.vars' });

const url = process.env.TURSO_DATABASE_URL;
const authToken = process.env.TURSO_AUTH_TOKEN;

if (!url || !authToken) {
    throw new Error('Set TURSO_DATABASE_URL and TURSO_AUTH_TOKEN in .env or .dev.vars before running db:setup.');
}

const db = createClient({ url, authToken });
try {
    await initializeDatabase(db);
    console.log('Database schema initialized.');
} finally {
    await db.close();
}
