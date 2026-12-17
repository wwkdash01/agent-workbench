import { nativeWork } from './pages';
import { useState, useEffect, useRef, type ReactNode } from 'react';
import { Link, useLocation, useNavigate, type Location } from 'react-router-dom';
import { Dropdown, Modal, Input, message } from 'antd';
import {
  FolderOutlined,
  MessageOutlined,
  TeamOutlined,
  MenuFoldOutlined,
  PlusOutlined,
  EllipsisOutlined,
  LayoutOutlined,
  SplitCellsOutlined,
  SettingOutlined,
  QuestionCircleOutlined,
  InboxOutlined,
  FileDoneOutlined,
  LeftOutlined,
  RightOutlined,
} from '@ant-design/icons';
import { newId, type RequestAPI, type Directory, type Selection, type Thread } from './client';
import { SessionContext } from './context';
import Workspace from './Workspace';
import './shell.css';
import { useInbox, type InboxAdapter } from './Inbox';

type Entry = { key: string; label: string; icon: ReactNode; children?: Entry[] };
type Props = {
  allowed: (route: string) => boolean;
  storage: string;
  api: RequestAPI;
  brand: (small: boolean) => ReactNode;
  account: ReactNode;
  entries: Entry[];
  renderPage: (loc: Location) => ReactNode;
  describe: (loc: Location) => { label: string; id: string };
  chat: ReactNode;
  team: ReactNode;
  blocked?: ReactNode;
  inboxAdapter?: InboxAdapter;
};
type Mode = 'conversation' | 'split' | 'business';
const standardTeamLinks = nativeWork ? [
  {key:nativeWork.route, label:'团队工作与求助', icon:<InboxOutlined />},
] : [
  { key: '/workbench/inbox', label: '团队待办', icon: <InboxOutlined /> },
  { key: '/workbench/deliveries', label: '交付记录', icon: <FileDoneOutlined /> },
];
const modes: [Mode, string, ReactNode][] = [
  ['conversation', '专注对话', <MessageOutlined />],
  ['split', '分栏协作', <SplitCellsOutlined />],
  ['business', '专注业务', <LayoutOutlined />],
];
function readThreads(key: string): Thread[] {
  try {
    const items = JSON.parse(sessionStorage.getItem(key) || '[]');
    return Array.isArray(items) ? items : [];
  } catch {
    return [];
  }
}
export default function Shell({
  api,
  storage,
  allowed,
  brand,
  account,
  entries,
  chat,
  team,
  renderPage,
  describe,
  blocked,
  inboxAdapter,
}: Props) {
  const teamLinks = team || nativeWork ? standardTeamLinks : [];
  const loc = useLocation(),
    navigate = useNavigate();
  const [changed] = useState(() => new Set<string>());
  const [drafts] = useState(() => new Map<string, string>());
  const [fold, setFold] = useState(() => localStorage.getItem('aw.fold') === '1' || window.innerWidth <= 1080);
  const [drawer, setDrawer] = useState(false);
  const [picker, setPicker] = useState(false);
  const [isTeam, setTeam] = useState(false);
  const [width, setWidth] = useState(() => Number(localStorage.getItem('aw.width')) || 46);
  const [mobile, setMobile] = useState(() => window.innerWidth <= 800);
  const [mode, setMode] = useState<Mode>(() => (window.innerWidth <= 800 ? 'business' : 'split'));
  const [threads, setThreads] = useState(() => readThreads(storage + '/threads'));
  const [thread, setThread] = useState(() => sessionStorage.getItem(storage) || newId());
  const [archived, showArchived] = useState(false);
  const [directory, setDirectory] = useState(false);
  const [more, setMore] = useState(false);
  const [limit, setLimit] = useState(20);
  const [revision, update] = useState(0);
  const [pending, setPending] = useState(0);
  const [inboxKey, enableInbox] = useState<string>();
  const inbox = useInbox(api, storage, !blocked && inboxKey === storage, inboxAdapter);
  const [connections, setConnections] = useState(false);
  const [canReference, setCan] = useState(false);
  const [ref, setRef] = useState<{ path: string; thread: string; selection: Selection }>();
  const [editing, edit] = useState<Thread>();
  const pane = useRef<HTMLDivElement>(null);
  const active = threads.find((t) => t.id === thread);
  const chatPage = loc.pathname === '/workbench/chat';
  const currentMode = blocked ? 'business' : chatPage ? 'conversation' : mode;
  const route = loc.pathname + loc.search;
  useEffect(() => {
    function resize() {
      setMobile(window.innerWidth <= 800);
    }
    window.addEventListener('resize', resize);
    return () => window.removeEventListener('resize', resize);
  }, []);
  const [previous, setPrevious] = useState({ route, mobile });
  if (previous.route !== route || previous.mobile !== mobile) {
    setPrevious({ route, mobile });
    setRef(undefined);
    setDrawer(false);
    if (!chatPage) setMode((old) => (mobile ? 'business' : old === 'conversation' ? 'split' : old));
  }
  useEffect(() => {
    sessionStorage.setItem(storage, thread);
  }, [thread, storage]);
  useEffect(() => {
    if (!directory) sessionStorage.setItem(storage + '/threads', JSON.stringify(threads.slice(0, 50)));
    else sessionStorage.removeItem(storage + '/threads');
  }, [storage, threads, directory]);
  const unavailable = !!blocked;
  const [onHome] = useState(() => loc.pathname === entries[0]?.key);
  useEffect(() => {
    if (unavailable) return;
    let live = true;
    api<Directory>('threads?limit=20&offset=' + (limit - 20) + '&archived=' + archived)
      .then((d) => {
        if (!live || !Array.isArray(d.items)) return;
        setDirectory(true);
        setMore(d.more);
        setThreads((existing) =>
          limit === 20
            ? d.items
            : [
                ...existing.slice(0, limit - 20),
                ...d.items.filter((t) => !existing.slice(0, limit - 20).some((e) => e.id === t.id)),
              ]
        );
        if (
          !changed.size &&
          !sessionStorage.getItem(storage + '/chosen') &&
          d.items.length &&
          onHome &&
          !archived
        ) {
          setThread(d.items[0].id);
          sessionStorage.setItem(storage + '/chosen', '1');
        }
      })
      .catch(() => {});
    api<{ enabled: boolean; connections?: boolean; inbox?:boolean }>('capabilities')
      .then((r) => {
        if (live) {enableInbox(r.inbox ? storage : undefined);setCan(r.enabled === true);setConnections(r.connections===true)}
      })
      .catch(() => {
        if (live) setCan(false);
      });
    if (team && !nativeWork) Promise.all([
      api<{ total: number }>('work?status=awaiting_review&limit=1'),
      api<{ total: number }>('questions?limit=1'),
    ])
      .then(([w, q]) => {
        if (live) setPending((w.total || 0) + (q.total || 0));
      })
      .catch(() => {
        if (live) setPending(0);
      });
    return () => {
      live = false;
    };
  }, [api, storage, revision, limit, unavailable, onHome, archived, changed]);
  const refresh = () => {
    setLimit(20);
    update((n) => n + 1);
  };
  const pinned = entries.find((e) => e.key === 'system');
  const business = entries.filter((e) => e !== pinned).flatMap((e) => e.children || [e]);
  const links = [...business, ...teamLinks, ...(pinned?.children || [])];
  const show = (m: Mode) => {
    setMode(m);
    if (chatPage && m !== 'conversation') {
      const last = sessionStorage.getItem(storage + '/last');
      navigate(last && allowed(last) ? last : business[0].key);
    }
  };
  useEffect(() => {
    if (!chatPage && allowed(route)) sessionStorage.setItem(storage + '/last', route);
  }, [storage, route, loc.pathname, chatPage, allowed]);
  function go(path: string) {
    if (!allowed(path)) return;
    setDrawer(false);
    setPicker(false);
    setMode(mobile ? 'business' : 'split');
    navigate(path);
  }
  function leaveThread() {
    if (changed.size && !window.confirm('有编辑记录，切换会话将关闭当前工作区。确认继续？')) return false;
    changed.clear();
    return true;
  }
  function select(id?: string) {
    if (id !== thread && !leaveThread()) return;
    showArchived(false);
    const next = id || newId();
    setThread(next);
    setRef(undefined);
    setDrawer(false);
    setTeam(false);
    sessionStorage.setItem(storage + '/chosen', '1');
    if (!id) {
      setMode('conversation');
      navigate('/workbench/chat');
    } else {
      const last = sessionStorage.getItem(storage + '/url/' + next);
      if (last && allowed(last)) navigate(last);
      setMode(mobile ? 'conversation' : 'split');
    }
  }
  const session = {
    api,
    thread,
    drafts,
    select,
    refresh,
    canReference,connections,
    reference: ref?.path === route && ref.thread === thread && canReference ? ref.selection : undefined,
    setReference: (selection?: Selection) => setRef(selection ? { path: route, thread, selection } : undefined),
    openPicker: () => setPicker(true),
    openTeam: !teamLinks.length ? undefined : () => {
      if (nativeWork) return go(nativeWork.route);
      if (!team) return;
      setTeam(true);
      if (mobile) show('conversation');
      else go('/workbench/inbox');
    },
    go,
    sent: (title: string) => {
      showArchived(false);
      sessionStorage.setItem(storage + '/chosen', '1');
      setThreads((ts) => [
        { id: thread, title: ts.find((t) => t.id === thread)?.title || title.slice(0, 64) },
        ...ts.filter((t) => t.id !== thread),
      ]);
    },
  };
  useEffect(() => {
    if (!chatPage && allowed(route)) sessionStorage.setItem(storage + '/url/' + thread, route);
  }, [storage, thread, route, chatPage, loc.pathname, allowed]);
  function link(e: Entry) {
    return (
      <Link
        key={e.key}
        to={e.key}
        title={e.label}
        aria-label={e.label}
        onClick={() => {
          setDrawer(false);
          setMode(mobile ? 'business' : 'split');
        }}
        className="aw-navlink"
        data-active={loc.pathname === e.key && currentMode !== 'conversation'}
      >
        {e.icon}
        <span>{e.label}</span>
        {e.key === teamLinks[0]?.key && pending > 0 && <em>{pending}</em>}
      </Link>
    );
  }
  function resize(percent: number) {
    const value = Math.max(29, Math.min(65, percent));
    setWidth(value);
    localStorage.setItem('aw.width', String(value));
  }
  async function change(t: Thread, archive?: boolean) {
    if (archive !== undefined && (archive === false || thread === t.id) && !leaveThread()) return;
    try {
      await api(
        'threads/' + encodeURIComponent(t.id),
        archive !== undefined ? { archived: archive } : { title: t.title.trim() },
        'PATCH'
      );
      if (archive && thread === t.id) select();
      if (archive === false) select(t.id);
      edit(undefined);
      refresh();
    } catch {
      message.error('会话更新失败，请检查当前轮次是否结束');
    }
  }
  return (
    <SessionContext.Provider value={session}>
      <div className="aw" data-mode={currentMode} data-fold={fold && !mobile} data-drawer={drawer}>
        {drawer && <button className="aw-mask" aria-label="关闭导航" onClick={() => setDrawer(false)} />}
        {inbox.panel}
        <aside className="aw-nav aw-sidebar">
          <button
            className="aw-brand"
            aria-label={fold ? '展开导航' : '收起导航'}
            onClick={() => {
              if (mobile) setDrawer(false);
              else {
                localStorage.setItem('aw.fold', fold ? '0' : '1');
                setFold(!fold);
              }
            }}
          >
            {brand(fold && !mobile)}
            <MenuFoldOutlined />
          </button>
          {!blocked && !!teamLinks.length && (
            <div className="aw-switch">
              {[false, true].map((value) => (
                <button
                  key={String(value)}
                  aria-label={value ? '团队' : '对话'}
                  aria-pressed={value === isTeam}
                  onClick={() => {
                    if (value && nativeWork) return go(nativeWork.route);
                    setTeam(value);
                    setDrawer(false);
                    show(mobile ? 'conversation' : 'split');
                    refresh();
                  }}
                >
                  {value ? <TeamOutlined /> : <MessageOutlined />}
                  <span>{value ? '团队' : '对话'}</span>
                </button>
              ))}
            </div>
          )}
          <nav>
            {inbox.nav(() => setDrawer(false))}
            {!blocked && !isTeam && (
              <>
                <div className="aw-group">
                  <span>{archived ? '已归档' : '个人会话'}</span>
                  {directory && (
                    <button
                      aria-label={archived ? '返回会话' : '查看归档'}
                      title={archived ? '返回会话' : '查看归档'}
                      onClick={() => {
                        setThreads([]);
                        showArchived(!archived);
                        refresh();
                      }}
                    >
                      {archived ? <LeftOutlined /> : <InboxOutlined />}
                    </button>
                  )}
                  <button onClick={() => select()} aria-label="新建会话" title="新建会话">
                    <PlusOutlined />
                  </button>
                </div>
                {threads.map((t) => (
                  <div className="aw-history" key={t.id}>
                    <button
                      className="aw-navlink"
                      data-active={t.id === thread}
                      onClick={() => (archived ? void change(t, false) : select(t.id))}
                      title={archived ? '恢复会话 · ' + t.title : t.title}
                    >
                      <MessageOutlined />
                      <span>{t.title}</span>
                      {inbox.threads.has(t.id) && <i className="wi-amber" aria-label="有待办" />}
                    </button>
                    {directory && (
                      <Dropdown
                        trigger={['click']}
                        menu={{
                          items: [
                            { key: 'edit', label: '重命名', onClick: () => edit(t) },
                            {
                              key: 'archive',
                              label: archived ? '恢复会话' : '归档',
                              onClick: () => void change(t, !archived),
                            },
                          ],
                        }}
                      >
                        <button className="aw-more" aria-label="会话设置">
                          <EllipsisOutlined />
                        </button>
                      </Dropdown>
                    )}
                  </div>
                ))}
                {!active && !archived && (
                  <button className="aw-navlink" data-active="true" onClick={() => show('conversation')}>
                    <MessageOutlined />
                    <span>新会话</span>
                  </button>
                )}
                {more && (
                  <button className="aw-navlink" onClick={() => setLimit((v) => v + 20)}>
                    更多会话
                  </button>
                )}
              </>
            )}
            {isTeam && !blocked && (
              <>
                <div className="aw-group">
                  <span>我的团队</span>
                </div>
                {teamLinks.map(link)}
              </>
            )}
            <div className="aw-group">
              <span>应用与服务</span>
            </div>
            {business.map(link)}
            {!isTeam && !blocked && !!teamLinks.length && (
              <>
                <div className="aw-group">
                  <span>数字员工</span>
                </div>
                {teamLinks.map(link)}
              </>
            )}
          </nav>
          {pinned && (
            <Dropdown
              trigger={['click']}
              placement="topLeft"
              menu={{
                items: pinned.children!.map((e) => ({
                  key: e.key,
                  label: (
                    <Link
                      to={e.key}
                      onClick={() => {
                        setMode(mobile ? 'business' : 'split');
                        setDrawer(false);
                      }}
                    >
                      {e.label}
                    </Link>
                  ),
                  icon: e.icon,
                })),
              }}
            >
              <button
                className="aw-navlink aw-settings"
                title={pinned.label}
                data-active={loc.pathname.startsWith('/system/')}
              >
                <SettingOutlined />
                <span>{pinned.label}</span>
              </button>
            </Dropdown>
          )}
          {account}
        </aside>
        <main className="aw-main">
          <header className="aw-top">
            <button className="aw-mobile" aria-label="展开导航" onClick={() => setDrawer(true)}>
              {brand(true)}
            </button>
            <span className="aw-desktop">
              <FolderOutlined /> {isTeam ? '团队工作台' : '个人工作台'} <RightOutlined />
            </span>
            <strong className="aw-main-title">{isTeam ? '数字员工' : active?.title || '新会话'}</strong>
            {inbox.bell}
            <button
              className={inbox.bell ? 'aw-icon' : 'aw-icon aw-push'}
              aria-label="工作台帮助"
              onClick={() =>
                Modal.info({
                  title: '工作台',
                  content:
                    '点击会话旁的 ＋ 开始新对话。拖动分隔线调整宽度，右键标签复制链接。团队工作与对话分别保存。',
                })
              }
            >
              <QuestionCircleOutlined />
            </button>
            {!blocked && (
              <>
                <div className="aw-layout aw-desktop">
                  {modes.map(([key, label, icon]) => (
                    <button
                      aria-pressed={currentMode === key}
                      title={label}
                      key={key}
                      className={key === 'business' ? 'wb-toggle' : ''}
                      aria-label={label}
                      onClick={() => show(currentMode === key ? 'split' : key)}
                    >
                      {icon}
                    </button>
                  ))}
                </div>
                <button
                  className="aw-mobile"
                  onClick={() => show(currentMode === 'business' ? 'conversation' : 'business')}
                >
                  <LeftOutlined />
                  {currentMode === 'business' ? (isTeam ? '团队' : '对话') : '工作区'}
                </button>
              </>
            )}
          </header>
          <div className="aw-panes" ref={pane}>
            {!blocked && (
              <aside
                className="wb-chat aw-center"
                hidden={currentMode === 'business'}
                style={{ width: width + '%' }}
                aria-label="前台助手"
              >
                <div className="aw-chat-body" hidden={isTeam}>
                  {chat}
                </div>
                {isTeam && team}
                <div
                  className="aw-divider"
                  role="separator"
                  aria-label="调整对话宽度"
                  tabIndex={0}
                  aria-orientation="vertical"
                  aria-valuenow={Math.round(width)}
                  aria-valuemin={29}
                  aria-valuemax={65}
                  onDoubleClick={() => resize(46)}
                  onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
                  onPointerMove={(e) => {
                    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                      const box = pane.current!.getBoundingClientRect();
                      resize((100 * (e.clientX - box.left)) / box.width);
                    }
                  }}
                  onKeyDown={(e) => {
                    if (['ArrowRight', 'ArrowLeft'].includes(e.key)) {
                      e.preventDefault();
                      resize(width + (e.key === 'ArrowRight' ? 2 : -2));
                    }
                  }}
                />
              </aside>
            )}
            {blocked || (
              <Workspace
                allowed={allowed}
                changed={changed}
                storage={storage + '/tabs/' + thread}
                key={thread}
                renderPage={renderPage}
                describe={describe}
                full={currentMode === 'business'}
                expand={() => show(currentMode === 'business' ? 'split' : 'business')}
                picker={picker}
                openPicker={() => setPicker(true)}
                closePicker={() => setPicker(false)}
                links={links}
              />
            )}
          </div>
        </main>
        <Modal
          title="重命名会话"
          open={!!editing}
          onCancel={() => edit(undefined)}
          okButtonProps={{ disabled: !editing?.title.trim() }}
          onOk={() => editing && change(editing)}
        >
          <Input
            maxLength={100}
            value={editing?.title}
            onChange={(e) => editing && edit({ ...editing, title: e.target.value })}
          />
        </Modal>
      </div>
    </SessionContext.Provider>
  );
}
