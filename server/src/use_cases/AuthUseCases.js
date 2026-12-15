import { User } from '../domain/entities/User.js';
import { ConflictError, UnauthorizedError, ValidationError } from '../domain/errors/Errors.js';
import { constantTimePasswordEquals, hashPassword, verifyPassword } from '../infrastructure/auth/passwords.js';
import { createSessionToken } from '../infrastructure/auth/sessionToken.js';

const normalizeEmail = (email) => typeof email === 'string' ? email.trim().toLowerCase() : '';
const publicUser = (user) => ({ id: user.id, name: user.name, email: user.email });

export class AuthUseCases {
    constructor(userRepository) {
        this.userRepository = userRepository;
    }

    async _createSession(user, secret) {
        const profile = publicUser(user);
        return { user: profile, token: await createSessionToken(profile, secret) };
    }

    async login(email, password, secret) {
        const normalizedEmail = normalizeEmail(email);
        if (!normalizedEmail || normalizedEmail.length > 254 || typeof password !== 'string' || !password || password.length > 1024) {
            throw new ValidationError('Email and password are required');
        }

        const user = await this.userRepository.findByEmail(normalizedEmail);
        const valid = user && (user.passwordHash
            ? await verifyPassword(password, user.passwordHash)
            : constantTimePasswordEquals(user.legacyPassword, password));

        if (!valid) {
            throw new UnauthorizedError('Invalid credentials');
        }

        const session = await this._createSession(user, secret);
        if (!user.passwordHash) {
            await this.userRepository.updatePasswordHash(user.id, await hashPassword(password));
        }
        return session;
    }

    async register(name, email, password, secret) {
        const normalizedEmail = normalizeEmail(email);
        if (
            typeof name !== 'string' || !name.trim() || name.trim().length > 100 ||
            !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalizedEmail) || normalizedEmail.length > 254 ||
            typeof password !== 'string' || password.length < 12 || password.length > 128
        ) {
            throw new ValidationError('Provide a valid name and email, and a password between 12 and 128 characters.');
        }

        if (await this.userRepository.findByEmail(normalizedEmail)) {
            throw new ConflictError('Email already registered');
        }

        const newUser = new User(
            `usr_${crypto.randomUUID()}`,
            name.trim(),
            normalizedEmail,
            await hashPassword(password)
        );
        const session = await this._createSession(newUser, secret);
        await this.userRepository.save(newUser);
        return session;
    }

    async getProfile(userId) {
        const user = await this.userRepository.findById(userId);
        if (!user) throw new UnauthorizedError('Session is no longer valid');
        return publicUser(user);
    }
}
