import axios from "axios";

export const api = axios.create({
  baseURL: "",
  // The candidate session now travels as an httpOnly cookie set by the
  // backend (see backend/app/routers/auth.py) instead of a token read out of
  // localStorage, so the browser needs to actually send it with every request.
  withCredentials: true,
});

api.interceptors.request.use((config) => {
  if (typeof window !== "undefined") {
    const isRecruiterRoute = window.location.pathname.startsWith("/admin") ||
      (window.location.pathname.startsWith("/report/") && new URLSearchParams(window.location.search).get("admin") === "1");
    // The demo recruiter/admin session is unchanged: it still lives in
    // localStorage and is sent as an explicit Bearer header. The candidate
    // session needs no header at all -- the httpOnly cookie above is attached
    // automatically by the browser.
    if (isRecruiterRoute) {
      const adminToken = localStorage.getItem("admin_access_token");
      if (adminToken) config.headers.Authorization = `Bearer ${adminToken}`;
    }
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (typeof window !== "undefined" && error?.response?.status === 401) {
      localStorage.removeItem("user");
      if (window.location.pathname.startsWith("/admin")) {
        // Recruiter token expired/invalid: drop it and reload once so the
        // admin page fetches a fresh one (guarded to avoid reload loops).
        localStorage.removeItem("admin_access_token");
        localStorage.removeItem("admin_user");
        try {
          if (!sessionStorage.getItem("admin_token_retry")) {
            sessionStorage.setItem("admin_token_retry", "1");
            window.location.reload();
          }
        } catch {}
      } else {
        // Best-effort: clear the httpOnly cookie server-side too. Not awaited
        // -- the redirect below shouldn't wait on it.
        api.post("/api/auth/logout").catch(() => {});
        window.location.href = "/login";
      }
    }
    return Promise.reject(error);
  }
);

export interface UserOut {
  id: string;
  full_name: string;
  email: string;
  college?: string;
  branch?: string;
  is_admin: boolean;
}

export function saveSession(user: UserOut) {
  // No token to store: the backend already set it as an httpOnly cookie
  // (register/login/claim-invitation), which JS can't read anyway. Only the
  // non-sensitive user profile is kept client-side, for display purposes.
  localStorage.setItem("user", JSON.stringify(user));
}

export function saveAdminSession(token: string, user: UserOut) {
  localStorage.setItem("admin_access_token", token);
  localStorage.setItem("admin_user", JSON.stringify(user));
}

export function getAdminSessionUser(): UserOut | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem("admin_user");
  return raw ? JSON.parse(raw) : null;
}

export function getSessionUser(): UserOut | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem("user");
  return raw ? JSON.parse(raw) : null;
}

export function clearSession() {
  localStorage.removeItem("user");
  api.post("/api/auth/logout").catch(() => {});
}

export function resolveAudioUrl(path: string): string {
  if (!path) return "";
  const base = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8200";
  return path.startsWith("http") ? path : `${base}${path}`;
}
