export function newId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}
export function client(base: string, token?: () => string) {
  return async function request<T>(path: string, body?: object, method = body ? 'POST' : 'GET'): Promise<T> {
    const response = await fetch(base + '/workbench/' + path, {
      method,
      cache: 'no-store',
      redirect: 'error',
      headers: {
        ...(body ? { 'Idempotency-Key': newId() } : {}),
        ...(token ? {Authorization: 'Bearer ' + token()} : {}),
        'Content-Type': 'application/json',
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!response.ok) throw Error(String(response.status));
    return response.json();
  };
}
export type RequestAPI = ReturnType<typeof client>;
export type Thread = { id: string; title: string };
export type Selection = { label: string; view: string; objectId: string; revision: number };
export type Directory = { items: Thread[]; more: boolean };
