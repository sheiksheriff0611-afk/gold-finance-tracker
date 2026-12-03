import { useEffect, useRef } from 'react';
import { useAuth } from '../context/AuthContext';

/**
 * Invokes `onUpdate` silently whenever any of the specified real-time sync domains
 * change on the backend (e.g. from Admin changes, another browser tab, or another device).
 * Does NOT fire on initial mount, preventing duplicate requests or loading spinner flashes.
 */
export const useRealtimeSync = (domains, onUpdate) => {
  const { syncVersions } = useAuth();
  const callbackRef = useRef(onUpdate);
  const lastSigsRef = useRef({});
  const initializedRef = useRef(false);

  useEffect(() => {
    callbackRef.current = onUpdate;
  }, [onUpdate]);

  useEffect(() => {
    if (!syncVersions) return;

    if (!initializedRef.current) {
      const initial = {};
      domains.forEach((d) => {
        initial[d] = syncVersions[d];
      });
      lastSigsRef.current = initial;
      initializedRef.current = true;
      return;
    }

    let changed = false;
    domains.forEach((d) => {
      const nextVal = syncVersions[d];
      if (nextVal !== undefined && lastSigsRef.current[d] !== nextVal) {
        lastSigsRef.current[d] = nextVal;
        changed = true;
      }
    });

    if (changed && callbackRef.current) {
      callbackRef.current();
    }
  }, [syncVersions, domains.join('|')]);
};

export default useRealtimeSync;
