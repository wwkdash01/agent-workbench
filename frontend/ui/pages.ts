// A deployment owns this registry. Never accept a target origin supplied by an
// assistant, a query parameter or a browser message.
type Site = {
  view: string;
  title: string;
  origin: string;
  pathTemplate: string;
  openMode: 'embed' | 'browser';
};
export type Target = { url: string; route: string; name: string; embed: boolean };
const safeId = /^[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}$/;
function readSites(): Site[] {
  try {
    const values: Site[] = JSON.parse(import.meta.env.VITE_WORKBENCH_PAGES || '[]');
    return values.filter((s) => {
      const u = new URL(s.origin);
      return (
        u.origin === s.origin &&
        u.origin !== location.origin &&
        (u.protocol === 'https:' ||
          (u.protocol === 'http:' && ['127.0.0.1', 'localhost'].includes(u.hostname))) &&
        safeId.test(s.view) &&
        typeof s.title === 'string' &&
        !!s.title &&
        ['browser', 'embed'].includes(s.openMode) &&
        /^\/(?:[a-zA-Z0-9_-]+\/)*(?:[a-zA-Z0-9_-]+|\{id\})?$/.test(s.pathTemplate)
      );
    });
  } catch {
    return [];
  }
}
export const sites = readSites();

export function target(view: string, id: string): Target | undefined {
  const site = sites.find((s) => s.view === view);
  if (!site || (site.pathTemplate.includes('{id}') ? !safeId.test(id) : !!id)) return;
  const url = new URL(site.pathTemplate.replace('{id}', encodeURIComponent(id)), site.origin);
  return {
    url: url.href,
    route: '/workspace/' + view + (id ? '?id=' + encodeURIComponent(id) : ''),
    name: site.title + (id ? ' · ' + id : ''),
    embed: site.openMode === 'embed',
  };
}

export function resolvePage(raw: string): Target | undefined {
  try {
    const url = new URL(raw);
    if (url.origin === location.origin && !url.username && !url.password && !url.hash) return platformPage(url.pathname + url.search);
    if (url.search || url.hash || url.username || url.password) return;
    for (const site of sites) {
      if (url.origin !== site.origin) continue;
      const to = target(
        site.view,
        site.pathTemplate.includes('{id}') ? url.pathname.split('/').pop() || '' : ''
      );
      if (to?.url === url.href) return to;
    }
  } catch {
    return;
  }
}
export function external(path: string, search: string) {
  if (path.startsWith('/workspace/platform/')) return platformPage(path.slice('/workspace/platform'.length) + search);
  const params = new URLSearchParams(search);
  if ([...params.keys()].some((k) => k !== 'id') || params.getAll('id').length > 1) return;
  return target(path.slice('/workspace/'.length), params.get('id') || '');
}

// Trusted same-site deployments only. No arbitrary iframe origins or OAuth routes.
export function platformPage(path: string): Target | undefined {
  if (import.meta.env.VITE_WORKBENCH_PLATFORM_TABS !== '1') return;
  const work = /^\/workforce\/work(?:\?work_id=([\w-]{1,128})&round=([1-9]\d{0,8})|\?follow=([\w-]{16,96}))?$/.exec(path);
  const run = /^\/dios\/access\/runs\/([\w-]{1,128})$/.exec(path);
  const agent = /^\/dios\/access\/targets\/([\w-]{1,128})(?:\?follow=[\w-]{16,96})?$/.exec(path);
  if (!work && !run && !agent && path !== '/dios/access/grants') return;
  const name = work ? (work[1] ? '工作 · ' + work[1].slice(-8) + ' #' + work[2] :
    work[3] ? '跟随工作 · ' + work[3].slice(-5) : 'No.N1 工作') :
    run ? '运行 · ' + run[1].slice(-8) : agent ? '配置 · ' + agent[1] : 'DiOS 授权';
  return {name, url: location.origin + path, route: '/workspace/platform' + path, embed: true};
}

// Native No.N1 owns work and questions in an OIDC deployment.
export const nativeWork = import.meta.env.VITE_WORKBENCH_NATIVE_NON1 === '1'
  ? platformPage('/workforce/work') : undefined;
