import React, { useCallback, useEffect, useRef, useState } from 'react';
import { preload } from 'swr';
import { ContentItem, ContentType } from '../../core/domain/models';
import { useContent } from '../../core/useCases/useContent';
import { contentService } from '../../infrastructure/services/contentService';
import { Loader2, Play, Search } from 'lucide-react';

interface ContentGridViewProps {
    contentType: ContentType;
    title: string;
    onContentSelect?: (slug: string) => void;
}

const CONTENT_LABELS: Record<ContentType, string> = {
    movie: 'Películas',
    series: 'Series',
    anime: 'Anime',
    adult_anime: 'Adult Anime',
};

const SkeletonCard: React.FC = () => (
    <div className="flex flex-col overflow-hidden rounded-2xl border border-white/5 bg-white/5" aria-hidden="true">
        <div className="aspect-[2/3] w-full animate-pulse bg-white/5" />
        <div className="space-y-2 p-3">
            <div className="h-3.5 w-3/4 animate-pulse rounded bg-white/5" />
            <div className="h-3 w-1/3 animate-pulse rounded bg-white/5" />
        </div>
    </div>
);

const SKELETON_COUNT = 12;

const GRID_KEYS = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'];

const handleGridKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (!GRID_KEYS.includes(event.key)) return;
    const grid = event.currentTarget;
    const cards = Array.from(grid.querySelectorAll<HTMLButtonElement>(':scope > button'));
    const current = cards.indexOf(document.activeElement as HTMLButtonElement);
    if (current === -1) return;
    const columns = getComputedStyle(grid).gridTemplateColumns.split(' ').length;
    const offsets: Record<string, number> = {
        ArrowLeft: -1,
        ArrowRight: 1,
        ArrowUp: -columns,
        ArrowDown: columns,
    };
    const next = current + offsets[event.key];
    if (next >= 0 && next < cards.length) {
        cards[next].focus();
        event.preventDefault();
    }
};

export const ContentGridView: React.FC<ContentGridViewProps> = ({ contentType, title, onContentSelect }) => {
    const [searchQuery, setSearchQuery] = useState('');
    const sentinelRef = useRef<HTMLDivElement>(null);
    const {
        items,
        total,
        matching,
        error,
        isLoading,
        isLoadingMore,
        isSearching,
        hasMore,
        loadMore,
    } = useContent(contentType, searchQuery);

    useEffect(() => {
        const sentinel = sentinelRef.current;
        if (!sentinel || !hasMore || isSearching || isLoadingMore) return;

        const observer = new IntersectionObserver(
            ([entry]) => {
                if (entry.isIntersecting) loadMore();
            },
            { rootMargin: '500px 0px' }
        );
        observer.observe(sentinel);
        return () => observer.disconnect();
    }, [hasMore, isSearching, isLoadingMore, loadMore]);

    const handleContentSelect = useCallback(
        (slug: string) => onContentSelect?.(slug),
        [onContentSelect]
    );

    const normalizedSearch = searchQuery.trim();
    const countText = isSearching
        ? `Buscando en ${total.toLocaleString()} títulos…`
        : normalizedSearch
            ? `${matching.toLocaleString()} resultados de ${total.toLocaleString()} títulos`
            : `${total.toLocaleString()} títulos`;

    return (
        <div className="space-y-6 pb-20">
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
                <div>
                    <h1 className="text-2xl md:text-3xl font-bold text-white tracking-tight">{title}</h1>
                    <p className="text-sm text-gray-400 mt-1" aria-live="polite">
                        {isLoading ? 'Cargando catálogo…' : countText}
                        {!isSearching && items.length > 0 && items.length < matching
                            ? ` · ${items.length.toLocaleString()} visibles`
                            : ''}
                    </p>
                </div>
                <div className="relative w-full sm:w-72">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-gray-500" />
                    <input
                        type="search"
                        placeholder={`Buscar ${CONTENT_LABELS[contentType]}…`}
                        value={searchQuery}
                        onChange={(event) => setSearchQuery(event.target.value)}
                        aria-label={`Buscar ${CONTENT_LABELS[contentType]}`}
                        className="w-full pl-10 pr-10 py-2.5 bg-white/5 border border-white/10 rounded-xl text-sm text-white placeholder-gray-500 focus:outline-none focus:border-tv-focus/50 focus:ring-1 focus:ring-tv-focus/30 transition-all"
                    />
                    {isSearching && (
                        <Loader2
                            aria-label="Buscando"
                            className="absolute right-3 top-1/2 -translate-y-1/2 h-4 w-4 animate-spin text-tv-focus"
                        />
                    )}
                </div>
            </div>

            {error && (
                <div role="alert" className="rounded-xl border border-red-500/20 bg-red-500/5 p-4 text-sm text-red-300">
                    Error al cargar el catálogo: {error}
                </div>
            )}

            {items.length === 0 && (isLoading || isSearching) ? (
                <div
                    className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-4"
                    aria-busy="true"
                    aria-label="Cargando catálogo"
                >
                    {Array.from({ length: SKELETON_COUNT }, (_, i) => (
                        <SkeletonCard key={i} />
                    ))}
                </div>
            ) : items.length === 0 ? (
                <div className="flex flex-col items-center justify-center h-48 text-gray-500">
                    <p className="text-lg font-medium">No se encontró contenido</p>
                    <p className="text-sm mt-1">
                        {normalizedSearch ? 'Prueba con otro nombre.' : 'Esta categoría aún no tiene contenido.'}
                    </p>
                </div>
            ) : (
                <div
                    className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-4"
                    onKeyDown={handleGridKeyDown}
                >
                    {items.map((item) => (
                        <ContentCard
                            key={item.slug}
                            item={item}
                            contentType={contentType}
                            onSelect={handleContentSelect}
                        />
                    ))}
                </div>
            )}

            {items.length > 0 && hasMore && (
                <div
                    ref={sentinelRef}
                    className="flex min-h-20 items-center justify-center"
                    aria-live="polite"
                    aria-label="Carga automática de más resultados"
                >
                    {isLoadingMore ? (
                        <div className="flex items-center gap-3 rounded-full border border-white/10 bg-gradient-to-r from-black/80 via-slate-900/80 to-black/80 px-5 py-3 text-sm text-gray-300 shadow-[0_0_35px_rgba(59,130,246,0.12)] animate-pulse">
                            <Loader2 className="h-4 w-4 animate-spin text-tv-focus" />
                            Cargando más títulos…
                        </div>
                    ) : (
                        <div className="h-1 w-24 rounded-full bg-gradient-to-r from-transparent via-white/10 to-transparent" />
                    )}
                </div>
            )}
        </div>
    );
};

