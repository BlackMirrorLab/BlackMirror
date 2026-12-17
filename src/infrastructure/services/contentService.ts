import { ContentPage, ContentType, ContentDetail } from '../../core/domain/models';
import { getAuthToken, notifySessionExpired } from './authService';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';
const PAGE_SIZE = 50;

const authHeaders = (): HeadersInit => {
    const token = getAuthToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
};

/**
 * Accepts both the paginated API shape ({ items, total, matching }) and a
 * plain array, so the frontend keeps working while the Cloudflare Worker
 * and this app deploy at different times.
 */
const toContentPage = (payload: unknown): ContentPage => {
    if (Array.isArray(payload)) {
        return { items: payload, total: payload.length, matching: payload.length };
    }
    return payload as ContentPage;
};

export const contentService = {
    async fetchContentList(type: ContentType, page: number, search = ''): Promise<ContentPage> {
        const query = new URLSearchParams({ page: String(page), limit: String(PAGE_SIZE) });
        if (search.trim()) query.set('search', search.trim());
        const response = await fetch(`${API_BASE_URL}/api/content/${type}?${query}`, {
            headers: authHeaders()
        });
        if (response.status === 401) {
            notifySessionExpired();
            throw new Error('Tu sesión expiró. Inicia sesión de nuevo.');
        }
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.error || `Failed to fetch ${type} content`);
        }
        return toContentPage(await response.json());
    },

    async fetchContentDetail(type: ContentType, slug: string): Promise<ContentDetail> {
        const response = await fetch(
            `${API_BASE_URL}/api/content/${type}/${encodeURIComponent(slug)}`,
            { headers: authHeaders() }
        );
        if (response.status === 401) {
            notifySessionExpired();
            throw new Error('Tu sesión expiró. Inicia sesión de nuevo.');
        }
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.error || `Failed to fetch detail for ${slug}`);
        }
        return await response.json();
    }
};

export { PAGE_SIZE };
