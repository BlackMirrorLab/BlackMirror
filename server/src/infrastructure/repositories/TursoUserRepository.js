import { User } from '../../domain/entities/User.js';
import { ConflictError } from '../../domain/errors/Errors.js';

export class TursoUserRepository {
    constructor(dbClient) {
        this.db = dbClient;
    }

    async findByEmail(email) {
        const result = await this.db.execute({
            sql: 'SELECT id, name, email, password, password_hash FROM users WHERE email = ? COLLATE NOCASE',
            args: [email]
        });

        if (result.rows.length === 0) return null;
        const row = result.rows[0];
        return new User(row.id, row.name, row.email, row.password_hash, row.password);
    }

    async findById(id) {
        const result = await this.db.execute({
            sql: 'SELECT id, name, email FROM users WHERE id = ?',
            args: [id]
        });
        if (result.rows.length === 0) return null;
        const row = result.rows[0];
        return new User(row.id, row.name, row.email);
    }

    async updatePasswordHash(id, passwordHash) {
        await this.db.execute({
            sql: "UPDATE users SET password_hash = ?, password = '' WHERE id = ?",
            args: [passwordHash, id]
        });
    }

    async save(user) {
        try {
            await this.db.execute({
                sql: 'INSERT INTO users (id, name, email, password, password_hash) VALUES (?, ?, ?, ?, ?)',
                args: [user.id, user.name, user.email, '', user.passwordHash]
            });
            return user;
        } catch (error) {
            if (error.message && error.message.includes('UNIQUE constraint failed')) {
                throw new ConflictError('Email already registered');
            }
            throw error;
        }
    }
}
