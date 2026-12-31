import { createContext, useContext, useState, useEffect, useRef } from 'react';
import api from '../services/api';

const AuthContext = createContext(null);

const REFRESH_THRESHOLD_SECONDS = 29 * 24 * 60 * 60; // refresh once a token has <29 days left (i.e. >24h old on a 30d token)

const shouldRefreshToken = (jwt) => {
  if (!jwt || typeof jwt !== 'string') return false;
  const parts = jwt.split('.');
  if (parts.length !== 3) return false;
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    const payload = JSON.parse(atob(base64));
    if (typeof payload?.exp !== 'number') return false;
    const remaining = payload.exp - Date.now() / 1000;
    return remaining > 0 && remaining < REFRESH_THRESHOLD_SECONDS;
  } catch {
    return false;
  }
};

export const AuthProvider = ({ children }) => {
  const [token, setToken] = useState(() => localStorage.getItem('token'));
  const [user, setUser] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const skipNextFetchRef = useRef(false);

  const maybeRefreshSession = async (currentToken) => {
    if (!shouldRefreshToken(currentToken) || typeof api.post !== 'function') return;
    try {
      const res = await api.post('/api/auth/refresh');
      const freshToken = res?.data?.access_token;
      if (freshToken && freshToken !== currentToken) {
        localStorage.setItem('token', freshToken);
        skipNextFetchRef.current = true;
        setToken(freshToken);
      }
    } catch {
      // Best-effort sliding refresh; current token is still valid.
    }
  };

  const fetchProfile = async (activeToken = token) => {
    if (!activeToken) return;
    try {
      const res = await api.get('/api/auth/profile');
      setUser(res.data);
      maybeRefreshSession(activeToken);
    } catch (err) {
      console.error('Failed to fetch profile in context', err);
      if (err.response?.status === 401) {
        logout();
      }
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (token) {
      localStorage.setItem('token', token);
      if (skipNextFetchRef.current) {
        skipNextFetchRef.current = false;
        return;
      }
      fetchProfile(token);
    } else {
      localStorage.removeItem('token');
      setUser(null);
      setIsLoading(false);
    }
  }, [token]);

  const login = (newToken) => {
    navigator.storage?.persist?.().catch(() => {});
    setToken(newToken);
  };

  const logout = () => {
    setToken(null);
  };

  return (
    <AuthContext.Provider value={{ token, user, login, logout, isLoading, refreshProfile: fetchProfile }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
