const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("gst_recon_token");
}

export function setStoredSession(token: string, user: unknown): void {
  if (typeof window === "undefined") return;
  localStorage.setItem("gst_recon_token", token);
  localStorage.setItem("gst_recon_user", JSON.stringify(user));
}

export function clearStoredSession(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem("gst_recon_token");
  localStorage.removeItem("gst_recon_user");
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (res.status === 401 && path !== "/auth/login") {
    clearStoredSession();
    if (typeof window !== "undefined") {
      window.dispatchEvent(new Event("gst-auth-expired"));
    }
  }
  if (!res.ok) {
    const errText = await res.text();
    let message = errText || `HTTP ${res.status}`;
    try {
      const parsed = JSON.parse(errText) as { detail?: string };
      if (parsed && typeof parsed.detail === "string") {
        message = parsed.detail;
      }
    } catch {
      // keep raw text
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export function getApiBaseUrl(): string {
  return API_BASE;
}
