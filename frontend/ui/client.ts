export function newId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}
export function client(base: string, token?: () => string) {
  async function request<T>(path: string, body?: object, method = body ? 'POST' : 'GET'): Promise<T> {
    const response = await fetch(base + '/workbench/' + path, {
      method,
      cache: 'no-store',
      redirect: 'error',
      headers: {
        ...(body ? { 'Idempotency-Key': newId() } : {}),
        ...(token ? { Authorization: 'Bearer ' + token() } : {}),
        'Content-Type': 'application/json',
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!response.ok) {
      const detail = path.startsWith('inbox/') ? (await response.json().catch(() => null))?.detail : null;
      throw Object.assign(Error(String(response.status)), {
        detail: typeof detail === 'string' ? detail : undefined,
      });
    }
    return response.json();
  }
  // An optional stream method preserves compatibility with existing callable clients.
  request.inboxEvents = (cursor: string, signal: AbortSignal) =>
    fetch(base + '/workbench/inbox/events?cursor=' + encodeURIComponent(cursor), {
      signal,
      cache: 'no-store',
      redirect: 'error',
      headers: { Accept: 'text/event-stream', ...(token ? { Authorization: 'Bearer ' + token() } : {}) },
    });
  request.inboxArtifact = async (id: string, artifact: string) => {
    const url =
      base + '/workbench/inbox/' + encodeURIComponent(id) + '/artifacts/' + encodeURIComponent(artifact);
    const r = await fetch(url, {
      cache: 'no-store',
      redirect: 'error',
      headers: token ? { Authorization: 'Bearer ' + token() } : {},
    });
    if (!r.ok || r.headers.get('content-type')?.split(';')[0] !== 'application/octet-stream')
      throw Error(String(r.status));
    return r.blob();
  };
  return request;
}
export type RequestAPI = {
  <T>(path: string, body?: object, method?: string): Promise<T>;
  inboxArtifact?: (id: string, artifact: string) => Promise<Blob>;
  inboxEvents?: (cursor: string, signal: AbortSignal) => Promise<Response>;
};
export type Thread = { id: string; title: string };
export type Selection = { label: string; view: string; objectId: string; revision: number };
export type Directory = { items: Thread[]; more: boolean };
