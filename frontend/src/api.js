import { useEffect, useState } from 'react';

const base = '/api/v1';
export const apiPath = path => base + path;

export class RequestError extends Error {
  constructor(response, error) {
    super(error?.message || (response.status === 502 || response.status === 503
      ? 'The site is temporarily unavailable. Try again shortly.' : 'The request could not be completed.'));
    this.status = response.status;
    this.fields = error?.fields ?? {};
  }
}

async function fetchJson(path, options = {}) {
  const response = await fetch(apiPath(path), { credentials: 'same-origin', ...options });
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new RequestError(response, body?.error);
  return body;
}

let csrfRequest;
function csrf() {
  csrfRequest ??= fetchJson('/auth/csrf').then(({ data }) => data.csrf)
    .finally(() => { csrfRequest = null; });
  return csrfRequest;
}

export async function api(path, options = {}) {
  const method = options.method ?? 'GET';
  if (method === 'GET') return fetchJson(path, { signal: options.signal });
  const headers = { 'X-CSRF-Token': await csrf() };
  const binary = options.body instanceof File;
  headers['Content-Type'] = binary ? options.body.type : 'application/json';
  return fetchJson(path, { method, headers, body: binary ? options.body : JSON.stringify(options.body ?? {}) });
}

export function useResource(path, version = 0, pollSeconds = 0) {
  const [state, setState] = useState({ pending: true });
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let fetching = false;
    function load(background = false) {
      if (fetching || (background && (document.hidden || document.querySelector('dialog[open]') ||
          document.activeElement?.matches('input, select, textarea, [contenteditable=true]')))) return;
      fetching = true;
      api(path, { signal: controller.signal })
        .then(result => setState({ ...result, pending: false, path, version }))
        .catch(error => {
          if (error.name !== 'AbortError' && !background) setState({ error, pending: false, path, version });
        })
        .finally(() => { fetching = false; });
    }
    load();
    const timer = pollSeconds ? setInterval(() => load(true), pollSeconds * 1000) : null;
    return () => { controller.abort(); if (timer) clearInterval(timer); };
  }, [path, version, pollSeconds]);
  return !path ? { pending: false } : state.path === path && state.version === version ? state : { pending: true };
}

export const money = value => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' }).format(Number(value ?? 0));
export const eventDate = value => value ? new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata',
}).format(new Date(value)) + ' IST' : '—';
export const calendarDate = value => value ? new Intl.DateTimeFormat('en-IN', {
  day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
}).format(new Date(value + 'T00:00:00Z')) : '—';
