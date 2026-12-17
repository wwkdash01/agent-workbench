import { useEffect, useRef, useState, type ComponentType } from 'react';
import {
  ArrowLeftOutlined,
  BellOutlined,
  CheckOutlined,
  CloseOutlined,
  HistoryOutlined,
  InboxOutlined,
  ReloadOutlined,
  RobotOutlined,
  SendOutlined,
} from '@ant-design/icons';
import type { RequestAPI } from './client';
import { platformPage } from './pages';
import { useSession } from './context';
import './inbox.css';

type Kind = 'question' | 'review' | 'exception' | 'rework' | 'dispatch' | 'progress';
type Row = {
  id: string;
  work_id: string;
  round_number: number;
  version: number;
  status: string;
  kind: Kind;
  title: string;
  unread: boolean;
  thread_id: string | null;
  updated_at: string;
  actions: string[];
  submitting?: boolean;
};
type Question = {
  question_id: string;
  prompt: string;
  expires_at: number | null;
  status: string;
  round_number?: number;
  receipt_id?: string;
  runtime_state?: string;
};
const executionErrors = {
  DELEGATED_TOOL_UNSUPPORTED: '目标工具不支持代理执行。',
  DELEGATED_TOOL_FAILED: '代理工具调用失败。',
  DELEGATED_TOOL_REQUIRED: '缺少代理工具的成功回执。',
};
export type InboxDetail = Row & {
  execution_mode?: 'independent' | 'delegated' | null;
  execution_error?: keyof typeof executionErrors | null;
  agent?: string;
  question: Question | null;
  questions?: Question[];
  run_id: string | null;
  decision: unknown;
  evidence: unknown;
};
type Extension = { detail: InboxDetail; refresh: () => void };
export type AnswerProps = Extension & {
  draft: string;
  setDraft: (v: string) => void;
  disabled: boolean;
  submit: (answer: string) => Promise<void>;
};
export type InboxAdapter = {
  Answer?: ComponentType<AnswerProps>;
  Evidence?: ComponentType<Extension>;
  Receipt?: ComponentType<Extension & { receipt: Record<string, unknown> }>;
  Adoption?: ComponentType<Extension>;
  describe?: (detail: InboxDetail) => { agent?: string; context?: string };
};
type Snapshot = { incomplete?: boolean; cursor: string; items: Row[] };
const labels: Record<Kind, string> = {
  question: '待回复',
  review: '待验收',
  exception: '需处理',
  rework: '待返修',
  dispatch: '待派发',
  progress: '进行中',
};
const completed = (r: Row) =>
  ['confirmed', 'completed', 'accepted', 'cancelled', 'closed', 'succeeded'].includes(r.status);
const pending = (r: Row) => r.kind !== 'progress' && !completed(r);
const label = (r: Row) => (r.status === 'cancelled' ? '已取消' : completed(r) ? '已完成' : labels[r.kind]);
const states: Record<string, string> = {
  confirmed: '验收通过',
  waiting_input: '等待你回复',
  waiting: '等待中',
  open: '等待你回复',
  answered: '回复已签收',
  unconfirmed: '回复结果待核实',
  expired: '已过期',
  queued: '排队中',
  running: '执行中',
  resumed: '已恢复执行',
  succeeded: '执行完成',
  completed: '已完成',
  failed: '执行失败',
  cancelled: '已取消',
  bound: '已分配',
  human_owned: '人工接管中',
  execution_failed: '执行失败',
  awaiting_confirmation: '待验收',
  needs_revision: '等待返修',
  closed: '已关闭',
  accepted: '已通过',
  rejected: '已退回',
  pending: '待处理',
};
const statusText = (value: unknown) =>
  typeof value === 'string' && Object.prototype.hasOwnProperty.call(states, value) ? states[value] : '待核实';
const clock = (stamp: string) =>
  new Date(stamp).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
const path = (id: string) => 'inbox/' + encodeURIComponent(id);

