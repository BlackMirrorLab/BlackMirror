import { AppView, ContentType, NavigationState } from './models';

const VIEW_SEGMENTS: Record<string, AppView> = {
  home: AppView.HOME,
  search: AppView.SEARCH,
  live: AppView.LIVE,
  vod: AppView.VOD,
  movies: AppView.MOVIES,
  series: AppView.SERIES,
  anime: AppView.ANIME,
  adult_anime: AppView.ADULT_ANIME,
  settings: AppView.SETTINGS,
};

const CONTENT_TYPES: ContentType[] = ['movie', 'series', 'anime', 'adult_anime'];

const isContentType = (value: string): value is ContentType =>
  CONTENT_TYPES.includes(value as ContentType);

/**
 * Serializes navigation state to a shareable hash URL, e.g.
 * '' (home), '#/movies', '#/detail/movie/slug'.
 */
export const serializeNav = (nav: NavigationState): string => {
  if (nav.view === AppView.HOME) return '#/';
  if (nav.view === AppView.DETAIL && nav.contentType && nav.slug) {
    return `#/detail/${nav.contentType}/${encodeURIComponent(nav.slug)}`;
  }
  return `#/${nav.view}`;
};

/** Parses a location hash back into navigation state; unknown routes fall back to home. */
export const parseHash = (hash: string): NavigationState => {
  const segments = hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  if (segments.length === 0) return { view: AppView.HOME };

  if (segments[0] === 'detail' && segments[1] && segments[2]) {
    const contentType = segments[1];
    if (isContentType(contentType)) {
      return { view: AppView.DETAIL, contentType, slug: decodeURIComponent(segments[2]) };
    }
  }

  const view = VIEW_SEGMENTS[segments[0]];
  return view ? { view } : { view: AppView.HOME };
};
