import useSWRInfinite from 'swr/infinite';
import { ContentItem, ContentType } from '../domain/models';
import { contentService, PAGE_SIZE } from '../../infrastructure/services/contentService';

export const useContent = (contentType: ContentType, search = '') => {
    const normalizedSearch = search.trim();
    const getKey = (pageIndex: number, previousPage: ContentItem[] | null) => {
        if (previousPage && previousPage.length < PAGE_SIZE) return null;
        return [contentType, normalizedSearch, pageIndex + 1] as const;
    };

    const { data, error, isLoading, isValidating, size, setSize } = useSWRInfinite(
        getKey,
        ([type, query, page]) => contentService.fetchContentList(type, page, query),
        { revalidateOnFocus: false, persistSize: false }
    );

    const items = data ? data.flat() : [];
    const hasMore = Boolean(data?.length && data[data.length - 1].length === PAGE_SIZE);
    const isLoadingMore = Boolean(isValidating && size > 0 && !data?.[size - 1]);

    return {
        items,
        error: error ? error.message : null,
        isLoading,
        isLoadingMore,
        hasMore,
        loadMore: () => setSize(size + 1),
    };
};