// The event is a wake-up, never an authority to render a row. Read through the
// first complete notification and then subscribe again from the fresh snapshot.
async function watch(api: RequestAPI, cursor: string, signal: AbortSignal) {
  if (!api.inboxEvents) throw Error('unsupported');
  const response = await api.inboxEvents(cursor, signal);
  if (
    !response.ok ||
    !response.body ||
    !response.headers.get('content-type')?.startsWith('text/event-stream')
  )
    throw Error(String(response.status));
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) throw Error('disconnected');
      buffer += value;
      const messages = buffer.split(/\r?\n\r?\n/);
      buffer = messages.pop()!;
      if (buffer.length > 65536) throw Error('invalid event');
      if (messages.some((m) => /^data:/m.test(m))) return;
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

export function useInbox(api: RequestAPI, storage: string, enabled: boolean, adapter?: InboxAdapter) {
  const [snapshot, set] = useState<{ owner: string; incomplete?: boolean; items: Row[]; offline?: boolean }>();
  const [revision, reload] = useState(0);
  const [view, show] = useState<string | null>(null);
  const [toast, notify] = useState<string>();
  const seen = useRef(new Set<string>());
  const drafts = useRef(new Map<string, string>());
  const active = enabled && snapshot?.owner === storage;
  const items = active ? snapshot.items : [];
  const todo = items.filter(pending);
  const refresh = () => reload((n) => n + 1);
  useEffect(() => {
    if (!enabled) return;
    const visible = () => { if (!document.hidden) refresh(); };
    document.addEventListener('visibilitychange', visible);
    window.addEventListener('focus', visible);
    if (view !== null) refresh();
    return () => {
      document.removeEventListener('visibilitychange', visible);
      window.removeEventListener('focus', visible);
    };
  }, [enabled, view]);
  useEffect(() => {
    show(null);
    notify(undefined);
    set(undefined);
    drafts.current = new Map();
    seen.current = new Set();
  }, [storage, enabled]);
  useEffect(() => {
    if (!enabled) return;
    const abort = new AbortController();
    const { signal } = abort;
    let timer: number;
    async function sync(delay = 1000) {
      try {
        const data = await api<Snapshot>('inbox');
        if (signal.aborted) return;
        const allowed = new Set(data.items.filter((r) => r.actions.length).map((r) => r.id));
        for (const key of drafts.current.keys()) if (!allowed.has(key)) drafts.current.delete(key);
        const alert = data.items.find(
          (r) => r.unread && ['question', 'review', 'exception'].includes(r.kind) && !seen.current.has(r.id),
        );
        seen.current = new Set(data.items.map((r) => r.id));
        if (alert) notify(alert.id);
        set({ owner: storage, items: data.items, incomplete: data.incomplete });
        if (data.incomplete) {
          timer = window.setTimeout(() => void sync(Math.min(30000, delay * 2)), delay);
          return;
        }
        await watch(api, data.cursor, signal);
        if (!signal.aborted) void sync();
      } catch (error) {
        if (signal.aborted) return;
        set({ owner: storage, items: [], offline: true });
        show(null);
        notify(undefined);
        drafts.current.clear();
        if (!['401', '403'].includes((error as Error).message))
          timer = window.setTimeout(() => void sync(Math.min(30000, delay * 2)), delay);
      }
    }
    void sync();
    return () => {
      abort.abort();
      window.clearTimeout(timer);
    };
  }, [api, storage, enabled, revision]);
  const open = (id = '') => {
    show(id);
    notify(undefined);
  };
  const reminder = todo.find((r) => r.id === toast && r.unread);
  return {
    threads: new Set(todo.map((r) => r.thread_id)),
    nav: (close: () => void) =>
      enabled && (
        <button
          className="aw-navlink wi-nav"
          title="我的待办"
          onClick={() => {
            close();
            open();
          }}
        >
          <InboxOutlined />
          <span>我的待办</span>
          {!!todo.length && <b>{todo.length}</b>}
        </button>
      ),
    bell: enabled && (
      <button className="aw-icon aw-push wi-bell" aria-label="待办通知" onClick={() => open()}>
        <BellOutlined />
        {items.some((r) => r.unread) && <i />}
      </button>
    ),
    panel:
      active &&
      (view === null ? (
        reminder && (
          <Nudge
            key={reminder.id}
            row={reminder}
            extra={todo.length - 1}
            open={() => open(reminder.work_id)}
            close={() => notify(undefined)}
          />
        )
      ) : (
        <Panel
          key={storage}
          api={api}
          adapter={adapter}
          items={items}
          selected={view}
          incomplete={!!snapshot.incomplete}
          offline={!!snapshot.offline}
          drafts={drafts.current}
          open={open}
          close={() => show(null)}
          refresh={refresh}
        />
      )),
  };
}

