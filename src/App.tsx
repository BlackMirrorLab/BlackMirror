import React, { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import useSWR from 'swr';
import { Loader2 } from 'lucide-react';
import { NavBar } from './presentation/components/NavBar';
import { TopBar } from './presentation/components/TopBar';
import { SettingsPanel } from './presentation/components/SettingsPanel';
import { ErrorBoundary } from './presentation/components/ErrorBoundary';
import { AppView, Module, NavigationState, UserSettings } from './core/domain/models';
import { parseHash, serializeNav } from './core/domain/navigation';
import { DEFAULT_MODULES } from './data/defaultModules';
import { useAuthSession } from './core/useCases/useAuthSession';
import { useChat } from './core/useCases/useChat';
import { useClock } from './core/useCases/useClock';
import { useLogs } from './core/useCases/useLogs';
import { checkConnection } from './infrastructure/services/aiService';

import { HomeView } from './presentation/views/HomeView';

// Code-split secondary views so the initial bundle only ships what the
// landing view needs; Vite emits one chunk per view.
const LiveChatView = lazy(() => import('./presentation/views/LiveChatView').then(m => ({ default: m.LiveChatView })));
const VodView = lazy(() => import('./presentation/views/VodView').then(m => ({ default: m.VodView })));
const AuthView = lazy(() => import('./presentation/views/AuthView').then(m => ({ default: m.AuthView })));
const SettingsView = lazy(() => import('./presentation/views/SettingsView').then(m => ({ default: m.SettingsView })));
const ContentGridView = lazy(() => import('./presentation/views/ContentGridView').then(m => ({ default: m.ContentGridView })));
const ContentDetailView = lazy(() => import('./presentation/views/ContentDetailView').then(m => ({ default: m.ContentDetailView })));

const ViewFallback = () => (
  <div className="flex h-64 items-center justify-center">
    <Loader2 className="h-8 w-8 animate-spin text-tv-focus" />
  </div>
);

const getStoredSettings = (): UserSettings => {
  try {
    const stored = localStorage.getItem('bm_settings');
    if (stored) return JSON.parse(stored);
  } catch {}
  return { adultContentEnabled: false };
};

const CONNECTION_REFRESH_MS = 30_000;

export default function App() {
  const { user, authLoading, setUser, handleLogout } = useAuthSession();
  const [nav, setNavState] = useState<NavigationState>(() => parseHash(window.location.hash));
  const [settings, setSettings] = useState<UserSettings>(getStoredSettings());
  const [modules, setModules] = useState<Module[]>(DEFAULT_MODULES);
  const [topBarHidden, setTopBarHidden] = useState(false);
  const lastScrollY = useRef(0);

  const { data: connectionOk } = useSWR('api-connection', checkConnection, {
    refreshInterval: CONNECTION_REFRESH_MS,
    revalidateOnFocus: false,
  });
  const isConnected = connectionOk ?? false;

  const currentTime = useClock();
  const { logs, clearLogs } = useLogs();
  const { chatHistory, setChatHistory, promptInput, setPromptInput, isProcessing, sendPrompt } = useChat();

  // --- Hash router: the browser back button and shared URLs keep working ---
  const setNav = useCallback((next: NavigationState) => {
    setNavState(next);
    window.history.pushState(null, '', serializeNav(next));
  }, []);

  useEffect(() => {
    const handlePopState = () => setNavState(parseHash(window.location.hash));
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  const handleContentScroll = useCallback((e: React.UIEvent<HTMLDivElement>) => {
    const target = e.currentTarget;
    const currentY = target.scrollTop;
    // Hide when scrolling down past 50px, show when scrolling up
    if (currentY > lastScrollY.current && currentY > 50) {
      setTopBarHidden(true);
    } else {
      setTopBarHidden(false);
    }
    lastScrollY.current = currentY;
  }, []);

  useEffect(() => {
    localStorage.setItem('bm_settings', JSON.stringify(settings));
  }, [settings]);

  const toggleAdultContent = () => {
    setSettings(prev => ({ ...prev, adultContentEnabled: !prev.adultContentEnabled }));
    // If disabling and currently viewing adult content, redirect home
    if (settings.adultContentEnabled && (nav.view === AppView.ADULT_ANIME || nav.contentType === 'adult_anime')) {
      setNav({ view: AppView.HOME });
    }
  };

  const handleToggleModule = (id: string) => {
    const target = modules.find(m => m.id === id);
    if (!target) return;
    const enabling = !target.enabled;
    setModules(prev => prev.map(m => (
      m.id === id ? { ...m, enabled: enabling } : { ...m, enabled: false }
    )));
    if (enabling) {
      setNav({ view: AppView.LIVE });
      setChatHistory([{ role: 'model', text: `Canal cambiado a: ${target.name}. ${target.description}` }]);
    }
  };

  const activeSystemInstruction = modules.find(m => m.enabled)?.systemInstruction
    ?? 'You are a helpful AI assistant.';

  const handleSendPrompt = () => sendPrompt(activeSystemInstruction);

  if (authLoading) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-tv-bg text-tv-text">
        Verificando sesión…
      </div>
    );
  }

  if (!user) {
    return (
      <div className="flex flex-col min-h-[100dvh] w-full bg-tv-bg text-tv-text font-sans antialiased selection:bg-tv-focus selection:text-white">
        <div className="ambient-glow"></div>
        <Suspense fallback={<ViewFallback />}>
          <AuthView onLoginSuccess={(session) => {
              setUser(session.user);
              setNav({ view: AppView.HOME });
          }} />
        </Suspense>
      </div>
    );
  }

  return (
    <div className="flex flex-col-reverse md:flex-row h-[100dvh] w-full overflow-hidden bg-tv-bg text-tv-text font-sans antialiased selection:bg-tv-focus selection:text-white">
      {/* Global Background Ambient */}
      <div className="ambient-glow"></div>

      <NavBar currentView={nav.view} setView={(v) => setNav({ view: v })} adultContentEnabled={settings.adultContentEnabled} />

      <main className="flex-1 flex flex-col min-w-0 relative z-10 mb-20 md:mb-0 h-full">
        <TopBar isConnected={isConnected} currentTime={currentTime} hidden={topBarHidden} />
        <div className="flex-1 px-4 md:px-12 pb-24 md:pb-6 overflow-y-auto overflow-x-hidden" onScroll={handleContentScroll}>
            {/* Keyed by view so a crash in one section never leaks into another */}
            <ErrorBoundary key={`${nav.view}:${nav.contentType ?? ''}:${nav.slug ?? ''}`}>
            <Suspense fallback={<ViewFallback />}>
            {nav.view === AppView.HOME && (
                <HomeView
                    isConnected={isConnected}
                    isProcessing={isProcessing}
                    modules={modules}
                    onAction={() => setNav({ view: AppView.LIVE })}
                    onToggleModule={handleToggleModule}
                />
            )}
            {nav.view === AppView.SEARCH && (
                <LiveChatView
                    chatHistory={chatHistory}
                    promptInput={promptInput}
                    setPromptInput={setPromptInput}
                    isProcessing={isProcessing}
                    onSendPrompt={handleSendPrompt}
                />
            )}
            {nav.view === AppView.LIVE && (
                <LiveChatView
                    chatHistory={chatHistory}
                    promptInput={promptInput}
                    setPromptInput={setPromptInput}
                    isProcessing={isProcessing}
                    onSendPrompt={handleSendPrompt}
                />
            )}
            {nav.view === AppView.VOD && (
                <VodView
                    modules={modules}
                    onToggleModule={handleToggleModule}
                />
            )}
            {nav.view === AppView.MOVIES && (
                <ContentGridView
                    contentType="movie"
                    title="Películas"
                    onContentSelect={(slug) => setNav({ view: AppView.DETAIL, contentType: 'movie', slug })}
                />
            )}
            {nav.view === AppView.SERIES && (
                <ContentGridView
                    contentType="series"
                    title="Series"
                    onContentSelect={(slug) => setNav({ view: AppView.DETAIL, contentType: 'series', slug })}
                />
            )}
            {nav.view === AppView.ANIME && (
                <ContentGridView
                    contentType="anime"
                    title="Anime"
                    onContentSelect={(slug) => setNav({ view: AppView.DETAIL, contentType: 'anime', slug })}
                />
            )}
            {nav.view === AppView.ADULT_ANIME && settings.adultContentEnabled && (
                <ContentGridView
                    contentType="adult_anime"
                    title="Adult Anime"
                    onContentSelect={(slug) => setNav({ view: AppView.DETAIL, contentType: 'adult_anime', slug })}
                />
            )}
            {nav.view === AppView.DETAIL && nav.contentType && nav.slug && (
                <ContentDetailView
                    key={`${nav.contentType}:${nav.slug}`}
                    contentType={nav.contentType}
                    slug={nav.slug}
                    onBack={() => setNav({ view: nav.contentType === 'adult_anime' ? AppView.ADULT_ANIME :
                                            nav.contentType === 'anime' ? AppView.ANIME :
                                            nav.contentType === 'series' ? AppView.SERIES : AppView.MOVIES })}
                />
            )}
            {nav.view === AppView.SETTINGS && (
                <div className="space-y-6">
                    <SettingsPanel
                        email={user.email}
                        settings={settings}
                        onToggleAdultContent={toggleAdultContent}
                        onLogout={handleLogout}
                    />
                    <SettingsView
                        logs={logs}
                        onClearLogs={clearLogs}
                    />
                </div>
            )}
            </Suspense>
            </ErrorBoundary>
        </div>
      </main>
    </div>
  );
}
