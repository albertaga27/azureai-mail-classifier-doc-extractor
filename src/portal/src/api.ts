import { useEffect, useState } from 'react';

export class ApiError extends Error {
  constructor(public status: number, message: string, public loginUrl?: string) { super(message); }
}

let csrf: string | null = null;
const commands = new Map<string, string>();

export function setCsrf(value: string | null) { csrf = value; }

export async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set('Content-Type', 'application/json');
  if (init.method === 'POST' && csrf) headers.set('X-CSRF-Token', csrf);
  const response = await fetch(path, { ...init, headers, credentials: 'same-origin', redirect: 'error' });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = typeof body.detail === 'string' ? body.detail : response.status === 422 ? 'Check the submitted values and try again.' : 'The request could not be completed.';
    throw new ApiError(response.status, detail, body.loginUrl);
  }
  return response;
}

export async function json<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await request(path, init)).json() as Promise<T>;
}

export function command<T>(path: string, payload: Record<string, unknown>, idempotent = true): Promise<T> {
  const key = JSON.stringify([path, payload]);
  if (idempotent && !commands.has(key)) {
    if (commands.size >= 128) commands.delete(commands.keys().next().value!);
    commands.set(key, crypto.randomUUID());
  }
  return json<T>(path, { method: 'POST', body: JSON.stringify(idempotent ? { ...payload, event_id: commands.get(key) } : payload) });
}

export async function download(path: string, filename: string) {
  const response = await request(path);
  const url = URL.createObjectURL(await response.blob());
  const anchor = Object.assign(document.createElement('a'), { href: url, download: filename });
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function useResource<T>(path: string | null, revision: number = 0, poll = false) {
  const [state, setState] = useState<{ path: string | null; data: T | null; loading: boolean; error: Error | null }>({ path: null, data: null, loading: false, error: null });
  useEffect(() => {
    if (!path) { setState({ path: null, data: null, loading: false, error: null }); return; }
    const controller = new AbortController();
    let active = true;
    let pending = false;
    setState(previous => ({ path, data: previous.path === path ? previous.data : null, loading: true, error: null }));
    const load = async () => {
      if (pending) return;
      pending = true;
      try {
        const data = await json<T>(path, { signal: controller.signal });
        if (active) setState({ path, data, loading: false, error: null });
      } catch (error) {
        if (active && !controller.signal.aborted) setState(previous => ({ ...previous, loading: false, error: error instanceof Error ? error : new Error('Request failed') }));
      } finally { pending = false; }
    };
    void load();
    const timer = poll ? setInterval(() => { if (document.visibilityState === 'visible') void load(); }, 5000) : undefined;
    return () => { active = false; controller.abort(); clearInterval(timer); };
  }, [path, revision, poll]);
  return state.path === path ? state : { path, data: null, error: null, loading: Boolean(path) };
}

export const segment = encodeURIComponent;
export const label = (value: string) => value.replaceAll('_', ' ').replace(/\b\w/g, letter => letter.toUpperCase());
export const date = (value: string | null | undefined) => value ? new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) : 'Not recorded';