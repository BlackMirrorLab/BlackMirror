import { AuthSession } from '../../core/domain/models';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';
const SESSION_KEY = 'bm_session';

const parseResponse = async (response: Response) => response.json().catch(() => ({}));

const persistSession = (session: AuthSession) => {
    sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
    localStorage.removeItem('bm_user');
};

export const loginUser = async (email: string, password: string): Promise<AuthSession> => {
    const response = await fetch(`${API_BASE_URL}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password })
    });

    const data = await parseResponse(response);
    if (!response.ok) throw new Error(data.error || 'Login failed');
    if (!data.user || typeof data.token !== 'string') throw new Error('Invalid authentication response');

    const session: AuthSession = data;
    persistSession(session);
    return session;
};

export const registerUser = async (name: string, email: string, password: string): Promise<AuthSession> => {
    const response = await fetch(`${API_BASE_URL}/api/auth/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, email, password })
    });

    const data = await parseResponse(response);
    if (!response.ok) throw new Error(data.error || 'Registration failed');
    if (!data.user || typeof data.token !== 'string') throw new Error('Invalid authentication response');

    const session: AuthSession = data;
    persistSession(session);
    return session;
};

export const getStoredSession = (): AuthSession | null => {
    try {
        const stored = sessionStorage.getItem(SESSION_KEY);
        if (!stored) return null;
        const session = JSON.parse(stored) as AuthSession;
        if (
            !session || typeof session.token !== 'string' ||
            !session.user || typeof session.user.id !== 'string' ||
            typeof session.user.email !== 'string'
        ) return null;
        return session;
    } catch {
        return null;
    }
};

export const getAuthToken = (): string | null => getStoredSession()?.token ?? null;

export const getCurrentUser = async (): Promise<AuthSession['user'] | null> => {
    const session = getStoredSession();
    if (!session) return null;

    const response = await fetch(`${API_BASE_URL}/api/auth/me`, {
        headers: { Authorization: `Bearer ${session.token}` }
    });
    const data = await parseResponse(response);
    if (!response.ok) throw new Error(data.error || 'Session expired');
    return data as AuthSession['user'];
};

export const logoutUser = async (): Promise<void> => {
    sessionStorage.removeItem(SESSION_KEY);
    localStorage.removeItem('bm_user');
};

export const SESSION_EXPIRED_EVENT = 'bm:session-expired';

/**
 * Clears an invalid/expired session and signals the app shell to return to
 * the login screen, so data services can react to 401 responses without
 * knowing about React state.
 */
export const notifySessionExpired = (): void => {
    sessionStorage.removeItem(SESSION_KEY);
    localStorage.removeItem('bm_user');
    window.dispatchEvent(new CustomEvent(SESSION_EXPIRED_EVENT));
};
