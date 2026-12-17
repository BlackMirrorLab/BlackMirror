import { useCallback, useEffect, useState } from 'react';
import { AuthSession } from '../domain/models';
import {
  getCurrentUser,
  getStoredSession,
  logoutUser,
  SESSION_EXPIRED_EVENT,
} from '../../infrastructure/services/authService';

/**
 * Owns the authenticated user lifecycle: session restore on mount,
 * verification against the API, and auto-return to login on a 401
 * dispatched by the data services.
 */
export const useAuthSession = () => {
  const [user, setUser] = useState<AuthSession['user'] | null>(getStoredSession()?.user ?? null);
  const [authLoading, setAuthLoading] = useState(true);

  useEffect(() => {
    const savedSession = getStoredSession();
    if (!savedSession) {
      setAuthLoading(false);
      return;
    }

    getCurrentUser()
      .then(setUser)
      .catch(async () => {
        await logoutUser();
        setUser(null);
      })
      .finally(() => setAuthLoading(false));
  }, []);

  useEffect(() => {
    const handleSessionExpired = () => setUser(null);
    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);

  const handleLogout = useCallback(async () => {
    await logoutUser();
    setUser(null);
  }, []);

  return { user, authLoading, setUser, handleLogout };
};
