import { Hono } from 'hono';
import { cors } from 'hono/cors';

import { getDbClient } from './infrastructure/database/tursoClient.js';
import { TursoUserRepository } from './infrastructure/repositories/TursoUserRepository.js';
import { TursoContentRepository } from './infrastructure/repositories/TursoContentRepository.js';
import { createRouter } from './presentation/routes.js';

const app = new Hono();

app.use('/*', cors({
    origin: (origin, c) => {
        const configured = (c.env.ALLOWED_ORIGINS || 'http://localhost:5173')
            .split(',')
            .map((value) => value.trim())
            .filter(Boolean);
        return configured.includes(origin) ? origin : '';
    },
    allowMethods: ['GET', 'POST', 'OPTIONS'],
    allowHeaders: ['Content-Type', 'Authorization'],
    maxAge: 86400,
}));

app.use('/api/*', async (c) => {
    if (c.req.path === '/api/health') return c.json({ status: 'ok' });

    const dbClient = getDbClient(c.env);
    const userRepository = new TursoUserRepository(dbClient);
    const contentRepository = new TursoContentRepository(dbClient);
    const router = createRouter(userRepository, contentRepository, c.env);
    return router.fetch(c.req.raw, c.env, c.executionCtx);
});

export default app;
