import React, { createContext, useContext, useState, useEffect, useRef, useCallback } from 'react';
import api from '../api';

const AuthContext = createContext(null);

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(() => {
    try {
      const savedUser = localStorage.getItem('user');
      return savedUser ? JSON.parse(savedUser) : null;
    } catch {
      return null;
    }
  });
  const [token, setToken] = useState(() => localStorage.getItem('access_token'));
  const [loading, setLoading] = useState(false);
  const [syncVersions, setSyncVersions] = useState(null);
  const [lastSyncedAt, setLastSyncedAt] = useState(null);

  const lastOverallVersionRef = useRef(null);
  const lastMeSigRef = useRef(null);
  const syncInFlightRef = useRef(false);
  const pendingResyncRef = useRef(false);

  const logout = useCallback(() => {
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('user');
    lastOverallVersionRef.current = null;
    lastMeSigRef.current = null;
    setSyncVersions(null);
    setToken(null);
    setUser(null);
  }, []);

  const refreshUser = useCallback(async () => {
    try {
      const res = await api.get('/accounts/me/');
      if (res.data?.status === 'INACTIVE') {
        logout();
        return null;
      }
      const nextJson = JSON.stringify(res.data);
      const prevJson = localStorage.getItem('user');
      if (nextJson !== prevJson) {
        localStorage.setItem('user', nextJson);
        setUser(res.data);
      }
      return res.data;
    } catch (err) {
      if (err.response && err.response.status === 401) {
        logout();
      } else {
        console.error('Error refreshing user details:', err);
      }
      return null;
    }
  }, [logout]);

  const checkRealtimeSync = useCallback(async () => {
    const savedToken = localStorage.getItem('access_token');
    if (!savedToken) return;
    if (syncInFlightRef.current) {
      pendingResyncRef.current = true;
      return;
    }

    syncInFlightRef.current = true;
    try {
      const res = await api.get('/accounts/sync-version/');
      const data = res.data;
      if (!data) return;

      if (data.account_active === false) {
        logout();
        return;
      }

      setLastSyncedAt(new Date());

      if (lastMeSigRef.current !== null && data.me && data.me !== lastMeSigRef.current) {
        lastMeSigRef.current = data.me;
        await refreshUser();
      } else if (lastMeSigRef.current === null && data.me) {
        lastMeSigRef.current = data.me;
      }

      if (data.version !== lastOverallVersionRef.current) {
        lastOverallVersionRef.current = data.version;
        setSyncVersions(data);
      }
    } catch (err) {
      if (err.response && err.response.status === 401) {
        logout();
      }
    } finally {
      syncInFlightRef.current = false;
      if (pendingResyncRef.current) {
        pendingResyncRef.current = false;
        checkRealtimeSync();
      }
    }
  }, [logout, refreshUser]);

  // Validate existing stored session ONCE on initial app mount only
  // (Prevents double-render flickering when logging in)
  useEffect(() => {
    const savedToken = localStorage.getItem('access_token');
    if (savedToken) {
      refreshUser();
      checkRealtimeSync();
    }
  }, []);

  // Global real-time sync heartbeat (3s visible poll + instant focus & cross-tab updates)
  useEffect(() => {
    if (!token) return;

    checkRealtimeSync();

    const interval = setInterval(() => {
      if (document.visibilityState === 'visible') {
        checkRealtimeSync();
      }
    }, 3000);

    const handleImmediateSync = () => {
      if (document.visibilityState === 'visible') {
        checkRealtimeSync();
      }
    };

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        checkRealtimeSync();
      }
    };

    window.addEventListener('kgf:data-mutated', handleImmediateSync);
    window.addEventListener('focus', handleImmediateSync);
    document.addEventListener('visibilitychange', handleVisibility);

    let bc = null;
    if (typeof BroadcastChannel !== 'undefined') {
      try {
        bc = new BroadcastChannel('kgf_realtime_sync');
        bc.onmessage = () => checkRealtimeSync();
      } catch {
        bc = null;
      }
    }

    return () => {
      clearInterval(interval);
      window.removeEventListener('kgf:data-mutated', handleImmediateSync);
      window.removeEventListener('focus', handleImmediateSync);
      document.removeEventListener('visibilitychange', handleVisibility);
      if (bc) bc.close();
    };
  }, [token, checkRealtimeSync]);

  const login = async (username, password) => {
    const res = await api.post('/accounts/login/', { username, password });
    const { access, refresh, user: userData } = res.data;
    localStorage.setItem('access_token', access);
    localStorage.setItem('refresh_token', refresh);
    localStorage.setItem('user', JSON.stringify(userData));
    lastOverallVersionRef.current = null;
    lastMeSigRef.current = null;
    setToken(access);
    setUser(userData);
    return userData;
  };

  const toggleWorkShift = async (action, gpsCoords = null, notes = '', battery = null) => {
    const payload = { action };
    if (notes) {
      payload.notes = notes;
    }
    if (gpsCoords && gpsCoords.latitude !== undefined && gpsCoords.longitude !== undefined) {
      payload.latitude = gpsCoords.latitude;
      payload.longitude = gpsCoords.longitude;
      payload.accuracy = gpsCoords.accuracy || 10;
    }
    if (battery !== null && battery !== undefined) {
      payload.battery = battery;
    } else if (gpsCoords?.battery_level !== undefined) {
      payload.battery = gpsCoords.battery_level;
    }
    const res = await api.post('/tracking/toggle-work/', payload);
    await refreshUser();
    return res.data;
  };

  const value = {
    user,
    token,
    loading,
    syncVersions,
    lastSyncedAt,
    checkRealtimeSync,
    login,
    logout,
    refreshUser,
    toggleWorkShift,
    isAdmin: user?.role === 'ADMIN' || user?.is_superuser,
    isCoordinator: user?.role === 'COORDINATOR',
    isSalesExecutive: user?.role === 'SALES_EXECUTIVE',
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};

export default AuthContext;
