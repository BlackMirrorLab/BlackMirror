import { useCallback, useEffect, useRef, useState } from 'react';
import useSWRInfinite from 'swr/infinite';
import { ContentPage, ContentType } from '../domain/models';
import { contentService, PAGE_SIZE } from '../../infrastructure/services/contentService';

const SEARCH_DEBOUNCE_MS = 300;

export const useContent = (contentType: ContentType, search = '') => {
    const normalizedSearch = search.trim();
    const [debouncedSearch, setDebouncedSearch] = useState(normalizedSearch);
    const loadLock = useRef(false);

    useEffect(() => {
        const timer = window.setTimeout(() => setDebouncedSearch(normalizedSearch), SEARCH_DEBOUNCE_MS);
        return () => window.clearTimeout(timer);
    }, [normalizedSearch]);

    const getKey = (pageIndex: number, previousPage: ContentPage | null) => {
        if (previousPage && previousPage.items.length < PAGE_SIZE) return null;
        return [contentType, debouncedSearch, pageIndex + 1] as const;
    };

    const { data, error, isLoading, isValidating, size, setSize } = useSWRInfinite(
        getKey,
        ([type, query, page]) => contentService.fetchContentList(type, page, query),
        {
            revalidateOnFocus: false,
            persistSize: false,
            keepPreviousData: true,
        }
    );

    const items = data ? data.flatMap((page) => page.items) : [];
    const total = data?.[0]?.total ?? 0;
    const matching = data?.[0]?.matching ?? 0;
    const hasMore = Boolean(data?.length && items.length < matching);
    const isLoadingMore = Boolean(isValidating && size > 0 && !data?.[size - 1]);
    const isDebouncing = normalizedSearch !== debouncedSearch;
    const isSearching = isDebouncing || (isValidating && !isLoadingMore);

    const loadMore = useCallback(() => {
        if (!hasMore || isValidating || loadLock.current) return;
        loadLock.current = true;
        void setSize(size + 1)
            .catch(() => undefined)
            .finally(() => {
                loadLock.current = false;
            });
    }, [hasMore, isValidating, setSize, size]);

    return {
        items,
        total,
        matching,
        error: error ? error.message : null,
        isLoading: isLoading && items.length === 0,
        isLoadingMore,
        isSearching,
        hasMore,
        loadMore,
    };
};
