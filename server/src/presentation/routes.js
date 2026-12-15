import { Hono } from 'hono';
import { AuthUseCases } from '../use_cases/AuthUseCases.js';
import { ContentUseCases } from '../use_cases/ContentUseCases.js';
import { AppError } from '../domain/errors/Errors.js';
import { verifySessionToken } from '../infrastructure/auth/sessionToken.js';

const MAX_PAGE_SIZE = 100;
const MAX_OFFSET = 1_000_000;

const parseInteger = (value, fallback) => {
    if (value === undefined) return fallback;
    if (!/^\d+$/.test(value)) return null;
    const parsed = Number(value);
    return Number.isSafeInteger(parsed) ? parsed : null;
};

export const createRouter = (userRepository, contentRepository, env = {}) => {
    const app = new Hono();
    const authUseCases = new AuthUseCases(userRepository);
    const contentUseCases = new ContentUseCases(contentRepository);

    const handleUseCase = async (c, action) => {
        try {
            return c.json(await action());
        } catch (error) {
            if (error instanceof AppError) {
                return c.json({ error: error.message }, error.statusCode);
            }
            console.error('Unhandled Presentation Error:', error);
            return c.json({ error: 'Internal Server Error' }, 500);
        }
    };

    const requireSession = async (c, next) => {
        const authorization = c.req.header('Authorization') || '';
        const match = authorization.match(/^Bearer\s+(.+)$/i);
        const session = match ? await verifySessionToken(match[1], env.AUTH_SECRET) : null;
        if (!session) return c.json({ error: 'Authentication required' }, 401);
        c.set('session', session);
        await next();
    };

    app.post('/api/auth/login', async (c) => {
        if (typeof env.AUTH_SECRET !== 'string' || new TextEncoder().encode(env.AUTH_SECRET).length < 32) {
            return c.json({ error: 'Authentication is not configured' }, 503);
        }
        const body = await c.req.json().catch(() => ({})) || {};
        return handleUseCase(c, () => authUseCases.login(body.email, body.password, env.AUTH_SECRET));
    });

    app.post('/api/auth/register', async (c) => {
        if (typeof env.AUTH_SECRET !== 'string' || new TextEncoder().encode(env.AUTH_SECRET).length < 32) {
            return c.json({ error: 'Authentication is not configured' }, 503);
        }
        const body = await c.req.json().catch(() => ({})) || {};
        return handleUseCase(c, () => authUseCases.register(
            body.name,
            body.email,
            body.password,
            env.AUTH_SECRET
        ));
    });

    app.get('/api/auth/me', requireSession, async (c) =>
        handleUseCase(c, () => authUseCases.getProfile(c.get('session').id))
    );

    app.use('/api/content/*', requireSession);

    app.get('/api/content/:type', (c) => {
        const type = c.req.param('type');
        const page = parseInteger(c.req.query('page'), 1);
        const limit = parseInteger(c.req.query('limit'), 50);
        const search = (c.req.query('search') || '').trim();
        if (
            page === null || page < 1 || limit === null || limit < 1 || limit > MAX_PAGE_SIZE ||
            (page - 1) * limit > MAX_OFFSET || search.length > 100
        ) {
            return c.json({ error: 'Invalid pagination or search parameters' }, 400);
        }

        c.header('Cache-Control', 'private, no-store');
        return handleUseCase(c, () => contentUseCases.getContentListByType(
            type,
            limit,
            (page - 1) * limit,
            search
        ));
    });

    app.get('/api/content/:type/:slug', (c) => {
        const type = c.req.param('type');
        const slug = c.req.param('slug');
        c.header('Cache-Control', 'private, no-store');
        return handleUseCase(c, () => contentUseCases.getContentDetail(slug, type));
    });

    return app;
};
