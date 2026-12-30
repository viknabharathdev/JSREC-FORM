import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api } from './api.js';

const SessionContext = createContext(null);

export function SessionProvider({ children }) {
  const [state, set] = useState({ pending: true, actor: null });
  const reload = useCallback(async () => {
    try {
      const { data } = await api('/auth/session');
      set({ pending: false, actor: data });
      return data;
    } catch (error) {
      set({ pending: false, actor: null, error: error.status === 401 ? undefined : error });
      return null;
    }
  }, []);
  useEffect(() => { void reload(); }, [reload]);
  return <SessionContext.Provider value={{
    ...state, reload,
    async login(role, credentials) {
      const { data } = await api('/auth/login/' + role, { method: 'POST', body: credentials });
      set({ actor: data, pending: false });
      return data;
    },
    async logout() {
      await api('/auth/logout', { method: 'POST' });
      set({ actor: null, pending: false });
    },
  }}>{children}</SessionContext.Provider>;
}

export const useSession = () => useContext(SessionContext);
