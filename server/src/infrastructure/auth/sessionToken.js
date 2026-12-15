const encoder = new TextEncoder();
const decoder = new TextDecoder();
const TOKEN_LIFETIME_SECONDS = 60 * 60 * 4;

const encodeBase64Url = (value) => {
    const bytes = typeof value === 'string' ? encoder.encode(value) : value;
    return btoa(String.fromCharCode(...bytes))
        .replace(/=/g, '')
        .replace(/\+/g, '-')
        .replace(/\//g, '_');
};

const decodeBase64Url = (value) => {
    const base64 = value.replace(/-/g, '+').replace(/_/g, '/');
    const padded = base64 + '='.repeat((4 - base64.length % 4) % 4);
    return Uint8Array.from(atob(padded), (char) => char.charCodeAt(0));
};

const getSigningKey = async (secret, usages) => {
    if (typeof secret !== 'string' || new TextEncoder().encode(secret).length < 32) {
        throw new Error('AUTH_SECRET must contain at least 32 bytes');
    }
    return crypto.subtle.importKey(
        'raw',
        encoder.encode(secret),
        { name: 'HMAC', hash: 'SHA-256' },
        false,
        usages
    );
};

export const createSessionToken = async (user, secret, now = Math.floor(Date.now() / 1000)) => {
    const header = encodeBase64Url(JSON.stringify({ alg: 'HS256', typ: 'JWT' }));
    const payload = encodeBase64Url(JSON.stringify({
        sub: user.id,
        email: user.email,
        iat: now,
        exp: now + TOKEN_LIFETIME_SECONDS,
    }));
    const unsigned = `${header}.${payload}`;
    const key = await getSigningKey(secret, ['sign']);
    const signature = new Uint8Array(await crypto.subtle.sign('HMAC', key, encoder.encode(unsigned)));
    return `${unsigned}.${encodeBase64Url(signature)}`;
};

export const verifySessionToken = async (token, secret, now = Math.floor(Date.now() / 1000)) => {
    if (typeof token !== 'string' || token.length > 4096) return null;
    const parts = token.split('.');
    if (parts.length !== 3) return null;

    try {
        const header = JSON.parse(decoder.decode(decodeBase64Url(parts[0])));
        const payload = JSON.parse(decoder.decode(decodeBase64Url(parts[1])));
        if (header.alg !== 'HS256' || header.typ !== 'JWT') return null;

        const key = await getSigningKey(secret, ['verify']);
        const isValid = await crypto.subtle.verify(
            'HMAC',
            key,
            decodeBase64Url(parts[2]),
            encoder.encode(`${parts[0]}.${parts[1]}`)
        );
        if (!isValid || !payload.sub || !Number.isInteger(payload.exp) || payload.exp <= now) {
            return null;
        }

        return { id: payload.sub, email: payload.email };
    } catch {
        return null;
    }
};
