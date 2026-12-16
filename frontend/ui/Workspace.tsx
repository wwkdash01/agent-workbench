import { Activity, useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, useLocation, useNavigate, type Location } from 'react-router-dom';
import { Dropdown, Modal, Input, message } from 'antd';
import {
  CloseOutlined,
  PlusOutlined,
  ExportOutlined,
  CopyOutlined,
  ExpandOutlined,
  CompressOutlined,
  GlobalOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { useSession } from "./context";
import { external, nativeWork, platformPage, resolvePage, sites, target, type Target } from './pages';

type Tab = { id: string; location: Location; label: string; site?: Target };
type Props = {
  storage: string;
  changed: Set<string>;
  allowed: (route: string) => boolean;
  renderPage: (location: Location) => ReactNode;
  describe: (location: Location) => { label: string; id: string };
  full: boolean;
  expand: () => void;
  picker: boolean;
  openPicker: () => void;
  closePicker: () => void;
  links: { key: string; label: string; icon: ReactNode }[];
};
function copy(url: string) {
  if (!navigator.clipboard) return window.prompt('复制链接', url);
  navigator.clipboard
    .writeText(url)
    .then(() => message.success('链接已复制'))
    .catch(() => window.prompt('复制链接', url));
}
function Outside({ site, active }: { site: Target; active: boolean }) {
  const [version, reload] = useState(0);
  const frame = useRef<HTMLIFrameElement>(null);
  const origin = new URL(site.url).origin;
  useEffect(() => {
    const node = frame.current;
    if (!node) return;
    const notify = () => node.contentWindow?.postMessage({
      type: 'workbench.visibility', visible: active && !document.hidden
    }, origin);
    notify();
    node.addEventListener('load', notify);
    document.addEventListener('visibilitychange', notify);
    return () => {
      node.removeEventListener('load', notify);
      document.removeEventListener('visibilitychange', notify);
    };
  }, [active, origin, version]);
  return (
    <section className="aw-external">
      <div>
        <GlobalOutlined />
        <span title={site.url}>{site.url}</span>
        <button aria-label="刷新网页" onClick={() => reload((v) => v + 1)}>
          <ReloadOutlined />
        </button>
        <button title="复制网页原链" onClick={() => copy(site.url)}>
          <CopyOutlined />
        </button>
        <a href={site.url} target="_blank" rel="noopener noreferrer">
          <ExportOutlined /> 在浏览器打开
        </a>
      </div>
      {site.embed ? (
        <iframe
          ref={frame}
          key={version}
          src={site.url}
          title={site.name}
          referrerPolicy="no-referrer"
          sandbox="allow-scripts allow-same-origin allow-forms allow-downloads allow-popups"
        />
      ) : (
        <p>
          此网站需要独立窗口。
          <a href={site.url} target="_blank" rel="noopener noreferrer">
            打开 {site.name}
          </a>
        </p>
      )}
    </section>
  );
}
const href = (loc: Location) => loc.pathname + loc.search + loc.hash;
export default function Workspace({
  storage,
  changed,
  allowed,
  renderPage,
  describe,
  full,
  expand,
  picker,
  openPicker,
  closePicker,
  links,
}: Props) {
  const { go } = useSession();
  const location = useLocation(),
    navigate = useNavigate();
  function make(loc: Location): Tab {
    if (nativeWork && ['/workbench/inbox', '/workbench/deliveries'].includes(loc.pathname)) {
      return {id:nativeWork.route, location:{...loc, pathname:nativeWork.route, search:''}, site:nativeWork, label:nativeWork.name};
    }
    if (loc.pathname.startsWith('/workspace/')) {
      const site = external(loc.pathname, loc.search);
      return { id: href(loc), location: loc, site, label: site?.name || '地址不可用' };
    }
    return { ...describe(loc), location: loc };
  }
  const current = make(location);
  const [tabs, setTabs] = useState<Tab[]>(() => {
    try {
      const saved: string[] = JSON.parse(sessionStorage.getItem(storage) || '[]');
      return saved.flatMap((route, i) => {
        const u = new URL(route, window.location.origin);
        if (u.origin !== window.location.origin || !allowed(route) || u.pathname === '/workbench/chat')
          return [];
        const t = make({
          ...location,
          pathname: u.pathname,
          search: u.search,
          hash: u.hash,
          key: 'tab-' + i,
          state: null,
        });
        return [t];
      });
    } catch {
      return [];
    }
  });
  const [raw, setRaw] = useState('');
  const site = resolvePage(raw.trim());
  const scroll = useRef<HTMLAnchorElement>(null);
  const open = ['/', '/workbench/chat'].includes(location.pathname)
    ? tabs
    : tabs.some((t) => t.id === current.id)
      ? tabs.map((t) => (t.id === current.id ? current : t))
      : [...tabs, current];
  const snapshot = open.map((t) => href(t.location));
  const signature = JSON.stringify(snapshot);
  if (signature !== JSON.stringify(tabs.map((t) => href(t.location)))) setTabs(open);
  const savedUrls = JSON.stringify(snapshot.filter(allowed));
  useEffect(() => {
    sessionStorage.setItem(storage, savedUrls);
    scroll.current?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [savedUrls, storage, signature, current.id]);
  useEffect(() => {
    function warn(event: BeforeUnloadEvent) {
      if (changed.size) {
        event.preventDefault();
        event.returnValue = true;
      }
    }
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [changed]);
  const close = (tab: Tab) => {
    if (changed.has(tab.id) && !window.confirm('此页有编辑记录，确认关闭并放弃未保存的修改？')) return;
    changed.delete(tab.id);
    const rest = open.filter((t) => t.id !== tab.id);
    setTabs(rest);
    if (tab.id === current.id) {
      const next = rest[Math.max(0, open.indexOf(tab) - 1)];
      navigate(next ? href(next.location) : '/workbench/chat', { replace: true });
    }
  };
  const openSite = (s: Target) => {
    if (s.embed) go(s.route);
    else window.open(s.url, '_blank', 'noopener,noreferrer');
    setRaw('');
    closePicker();
  };
  const permalink = (tab: Tab) =>
    new URL(
      import.meta.env.BASE_URL.replace(/\/$/, '') +
        (allowed(href(tab.location)) ? href(tab.location) : tab.location.pathname),
      window.location.origin
    ).href;
  return (
    <div className="aw-work">
      <div className="aw-strip">
        <div className="aw-tabs">
          {open.map((tab) => {
            const active = tab.id === current.id;
            return (
              <Dropdown
                key={tab.id}
                trigger={['contextMenu']}
                menu={{
                  items: [
                    { key: 'copy', label: '复制工作台链接', onClick: () => copy(permalink(tab)) },
                    {
                      key: 'open',
                      label: '在新标签页打开',
                      onClick: () => window.open(permalink(tab), '_blank', 'noopener,noreferrer'),
                    },
                    { key: 'close', label: '关闭标签', onClick: () => close(tab) },
                  ],
                }}
              >
                <div className="aw-tab" data-active={active}>
                  <Link
                    to={href(tab.location)}
                    ref={active ? scroll : null}
                    aria-current={active ? 'page' : undefined}
                    title={tab.label}
                  >
                    {tab.site ? <GlobalOutlined /> : links.find((l) => l.key === tab.location.pathname)?.icon}
                    <span>{tab.label}</span>
                  </Link>
                  <button aria-label={'关闭' + tab.label} onClick={() => close(tab)}>
                    <CloseOutlined />
                  </button>
                </div>
              </Dropdown>
            );
          })}
        </div>
        <button className="aw-icon" aria-label="打开工作区" onClick={openPicker}>
          <PlusOutlined />
        </button>
        <button className="aw-icon aw-push" title="复制工作台链接" onClick={() => copy(permalink(current))}>
          <CopyOutlined />
        </button>
        <button className="aw-icon aw-desktop" title={full ? '恢复分栏' : '放大工作区'} onClick={expand}>
          {full ? <CompressOutlined /> : <ExpandOutlined />}
        </button>
      </div>
      {open.map((tab) => tab.site ? (
        <div key={tab.id} className="aw-document" hidden={tab.id !== current.id} style={tab.id !== current.id ? {display:'none'} : undefined}>
          <Outside site={tab.site} active={tab.id === current.id} />
        </div>
      ) : (
        <Activity key={tab.id} mode={tab.id === current.id ? 'visible' : 'hidden'}>
          <div
            className="aw-document"
            onInput={(e) => {
              if ((e.target as HTMLElement).closest('form')) changed.add(tab.id);
            }}
          >
            {tab.location.pathname.startsWith('/workspace/') ? (
              <p className="aw-muted">该网页未注册或地址参数无效。</p>
            ) : (
              renderPage(tab.location)
            )}
          </div>
        </Activity>
      ))}
      <Modal open={picker} onCancel={closePicker} footer={null} title="打开工作区">
        <div className="aw-picker">
          {links.map((l) => (
            <Link key={l.key} to={l.key} onClick={closePicker}>
              {l.icon}
              {l.label}
            </Link>
          ))}
          {['/workforce/work', '/dios/access/grants'].map(platformPage).map(s => s &&
            <button key={s.route} onClick={() => openSite(s)}><GlobalOutlined />{s.name}</button>)}
          {sites
            .filter((s) => !s.pathTemplate.includes('{id}'))
            .map((s) => (
              <button key={s.view} onClick={() => openSite(target(s.view, '')!)}>
                <GlobalOutlined />
                {s.title}
              </button>
            ))}
        </div>
        <Input.Search
          aria-label="网页地址"
          placeholder="粘贴已登记网站的完整 URL"
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          onSearch={() => (site ? openSite(site) : message.warning('地址未登记或参数无效'))}
          enterButton="打开"
        />
        {raw && !site && <p>请使用已登记的网页地址。</p>}
      </Modal>
    </div>
  );
}