/**
 * Marks an element as visible the first time it enters the viewport, so
 * catalog cards fade in progressively while the user scrolls down instead
 * of animating all at once on mount.
 */
const useInViewOnce = () => {
    const ref = useRef<HTMLButtonElement | null>(null);
    const [inView, setInView] = useState(false);

    useEffect(() => {
        const element = ref.current;
        if (!element || inView) return;
        if (typeof IntersectionObserver === 'undefined') {
            setInView(true);
            return;
        }
        const observer = new IntersectionObserver(
            ([entry]) => {
                if (entry.isIntersecting) {
                    setInView(true);
                    observer.disconnect();
                }
            },
            { rootMargin: '0px 0px -40px 0px' }
        );
        observer.observe(element);
        return () => observer.disconnect();
    }, [inView]);

    return { ref, inView };
};

interface ContentCardProps {
    item: ContentItem;
    contentType: ContentType;
    onSelect: (slug: string) => void;
}

// Memoized: without it every keystroke in the search box re-rendered every
// loaded card, which grew with the scroll depth of the catalog.
const ContentCard: React.FC<ContentCardProps> = React.memo(({ item, contentType, onSelect }) => {
    const { ref, inView } = useInViewOnce();

    return (
        <button
            ref={ref}
            onClick={() => onSelect(item.slug)}
            onMouseEnter={() => preload([contentType, item.slug], () => contentService.fetchContentDetail(contentType, item.slug))}
            className={`catalog-card group relative flex w-full flex-col overflow-hidden rounded-2xl border border-white/5 bg-white/5 text-left transition-all duration-300 hover:z-20 hover:scale-[1.03] hover:border-tv-focus/30 hover:shadow-[0_0_20px_rgba(59,130,246,0.15)] ${
                inView ? 'animate-fade-in' : 'opacity-0'
            }`}
        >
            <div className="relative aspect-[2/3] w-full overflow-hidden">
                {item.portada ? (
                    <img
                        src={item.portada}
                        alt={item.titulo}
                        className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-110"
                        loading="lazy"
                    />
                ) : (
                    <div className="flex h-full w-full items-center justify-center bg-gradient-to-br from-gray-800 to-gray-900">
                        <Play className="h-10 w-10 text-gray-600" />
                    </div>
                )}
                <div className="absolute inset-0 flex items-end bg-gradient-to-t from-black/90 via-black/20 to-transparent p-3 opacity-0 transition-opacity duration-300 group-hover:opacity-100">
                    <div className="flex items-center gap-2">
                        <div className="flex h-8 w-8 items-center justify-center rounded-full bg-tv-focus/90 shadow-lg">
                            <Play className="h-4 w-4 fill-white text-white" />
                        </div>
                        <span className="text-xs font-medium text-white">
                            {contentType === 'movie' ? 'Película' : `${item.capitulos_total} eps`}
                        </span>
                    </div>
                </div>
            </div>
            <div className="space-y-1 p-3">
                <h3 className="truncate text-sm font-semibold text-white transition-colors group-hover:text-tv-focus">{item.titulo}</h3>
                <p className="text-xs text-gray-500">
                    {contentType === 'movie' ? 'Película' : `${item.capitulos_total} capítulos`}
                </p>
            </div>
        </button>
    );
});
