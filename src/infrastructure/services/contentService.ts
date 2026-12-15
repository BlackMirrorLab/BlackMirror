import { ContentItem, ContentType, ContentDetail } from '../../core/domain/models';
import { getAuthToken } from './authService';

const API_BASE_URL = import.meta.env.VITE_API_URL || '';
const PAGE_SIZE = 50;

const authHeaders = (): HeadersInit => {
    const token = getAuthToken();
    return token ? { Authorization: `Bearer ${token}` } : {};
};

export const contentService = {
    async fetchContentList(type: ContentType, page: number, search = ''): Promise<ContentItem[]> {
        const query = new URLSearchParams({ page: String(page), limit: String(PAGE_SIZE) });
        if (search.trim()) query.set('search', search.trim());
        const response = await fetch(`${API_BASE_URL}/api/content/${type}?${query}`, {
            headers: authHeaders()
        });
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.error || `Failed to fetch ${type} content`);
        }
        return await response.json();
    },

    async fetchContentDetail(type: ContentType, slug: string): Promise<ContentDetail> {
        const response = await fetch(
            `${API_BASE_URL}/api/content/${type}/${encodeURIComponent(slug)}`,
            { headers: authHeaders() }
        );
        if (!response.ok) {
            const data = await response.json().catch(() => ({}));
            throw new Error(data.error || `Failed to fetch detail for ${slug}`);
        }
        return await response.json();
    }
};

export { PAGE_SIZE };
