import React, { createContext, useContext, useEffect, useState, useCallback } from "react";
import client from "../api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null); // null = checking, false = logged out, object = logged in
  const [entities, setEntities] = useState([]);
  const [activeEntityId, setActiveEntityId] = useState(
    () => localStorage.getItem("hapo_entity") || null
  );

  const loadEntities = useCallback(async () => {
    const { data } = await client.get("/entities");
    setEntities(data);
    setActiveEntityId((prev) => {
      const valid = data.find((e) => e.id === prev);
      const next = valid ? prev : data[0]?.id || null;
      if (next) localStorage.setItem("hapo_entity", next);
      return next;
    });
    return data;
  }, []);

  const bootstrap = useCallback(async () => {
    try {
      const { data } = await client.get("/auth/me");
      setUser(data);
      await loadEntities();
    } catch {
      setUser(false);
    }
  }, [loadEntities]);

  useEffect(() => {
    bootstrap();
  }, [bootstrap]);

  const login = async (email, password) => {
    const { data } = await client.post("/auth/login", { email, password });
    if (data.twofa_required) return { twofa_required: true, email: data.email };
    if (data.access_token) localStorage.setItem("hapo_token", data.access_token);
    setUser(data);
    await loadEntities();
    return { twofa_required: false };
  };

  const verify2fa = async (email, code) => {
    const { data } = await client.post("/auth/2fa/verify", { email, code });
    if (data.access_token) localStorage.setItem("hapo_token", data.access_token);
    setUser(data);
    await loadEntities();
  };

  const register = async (email, password, full_name) => {
    const { data } = await client.post("/auth/register", { email, password, full_name });
    if (data.access_token) localStorage.setItem("hapo_token", data.access_token);
    setUser(data);
    await loadEntities();
  };

  const logout = async () => {
    try {
      await client.post("/auth/logout");
    } catch {}
    localStorage.removeItem("hapo_token");
    setUser(false);
    setEntities([]);
  };

  const switchEntity = (id) => {
    setActiveEntityId(id);
    localStorage.setItem("hapo_entity", id);
  };

  const activeEntity = entities.find((e) => e.id === activeEntityId) || null;

  useEffect(() => {
    const brand = activeEntity?.brand_color || "#002FA7";
    document.documentElement.style.setProperty("--brand", brand);
  }, [activeEntity]);

  return (
    <AuthContext.Provider
      value={{ user, entities, activeEntity, activeEntityId, login, register, verify2fa, logout, switchEntity, loadEntities }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
