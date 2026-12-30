import { invoke } from "@tauri-apps/api/core";

export type Settings = {
  theme: "system" | "light" | "dark";
  language: "system" | "en" | "sv";
};

export type Project = { id: string; goal: string; created_at: string; updated_at: string };

export type Hardware = {
  os: string;
  os_version: string;
  arch: string;
  cpu: string | null;
  cpu_cores: number | null;
  memory_total: number;
  memory_available: number;
  gpu: {
    name: string;
    cores: number | null;
    backend: string | null;
    unified_memory: boolean;
  } | null;
  disk_total: number;
  disk_free: number;
};

export type Health = {
  status: string;
  database_version: number;
  data_dir: string;
  leftovers_stopped: number;
};

/** What the shell reports when the backend cannot start. */
export type StartError = { code: string; detail: string; log: string };

type Connection = { url: string; token: string };

export function isStartError(error: unknown): error is StartError {
  return typeof error === "object" && error !== null && "code" in error && "log" in error;
}

let connection: Promise<Connection> | null = null;

/** The shell starts the backend if needed and returns its address. */
function connect(): Promise<Connection> {
  connection ??= invoke<Connection>("connect").catch((error) => {
    connection = null;
    throw error;
  });
  return connection;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const send = async () => {
    const { url, token } = await connect();
    return fetch(url + path, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  };
  let response: Response;
  try {
    response = await send();
  } catch (error) {
    // The backend may have stopped. Ask the shell for a new one, then try once more.
    // A POST is not repeated, because the first attempt may have been saved.
    if (isStartError(error)) throw error;
    connection = null;
    if (method === "POST") throw error;
    response = await send();
  }
  if (!response.ok) throw new Error(`${method} ${path}: ${response.status}`);
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const api = {
  health: () => request<Health>("GET", "/health"),
  hardware: () => request<Hardware>("GET", "/hardware"),
  settings: () => request<Settings>("GET", "/settings"),
  saveSettings: (settings: Settings) => request<Settings>("PUT", "/settings", settings),
  projects: () => request<Project[]>("GET", "/projects"),
  createProject: (goal: string) => request<Project>("POST", "/projects", { goal }),
  deleteProject: (id: string) => request<void>("DELETE", `/projects/${id}`),
};
