import React, { createContext, useContext, useEffect, useMemo, useState } from 'react';
import type { PublicUser } from '../api/contracts';
import { api, clearAccessToken, getAccessToken, onAuthExpired, saveAccessToken } from '../api/client';

interface AuthContextValue {
  user: PublicUser | null;
  accessToken: string | null;
  loading: boolean;
  error: string | null;
  login(email: string, password: string): Promise<void>;
  register(username: string, email: string, password: string): Promise<void>;
  logout(): Promise<void>;
  clearError(): void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const AuthProvider: React.FC<React.PropsWithChildren> = ({ children }) => {
  const [user, setUser] = useState<PublicUser | null>(null);
  const [accessToken, setAccessToken] = useState<string | null>(() => getAccessToken());
  const [loading, setLoading] = useState(() => getAccessToken() !== null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const token = getAccessToken();
    if (!token) {
      return;
    }
    api.currentUser()
      .then(current => {
        if (alive) setUser(current);
      })
      .catch(() => {
        if (alive) {
          clearAccessToken(false);
          setAccessToken(null);
          setUser(null);
        }
      })
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, []);

  useEffect(() => onAuthExpired(() => {
    setAccessToken(null);
    setUser(null);
    setError('Your session expired. Please sign in again.');
  }), []);

  useEffect(() => {
    const handleStorage = (event: StorageEvent) => {
      if (event.key !== 'krikbuzz.accessToken') return;
      setAccessToken(event.newValue);
      if (!event.newValue) setUser(null);
      else api.currentUser().then(setUser).catch(() => {
        clearAccessToken(false);
        setAccessToken(null);
        setUser(null);
      });
    };
    window.addEventListener('storage', handleStorage);
    return () => window.removeEventListener('storage', handleStorage);
  }, []);

  const applyTokenResponse = (response: Awaited<ReturnType<typeof api.login>>) => {
    saveAccessToken(response.access_token);
    setAccessToken(response.access_token);
    setUser(response.user);
    setError(null);
  };

  const value = useMemo<AuthContextValue>(() => ({
    user,
    accessToken,
    loading,
    error,
    async login(email, password) {
      try {
        const response = await api.login(email, password);
        applyTokenResponse(response);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : 'Sign in failed.');
        throw reason;
      }
    },
    async register(username, email, password) {
      try {
        const response = await api.register(username, email, password);
        applyTokenResponse(response);
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : 'Account creation failed.');
        throw reason;
      }
    },
    async logout() {
      try {
        if (getAccessToken()) await api.logout();
      } finally {
        clearAccessToken();
        setAccessToken(null);
        setUser(null);
        setError(null);
      }
    },
    clearError() { setError(null); },
  }), [user, accessToken, loading, error]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider');
  return context;
}