function Nudge({
  row,
  extra,
  open,
  close,
}: {
  row: Row;
  extra: number;
  open: () => void;
  close: () => void;
}) {
  const [hover, set] = useState(false);
  const [focus, focusOn] = useState(false);
  useEffect(() => {
    if (!hover && !focus) {
      const timer = setTimeout(close, 9000);
      return () => clearTimeout(timer);
    }
  }, [hover, focus, row.id]);
  return (
    <section
      className="wi wi-nudge"
      role="status"
      onMouseEnter={() => set(true)}
      onMouseLeave={() => set(false)}
      onFocus={() => focusOn(true)}
      onBlur={(e) => focusOn(e.currentTarget.contains(e.relatedTarget))}
    >
      <div className="wi-line">
        <RobotOutlined className="wi-avatar" />
        <strong>数字员工 · {label(row)}</strong>
        <button className="wi-end" aria-label="关闭提醒" onClick={close}>
          <CloseOutlined />
        </button>
      </div>
      <h3>{row.title}</h3>
      <small>
        第 {row.round_number} 轮{extra > 0 ? ' · 另有 ' + extra + ' 项待办' : ''}
      </small>
      <footer>
        <button onClick={close}>稍后处理</button>
        <button className="wi-primary" onClick={open}>
          查看待办
        </button>
      </footer>
    </section>
  );
}
type PanelProps = {
  api: RequestAPI;
  items: Row[];
  selected: string;
  incomplete: boolean;
  offline: boolean;
  drafts: Map<string, string>;
  open: (id?: string) => void;
  close: () => void;
  refresh: () => void;
  adapter?: InboxAdapter;
};
function Panel(props: PanelProps) {
  const { selected, items, close, open, offline, refresh } = props;
  const [tab, pick] = useState(0);
  const row = items.find((r) => r.work_id === selected);
  const list = items
    .filter((r) => (tab === 0 ? pending(r) : tab === 1 || completed(r)))
    .sort(
      (a, b) =>
        Number(pending(b)) - Number(pending(a)) || Date.parse(b.updated_at) - Date.parse(a.updated_at),
    );
  return (
    <section role="region" aria-label="我的待办" className="wi wi-panel">
      <header>
        {selected ? (
          <button onClick={() => open()}>
            <ArrowLeftOutlined /> 我的待办
          </button>
        ) : (
          <>
            <InboxOutlined /> 我的待办
          </>
        )}
        <small className="wi-end">{row && '第 ' + row.round_number + ' 轮'}</small>
        <button aria-label="刷新待办" onClick={refresh}>
          <ReloadOutlined />
        </button>
        <button aria-label="关闭待办" onClick={close}>
          <CloseOutlined />
        </button>
      </header>
      {props.incomplete && <p role="status">部分待办暂时无法核实，正在补查。</p>}
      {offline ? (
        <p className="wi-body">暂时无法核实待办。请检查登录状态后刷新。</p>
      ) : selected ? (
        row ? (
          <Work key={selected} {...props} row={row} />
        ) : (
          <p className="wi-body">该工作已不可见。</p>
        )
      ) : (
        <div className="wi-body">
          <div className="wi-tabs">
            {['待处理 ' + items.filter(pending).length, '全部工作', '已完成'].map((text, i) => (
              <button key={i} aria-pressed={i === tab} onClick={() => pick(i)}>
                {text}
              </button>
            ))}
          </div>
          {!list.length && <p>这里暂时没有工作。</p>}
          {list.map((r) => (
            <button key={r.id} className="wi-row" onClick={() => open(r.work_id)}>
              <RobotOutlined className="wi-avatar" />
              <div>
                <strong>
                  {r.title}
                  {r.unread && <i />}
                </strong>
                <small>{clock(r.updated_at)} 更新</small>
                <span className="wi-tag" data-kind={r.kind}>
                  {label(r)}
                </span>
                <small>第 {r.round_number} 轮</small>
              </div>
            </button>
          ))}
          <p className="wi-tip">蓝点表示未读。打开消息后，待办会保留到处理完成。</p>
        </div>
      )}
    </section>
  );
}

