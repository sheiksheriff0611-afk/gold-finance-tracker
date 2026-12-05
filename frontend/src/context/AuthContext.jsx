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
  const [locationPromptOpen, setLocationPromptOpen] = useState(false);
  const [gpsPermissionState, setGpsPermissionState] = useState('CHECKING');
  const [sharingLocation, setSharingLocation] = useState(false);
  const [locationSharingError, setLocationSharingError] = useState('');
  const [lastLocationSharedAt, setLastLocationSharedAt] = useState(null);

  const lastOverallVersionRef = useRef(null);
  const lastMeSigRef = useRef(null);
  const syncInFlightRef = useRef(false);
  const pendingResyncRef = useRef(false);

  const notifyRealtimeChange = useCallback(() => {
    try {
      window.dispatchEvent(new Event('kgf:data-mutated'));
      if (typeof BroadcastChannel !== 'undefined') {
        const bc = new BroadcastChannel('kgf_realtime_sync');
        bc.postMessage({ ts: Date.now() });
        bc.close();
      }
    } catch {
      // ignore broadcast errors
    }
  }, []);

  const logout = useCallback(() => {
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('user');
    sessionStorage.removeItem('kgf_loc_prompt_dismissed');
    lastOverallVersionRef.current = null;
    lastMeSigRef.current = null;
    setSyncVersions(null);
    setLocationPromptOpen(false);
    setLocationSharingError('');
    setLastLocationSharedAt(null);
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

  const readBatteryPercent = useCallback(async () => {
    try {
      if ('getBattery' in navigator) {
        const battery = await navigator.getBattery();
        return Math.round(battery.level * 100);
      }
    } catch {
      // ignore unsupported battery API
    }
    return null;
  }, []);

  const sendLocationPing = useCallback(async (coords, activityType = 'PERIODIC_PING', notes = '') => {
    const battery = await readBatteryPercent();
    await api.post('/tracking/ping/', {
      latitude: coords.latitude,
      longitude: coords.longitude,
      accuracy: coords.accuracy || 10.0,
      battery,
      activity_type: activityType,
      notes,
    });
    setLastLocationSharedAt(new Date());
    setGpsPermissionState('GRANTED');
    setLocationSharingError('');
  }, [readBatteryPercent]);

  const requestAndShareLocation = useCallback(() => {
    return new Promise((resolve) => {
      if (!('geolocation' in navigator)) {
        setGpsPermissionState('UNAVAILABLE');
        setLocationSharingError('GPS / Location is not supported on this browser or device.');
        resolve(false);
        return;
      }

      setSharingLocation(true);
      setLocationSharingError('');

      navigator.geolocation.getCurrentPosition(
        async (position) => {
          try {
            await sendLocationPing(
              {
                latitude: position.coords.latitude,
                longitude: position.coords.longitude,
                accuracy: position.coords.accuracy,
              },
              'LOGIN_SHARE',
              'Location turned on by Sales Executive and shared with Coordinator & Admin'
            );
            await refreshUser();
            notifyRealtimeChange();
            sessionStorage.setItem('kgf_loc_prompt_dismissed', '1');
            setLocationPromptOpen(false);
            resolve(true);
          } catch (err) {
            setLocationSharingError(err.response?.data?.error || 'Could not save location to server. Please try again.');
            resolve(false);
          } finally {
            setSharingLocation(false);
          }
        },
        (err) => {
          setSharingLocation(false);
          if (err.code === 1) {
            setGpsPermissionState('DENIED');
            setLocationSharingError(
              'Location permission was blocked. Click the lock / site settings icon near the browser address bar, set Location to "Allow", and click Turn On Location again.'
            );
          } else if (err.code === 2) {
            setLocationSharingError('Unable to detect GPS location. Please enable Location / GPS on your device and try again.');
          } else {
            setLocationSharingError('Location request timed out. Move to an open area or check device GPS settings and retry.');
          }
          resolve(false);
        },
        { enableHighAccuracy: true, timeout: 12000, maximumAge: 10000 }
      );
    });
  }, [sendLocationPing, refreshUser, notifyRealtimeChange]);

  const stopLocationSharing = useCallback(async () => {
    try {
      await api.post('/tracking/ping/', { latitude: null, longitude: null });
      await refreshUser();
      notifyRealtimeChange();
    } catch (err) {
      console.error('Error disabling location share:', err);
    }
  }, [refreshUser, notifyRealtimeChange]);

  const dismissLocationPrompt = useCallback(() => {
    sessionStorage.setItem('kgf_loc_prompt_dismissed', '1');
    setLocationPromptOpen(false);
  }, []);

  // Track browser geolocation permission status
  useEffect(() => {
    if (!('geolocation' in navigator)) {
      setGpsPermissionState('UNAVAILABLE');
      return;
    }
    if (navigator.permissions && navigator.permissions.query) {
      navigator.permissions.query({ name: 'geolocation' }).then((result) => {
        setGpsPermissionState(result.state.toUpperCase());
        result.onchange = () => {
          setGpsPermissionState(result.state.toUpperCase());
        };
      }).catch(() => {
        setGpsPermissionState('PROMPT');
      });
    } else {
      setGpsPermissionState('PROMPT');
    }
  }, []);

  // Show turn-on-location prompt when Sales Executive has an active session without GPS shared yet
  useEffect(() => {
    if (!token || !user) return;
    if (user.role === 'SALES_EXECUTIVE') {
      const dismissed = sessionStorage.getItem('kgf_loc_prompt_dismissed') === '1';
      if (!user.gps_enabled && !dismissed) {
        setLocationPromptOpen(true);
      }
    } else {
      setLocationPromptOpen(false);
    }
  }, [token, user?.id, user?.role, user?.gps_enabled]);

  // Global live location sharing loop for Sales Executives whenever location sharing or shift is enabled
  useEffect(() => {
    if (!token || user?.role !== 'SALES_EXECUTIVE') return;
    if (!user?.gps_enabled && !user?.is_working) return;
    if (!('geolocation' in navigator)) return;

    const pushBackgroundPing = () => {
      if (document.visibilityState !== 'visible') return;
      navigator.geolocation.getCurrentPosition(
        async (position) => {
          try {
            await sendLocationPing(
              {
                latitude: position.coords.latitude,
                longitude: position.coords.longitude,
                accuracy: position.coords.accuracy,
              },
              user?.is_working ? 'PERIODIC_PING' : 'LIVE_SHARE',
              user?.is_working ? 'Active shift telemetry' : 'Live shared location'
            );
          } catch {
            // silent retry on next interval
          }
        },
        (err) => {
          if (err.code === 1) {
            setGpsPermissionState('DENIED');
          }
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 15000 }
      );
    };

    pushBackgroundPing();
    const interval = setInterval(pushBackgroundPing, 20000);
    return () => clearInterval(interval);
  }, [token, user?.role, user?.gps_enabled, user?.is_working, sendLocationPing]);

  const login = async (username, password) => {
    const res = await api.post('/accounts/login/', { username, password });
    const { access, refresh, user: userData } = res.data;
    localStorage.setItem('access_token', access);
    localStorage.setItem('refresh_token', refresh);
    localStorage.setItem('user', JSON.stringify(userData));
    sessionStorage.removeItem('kgf_loc_prompt_dismissed');
    lastOverallVersionRef.current = null;
    lastMeSigRef.current = null;
    setToken(access);
    setUser(userData);
    if (userData?.role === 'SALES_EXECUTIVE') {
      setLocationPromptOpen(true);
    } else {
      setLocationPromptOpen(false);
    }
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
    locationPromptOpen,
    setLocationPromptOpen,
    dismissLocationPrompt,
    gpsPermissionState,
    sharingLocation,
    locationSharingError,
    lastLocationSharedAt,
    requestAndShareLocation,
    stopLocationSharing,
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
