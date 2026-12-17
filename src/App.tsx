import React, { lazy, Suspense, useState, useEffect, useRef, useCallback } from 'react';
import { Loader2 } from 'lucide-react';
import { NavBar } from './presentation/components/NavBar';
import { TopBar } from './presentation/components/TopBar';
import { ErrorBoundary } from './presentation/components/ErrorBoundary';
import { AppView, LogEntry, Module, ChatMessage, AuthSession, UserSettings, NavigationState } from './core/domain/models';
import { checkConnection, generateStreamResponse } from './infrastructure/services/aiService';
import { DEFAULT_MODULES } from './data/defaultModules';
import { getCurrentUser, getStoredSession, logoutUser, SESSION_EXPIRED_EVENT } from './infrastructure/services/authService';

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

export default function App() {
  const [user, setUser] = useState<AuthSession['user'] | null>(getStoredSession()?.user ?? null);
  const [authLoading, setAuthLoading] = useState(true);
  const [nav, setNav] = useState<NavigationState>({ view: AppView.HOME });
  const [settings, setSettings] = useState<UserSettings>(getStoredSettings());
  const [isConnected, setIsConnected] = useState(false);
  const [currentTime, setCurrentTime] = useState(new Date());
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [modules, setModules] = useState<Module[]>(DEFAULT_MODULES);
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const [promptInput, setPromptInput] = useState('');
  const [isProcessing, setIsProcessing] = useState(false);
  const [topBarHidden, setTopBarHidden] = useState(false);
  const lastScrollY = useRef(0);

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
    const timer = setInterval(() => setCurrentTime(new Date()), 60000);
    checkConnection().then(setIsConnected);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    const savedSession = getStoredSession();
    if (!savedSession) {
      setAuthLoading(false);
      return;
    }

    getCurrentUser()
      .then((verifiedUser) => setUser(verifiedUser))
      .catch(async () => {
        await logoutUser();
        setUser(null);
      })
      .finally(() => setAuthLoading(false));
  }, []);

  useEffect(() => {
    localStorage.setItem('bm_settings', JSON.stringify(settings));
  }, [settings]);

  // Data services fire this on a 401 (expired/invalid token); return to login.
  useEffect(() => {
    const handleSessionExpired = () => setUser(null);
    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);

  const toggleAdultContent = () => {
    setSettings(prev => ({ ...prev, adultContentEnabled: !prev.adultContentEnabled }));
    // If disabling and currently viewing adult content, redirect home
    if (settings.adultContentEnabled && (nav.view === AppView.ADULT_ANIME || nav.contentType === 'adult_anime')) {
      setNav({ view: AppView.HOME });
    }
  };

  const addLog = (level: LogEntry['level'], source: LogEntry['source'], message: string) => {
    setLogs(prev => [...prev, {
      id: Math.random().toString(36).substring(7),
      timestamp: new Date(),
      level,
      source,
      message
    }]);
  };

  const handleToggleModule = (id: string) => {
    setModules(prev => prev.map(m => {
        if (m.id === id) {
            return { ...m, enabled: !m.enabled };
        }
        return { ...m, enabled: false }; 
    }));
    
    const target = modules.find(m => m.id === id);
    if (target && !target.enabled) {
        setNav({ view: AppView.LIVE });
        setChatHistory([{ role: 'model', text: `Switched to channel: ${target.name}. ${target.description}` }]);
    }
  };

  const getActiveSystemInstruction = () => {
    const enabled = modules.find(m => m.enabled);
    return enabled ? enabled.systemInstruction : "You are a helpful AI assistant.";
  };

  const handleSendPrompt = async () => {
    if (!promptInput.trim() || isProcessing) return;
    const prompt = promptInput;
    setPromptInput('');
    setIsProcessing(true);

    const requestHistory: ChatMessage[] = [...chatHistory, { role: 'user', text: prompt }];
    setChatHistory([...requestHistory, { role: 'model', text: '...' }]);
    const systemInstruction = getActiveSystemInstruction();

    try {
      let responseText = '';
      await generateStreamResponse(prompt, systemInstruction, requestHistory, (chunk) => {
        responseText += chunk;
        setChatHistory(prev => {
          const next = [...prev];
          const last = next[next.length - 1];
          if (last?.role === 'model') last.text = responseText;
          return next;
        });
      });
    } catch (error: any) {
      const message = `Error: ${error.message || 'AI unavailable'}`;
      setChatHistory(prev => {
        const next = [...prev];
        const last = next[next.length - 1];
        if (last?.role === 'model' && last.text === '...') last.text = message;
        else next.push({ role: 'model', text: message });
        return next;
      });
    } finally {
      setIsProcessing(false);
    }
  };

  const handleLogout = async () => {
    await logoutUser();
    setUser(null);
  };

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
                    <div className="bg-black/60 backdrop-blur-xl rounded-3xl border border-white/10 p-6 shadow-2xl flex items-center justify-between">
                        <div className="space-y-1">
                            <h2 className="text-xl font-bold text-white tracking-wide">Operative Status</h2>
                            <p className="text-sm text-gray-400 font-light">Logged in as: {user.email}</p>
                        </div>
                        <button 
                            onClick={handleLogout}
                            className="px-6 py-2 bg-red-500/10 hover:bg-red-500/20 text-red-500 border border-red-500/20 rounded-xl transition-all font-bold uppercase tracking-wider text-sm"
                        >
                            Disconnect
                        </button>
                    </div>

                    {/* Adult Content Toggle */}
                    <div className="bg-black/60 backdrop-blur-xl rounded-3xl border border-white/10 p-6 shadow-2xl">
                        <div className="flex items-center justify-between">
                            <div className="space-y-1">
                                <h3 className="text-lg font-bold text-white">Content Preferences</h3>
                                <p className="text-sm text-gray-400 font-light">Manage what content is visible in your navigation.</p>
                            </div>
                        </div>
                        <div className="mt-5 flex items-center justify-between py-3 px-4 bg-white/5 rounded-xl border border-white/5">
                            <div className="flex items-center gap-3">
                                <div className="w-9 h-9 rounded-lg bg-red-500/10 flex items-center justify-center">
                                    <span className="text-lg">🔞</span>
                                </div>
                                <div>
                                    <p className="text-sm font-semibold text-white">Show Adult Content</p>
                                    <p className="text-xs text-gray-500">Enables the Adult Anime category in navigation.</p>
                                </div>
                            </div>
                            <button
                                onClick={toggleAdultContent}
                                className={`relative w-12 h-7 rounded-full transition-colors duration-300 ${
                                    settings.adultContentEnabled ? 'bg-tv-focus' : 'bg-white/10'
                                }`}
                            >
                                <div className={`absolute top-0.5 left-0.5 w-6 h-6 bg-white rounded-full shadow-md transition-transform duration-300 ${
                                    settings.adultContentEnabled ? 'translate-x-5' : 'translate-x-0'
                                }`}></div>
                            </button>
                        </div>
                    </div>

                    <SettingsView
                        logs={logs}
                        onClearLogs={() => setLogs([])}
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