export function TextAnswer({ draft, setDraft, disabled, submit }: AnswerProps) {
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!disabled && draft.trim()) void submit(draft.trim());
      }}
    >
      <textarea
        aria-label="回复内容"
        rows={4}
        maxLength={4000}
        placeholder="填写回复内容"
        disabled={disabled}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
      />
      <footer>
        <button className="wi-primary" disabled={disabled || !draft.trim()}>
          <SendOutlined />
          发送回复
        </button>
      </footer>
    </form>
  );
}

function Work({ row, api, refresh, drafts, adapter, close }: PanelProps & { row: Row }) {
  const { go } = useSession();
  const [loaded, load] = useState<{ row: Row; detail: InboxDetail }>();
  const [error, warn] = useState('');
  const [receipt, record] = useState<Record<string, unknown>>();
  const [busy, block] = useState(false);
  const [failed, lock] = useState('');
  const sending = useRef(false);
  const [, render] = useState(0);
  useEffect(() => {
    let live = true;
    api<InboxDetail>(path(row.id))
      .then((detail) => {
        if (!live) return;
        if (
          detail.id !== row.id ||
          detail.work_id !== row.work_id ||
          detail.round_number !== row.round_number
        ) {
          load(undefined);
          warn('工作已变化，请重新核实。');
          return;
        }
        load({ row, detail });
        if (detail.unread)
          void api(path(row.id) + '/read', {})
            .then(() => {
              if (live) refresh();
            })
            .catch(() => {
              if (live) warn('未能标记已读，请刷新。');
            });
      })
      .catch(() => {
        if (live) {
          load(undefined);
          drafts.delete(row.id);
          warn('无法核实当前工作，请刷新。');
        }
      });
    return () => {
      live = false;
    };
  }, [row, api]);
  const same = loaded?.row;
  const detail =
    same &&
    same.id === row.id &&
    same.version === row.version &&
    same.submitting === row.submitting &&
    same.actions.join() === row.actions.join()
      ? loaded?.detail
      : undefined;
  const expiry = detail?.question?.expires_at;
  useEffect(() => {
    if (!expiry) return;
    const ms = expiry * 1000 - Date.now();
    if (ms <= 0) {
      drafts.delete(row.id);
      return;
    }
    if (ms > 0) {
      const timer = setTimeout(
        () => {
          drafts.delete(row.id);
          render((n) => n + 1);
        },
        Math.min(ms + 5, 2147483647),
      );
      return () => clearTimeout(timer);
    }
  }, [expiry, row.id]);
  if (!detail) return <p className="wi-body">{error || '正在核实工作…'}</p>;
  const q = detail.question;
  const expired = !!expiry && expiry * 1000 <= Date.now();
  const disabled = busy || failed === detail.id || !!detail.submitting;
  const can = (action: string) => detail.actions.includes(action);
  const draft = drafts.get(row.id) || '';
  const setDraft = (v: string) => {
    drafts.set(row.id, v);
    render((n) => n + 1);
  };
  async function send(action: string, fields: object = {}) {
    if (!detail || disabled || sending.current || !can(action)) return;
    if (action === 'reply' && expiry && expiry * 1000 <= Date.now()) return;
    sending.current = true;
    block(true);
    warn('');
    record(undefined);
    try {
      const result = await api<Record<string, unknown>>(path(row.id) + '/' + action, {
        ...fields,
        expected_version: detail.version,
      });
      drafts.delete(row.id);
      record(result);
      lock(row.id);
    } catch (e) {
      const err = e as Error & { detail?: string };
      if (!['422','424'].includes(err.message)) lock(row.id);
      warn(err.detail || '未能确认结果，请核实原工作与回执。');
    } finally {
      sending.current = false;
      block(false);
      refresh();
    }
  }
  const { Answer = TextAnswer, Evidence, Receipt, Adoption } = adapter || {};
  const info = adapter?.describe?.(detail);
  const link = platformPage('/workforce/work?work_id=' + row.work_id + '&round=' + row.round_number);
  const questions = detail.questions || (q ? [q] : []);
  const extra = { detail, refresh };
  return (
    <>
      <div className="wi-body">
        <div className="wi-line">
          <RobotOutlined className="wi-avatar" />
          <div>
            <strong>{info?.agent || '数字员工'}</strong>
            <small>{info?.context || '第 ' + row.round_number + ' 轮 · ' + statusText(detail.status)}</small>
          </div>
          <span className="wi-tag wi-end" data-kind={detail.kind}>
            {label(detail)}
          </span>
        </div>
        <h3>{detail.title}</h3>
        {error && <p role="alert">{error}</p>}
        {detail.execution_mode === 'independent' && <p>员工独立执行</p>}
        {detail.execution_mode === 'delegated' && <p>代表派工人执行</p>}
        {detail.execution_error && <p role="alert">{executionErrors[detail.execution_error]}</p>}
        {detail.status === 'bound' && !detail.execution_mode && <p>无法核实原执行方式，请查看原工作。</p>}
        {detail.submitting && <p role="status">提交结果待核实。请刷新待办，查看处理记录中的原轮次回执。{link ? '仍不明确时请点“查看原工作”核实。' : '仍不明确时请携工作编号和轮次联系 No.N1 管理员。'}请勿重复提交。</p>}
        {receipt &&
          (Receipt ? (
            <Receipt {...extra} receipt={receipt} />
          ) : (
            <div className="wi-box" role="status">
              {receipt.receipt_id
                ? '回复已签收'
                : '第 ' + receipt.round_number + ' 轮 · ' + statusText(receipt.status)}
              {receipt.receipt_id != null && (
                <small>
                  签收时执行状态 ·{' '}
                  {receipt.runtime_state === 'waiting_input' ? '仍在等待' : statusText(receipt.runtime_state)}
                </small>
              )}
            </div>
          ))}
        {q && (
          <>
            <p>{q.prompt}</p>
            {q.receipt_id && !receipt?.receipt_id && <p>回复已签收</p>}
            {q.runtime_state && (
              <p>
                执行状态 ·{' '}
                {q.receipt_id && q.runtime_state === 'waiting_input'
                  ? '仍在等待'
                  : statusText(q.runtime_state)}
              </p>
            )}
            {expiry != null && (
              <small>
                {expired ? '回复已过期' : '截止 ' + new Date(expiry * 1000).toLocaleString('zh-CN')}
              </small>
            )}
          </>
        )}
        {detail.evidence != null &&
          (Evidence ? <Evidence {...extra} /> : <Delivery detail={detail} api={api} />)}
        {detail.decision != null && <Decision value={detail.decision} />}
        {can('reply') && q?.status === 'open' && !expired && (
          <Answer
            key={row.id}
            {...extra}
            draft={draft}
            setDraft={setDraft}
            disabled={disabled}
            submit={(answer) => send('reply', { answer })}
          />
        )}
        {(can('confirm') || can('rework')) && (
          <textarea
            aria-label={can('confirm') ? '验收意见' : '返修要求'}
            placeholder={can('confirm') ? '请填写验收或退回意见' : '请填写新一轮返修要求'}
            rows={3}
            disabled={disabled}
            maxLength={can('confirm') ? 4000 : 8000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
        )}
        {can('dispatch') && <p>新轮次已建立，确认派发后才会开始执行。</p>}
        {!detail.actions.length && !detail.submitting && pending(detail) && (
          <p>请在有权限的原工作页面核实处理。</p>
        )}
        {Adoption && ['confirmed', 'accepted', 'completed', 'succeeded'].includes(detail.status) && (
          <Adoption {...extra} />
        )}
        <details className="wi-log">
          <summary>
            <HistoryOutlined /> 处理记录
          </summary>
          <p>
            第 {row.round_number} 轮 · {statusText(detail.status)} · 版本 {detail.version}
          </p>
          <small>工作 · {detail.work_id}</small>
          {detail.agent && <small>员工 · {detail.agent}</small>}
          {receipt?.receipt_id != null && <small>回复回执 · {String(receipt.receipt_id)}</small>}
          {detail.run_id && <small>运行 · {detail.run_id}</small>}
          {questions.map((item) => (
            <div key={String(item.round_number) + '/' + item.question_id}>
              <p>
                第 {item.round_number ?? row.round_number} 轮 · {item.prompt}
              </p>
              <small>
                {statusText(item.status)} · {item.question_id} {item.receipt_id}
              </small>
            </div>
          ))}
        </details>
        {link && (
          <button
            onClick={() => {
              go(link.route);
              close();
            }}
          >
            查看原工作 ↗
          </button>
        )}
      </div>
      <footer>
        <button onClick={close}>稍后处理</button>
        {can('confirm') && (
          <>
            <button
              disabled={!draft.trim() || disabled}
              onClick={() => send('confirm', { decision: 'reject', note: draft.trim() })}
            >
              退回返修
            </button>
            <button
              className="wi-primary"
              disabled={!draft.trim() || disabled}
              onClick={() => send('confirm', { decision: 'accept', note: draft.trim() })}
            >
              <CheckOutlined />
              验收通过
            </button>
          </>
        )}
        {can('rework') && (
          <button
            className="wi-primary"
            disabled={!draft.trim() || disabled}
            onClick={() => send('rework', { goal: draft.trim() })}
          >
            建立第 {row.round_number + 1} 轮
          </button>
        )}
        {can('dispatch') && (
          <button className="wi-primary" disabled={disabled} onClick={() => send('dispatch')}>
            派发第 {row.round_number} 轮
          </button>
        )}
      </footer>
    </>
  );
}

type Artifact = { kind: string; id: string; size: number; digest: string };
function Delivery({ detail, api }: { detail: InboxDetail; api: RequestAPI }) {
  const evidence = detail.evidence as { artifacts?: Artifact[] };
  const artifacts = Array.isArray(evidence.artifacts) ? evidence.artifacts.filter(a => a.kind === 'result') : [];
  return (
    <div className="wi-delivery">
      <div className="wi-line">
        <strong>第 {detail.round_number} 轮交付</strong>
        <small className="wi-end">{artifacts.length} 份凭据</small>
      </div>
      {artifacts.map((a, i) => (
        <ArtifactView key={detail.id + a.id} index={i} item={a} id={detail.id} api={api} />
      ))}
      {!artifacts.length && <p>请到原工作核实交付内容。</p>}
    </div>
  );
}
function ArtifactView({
  index,
  item,
  id,
  api,
}: {
  index: number;
  item: Artifact;
  id: string;
  api: RequestAPI;
}) {
  const [text, setText] = useState('');
  const [busy, block] = useState(false);
  async function read(download: boolean) {
    if (!api.inboxArtifact || busy) return;
    block(true);
    try {
      const blob = await api.inboxArtifact(id, item.id);
      if (blob.size !== item.size) throw Error();
      if (download) {
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = 'delivery-' + (index + 1) + '.bin';
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      } else {
        const value = await blob.slice(0, 16384).text();
        if (/[\x00-\x08\x0e-\x1f\ufffd]/.test(value)) setText('无法作为文字预览，请下载核查。');
        else setText((value || '空文件') + (blob.size > 16384 ? '…（仅展示开头）' : ''));
      }
    } catch {
      setText('无法核实交付文件，请刷新工作后再查看。');
    } finally {
      block(false);
    }
  }
  return (
    <div className="wi-file">
      <div className="wi-line">
        <span>交付文件 {index + 1}</span>
        <small>{item.size} 字节</small>
        {api.inboxArtifact && (
          <>
            <button className="wi-end" disabled={busy} onClick={() => read(false)}>
              预览
            </button>
            <button disabled={busy} onClick={() => read(true)}>
              下载
            </button>
          </>
        )}
      </div>
      {text && <pre>{text}</pre>}
      <details>
        <summary>文件凭据</summary>
        <small>文件 · {item.id}</small>
        <small>SHA-256 · {item.digest}</small>
      </details>
    </div>
  );
}
function Decision({ value }: { value: unknown }) {
  const d = value as { decision?: string; note?: string; mode?: string; actor?: string };
  return (
    <div className="wi-box">
      <strong>
        {d.decision === 'accept' ? '验收通过' : d.decision === 'reject' ? '已退回返修' : '验收记录'}
      </strong>
      {typeof d.note === 'string' && <p>{d.note}</p>}
      <small>{d.mode === 'manual' ? '人工验收' : d.mode === 'result' ? '按交付结果完成' : ''}</small>
    </div>
  );
}
