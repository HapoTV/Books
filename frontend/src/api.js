import axios from "axios";

const BACKEND_URL = (process.env.REACT_APP_BACKEND_URL || "").replace(/\/+$/, "");
export const API = `${BACKEND_URL}/api`;

const client = axios.create({ baseURL: API, withCredentials: true });

client.interceptors.request.use((config) => {
  const token = localStorage.getItem("hapo_token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

export function formatApiErrorDetail(detail) {
  if (detail == null) return "Something went wrong. Please try again.";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((e) => (e && typeof e.msg === "string" ? e.msg : JSON.stringify(e)))
      .filter(Boolean)
      .join(" ");
  if (detail && typeof detail.msg === "string") return detail.msg;
  return String(detail);
}

export const zar = (n) =>
  new Intl.NumberFormat("en-ZA", {
    style: "currency",
    currency: "ZAR",
    minimumFractionDigits: 2,
  }).format(Number(n || 0));

export const zarPlain = (n) =>
  new Intl.NumberFormat("en-ZA", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Number(n || 0));

// Build an authenticated logo URL for <img> tags (token via query param). v busts cache on update.
export const entityLogoUrl = (entityId, version) => {
  const token = localStorage.getItem("hapo_token") || "";
  return `${API}/entities/${entityId}/logo?auth=${encodeURIComponent(token)}&v=${encodeURIComponent(version || "")}`;
};

export const brandingLogoUrl = (version) => `${API}/branding/logo?v=${encodeURIComponent(version || "")}`;

export default client;
