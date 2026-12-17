// Two independent Chrome profiles, the public Shell, and a loopback contract fixture.
import { createServer } from 'node:http';
import { build } from 'esbuild';
import assert from 'node:assert/strict';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const built = await build({
  bundle: true,
  write: false,
  outdir: 'mem',
  jsx: 'automatic',
  define: {
    'process.env.NODE_ENV': '"production"',
    'import.meta.env': '{}',
  },
  stdin: {
    loader: 'jsx',
    resolveDir: process.cwd(),
    contents: `
import {createRoot} from 'react-dom/client';
import {BrowserRouter} from 'react-router-dom';
import Shell from './ui/Shell';
import {client} from './ui/client';
const api=client('/api',location.search?'':()=> 'fixture');
createRoot(document.querySelector('#root')).render(<BrowserRouter><Shell storage="fixture" api={api}
  allowed={()=>true} entries={[{key:'/example',label:'核查单',icon:'◇'}]}
  brand={()=>'Workbench'} account={<button>体验用户</button>} chat={<textarea aria-label="对话"/>}
  team={null} renderPage={()=> <input aria-label="业务草稿"/>}
  describe={()=>({label:'核查单',id:'review'})}/></BrowserRouter>);
`,
  },
});
const asset = (ext) => built.outputFiles.find((f) => f.path.endsWith(ext)).text;
const streams = new Set(),
  writes = [],
  auth = new Set();
let revoked = false,
  cursor = 0,
  snapshots = 0;
const sample = '<img src=x onerror="window.injected=true">';
let row = {
  id: 'q',
  work_id: 'work-01',
  round_number: 1,
  execution_mode: 'delegated',
  version: 1,
  kind: 'question',
  title: '请补充物料信息',
  status: 'running',
  thread_id: 'thread',
  updated_at: new Date().toISOString(),
  actions: ['reply'],
  unread: true,
  question: { prompt: '请提供数量', question_id: 'question', status: 'open' },
};
function update(fields) {
  row = { ...row, ...fields };
  cursor++;
  for (const stream of streams)
    stream.write('data: ' + JSON.stringify({ type: 'change', cursor }) + '\r\n\r\n');
}
const server = createServer(async (req, res) => {
  const path = new URL(req.url, 'http://localhost').pathname;
  if (path === '/example') {
    res.setHeader('Set-Cookie', 'test=local; HttpOnly');
    res.setHeader('Content-Type', 'text/html;charset=utf-8');
    return res.end(
      '<!doctype html><style>body{margin:0}*{box-sizing:border-box}' +
        asset('.css') +
        '</style><div id="root"></div><script src="/app.js"></script>',
    );
  }
  if (path === '/app.js') {
    res.setHeader('Content-Type', 'application/javascript');
    return res.end(asset('.js'));
  }
  const send = (data, status = 200) => {
    res.writeHead(status, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(data));
  };
  if (path.endsWith('/capabilities')) return send({ enabled: true, inbox: true });
  if (path.endsWith('/threads')) return send({ items: [{ id: 'thread', title: '物料核查' }] });
  if (!path.includes('/inbox')) return send({}, 404);
  if (revoked) return send({}, 403);
  if (path.endsWith('/inbox')) {
    snapshots++;
    if(snapshots===1) return send({items:[],cursor:'partial',incomplete:true});
    return send({ items: [row], cursor: String(cursor) });
  }
  if (path.endsWith('/artifacts/test')) {
    res.writeHead(200, { 'Content-Type': 'application/octet-stream' });
    return res.end(sample);
  }
  if (path.endsWith('/events')) {
    auth.add(
      req.headers.authorization === 'Bearer fixture'
        ? 'bearer'
        : req.headers.cookie === 'test=local'
          ? 'cookie'
          : 'invalid',
    );
    res.writeHead(200, { 'Content-Type': 'text/event-stream' });
    streams.add(res);
    res.on('close', () => streams.delete(res));
    res.write(': connected\n\n');
    if (!req.url.endsWith('cursor=' + cursor)) res.write('data: {"type":"reset"}\n\n');
    return;
  }
  if (req.method === 'GET') return send(row);
  if (path.endsWith('/read')) {
    update({ unread: false });
    return send({ unread: false });
  }
  let raw = '';
  for await (const chunk of req) raw += chunk;
  const body = JSON.parse(raw),
    action = path.split('/').pop();
  if (body.expected_version !== row.version) return send({ detail: '已变化' }, 409);
  writes.push([action, body]);
  const next = {
    version: row.version + 1,
    id: action + row.version,
    question: null,
    actions: [],
    kind: 'progress',
    unread: false,
  };
  if (action === 'reply')
    next.question = {
      ...row.question,
      status: 'answered',
      receipt_id: 'receipt-1',
      runtime_state: 'waiting',
    };
  if (action === 'confirm' && body.decision === 'reject')
    Object.assign(next, { kind: 'rework', actions: ['rework'], status: 'needs_revision' });
  if (action === 'rework')
    Object.assign(next, { kind: 'dispatch', round_number: 2, actions: ['dispatch'], status: 'bound' });
  if (action === 'dispatch') next.status = 'running';
  if (action === 'confirm' && body.decision === 'accept') next.status = 'confirmed';
  update(next);
  send({ ...row, receipt_id: row.question?.receipt_id });
});
await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
const browser = await chromium.launch({ channel: 'chrome' });
const origin = 'http://127.0.0.1:' + server.address().port;
try {
  const pages = await Promise.all(
    [true, false].map(async (cookie) => {
      const p = await browser.newPage({ viewport: { width: 1440, height: 900 } });
      p.setDefaultTimeout(5000);
      p.on('pageerror', (e) => console.error(e.message));
      await p.goto(origin + '/example' + (cookie ? '?cookie' : ''));
      await p.getByRole('button', { name: '查看待办' }).waitFor();
      return p;
    }),
  );
  const [a, b] = pages;
  const click = (p, name) =>
    p
      .getByRole('button', { name: new RegExp(name + '$') })
      .first()
      .click();
  await a.getByLabel('业务草稿').fill('保留业务');
  await a.getByLabel('对话', { exact: true }).fill('保留对话');
  await click(a, '稍后处理');
  await click(a, '待办通知');
  await a.locator('.wi-row').click();
  await b.locator('.wi-nudge').waitFor({ state: 'hidden' });
  await click(b, '待办通知');
  await b.locator('.wi-row').click();
  await a.getByText('代表派工人执行', { exact: true }).waitFor();
  await a.getByLabel('回复内容').fill('200');
  await click(a, '关闭待办');
  await click(a, '待办通知');
  await a.locator('.wi-row').click();
  await a.getByLabel('回复内容').waitFor();
  assert.equal(await a.getByLabel('回复内容').inputValue(), '200');
  if (process.env.INBOX_SCREENSHOT) await a.screenshot({ path: process.env.INBOX_SCREENSHOT });
  await click(a, '发送回复');
  await b.getByText('回复已签收', { exact: true }).waitFor();
  assert.equal(await b.getByLabel('回复内容').count(), 0);
  const review = () =>
    update({
      id: 'review' + row.round_number,
      kind: 'review',
      status: 'awaiting_confirmation',
      question: null,
      version: row.version + 1,
      actions: ['confirm'],
      evidence: { summary: '已核查', artifacts: [{kind:'log',id:'private-log'},{id:'legacy'},{kind:'result', id: 'test', size: sample.length, digest: 'digest' }] },
      unread: true,
    });
  review();
  await click(a, '预览');
  assert.equal(await a.getByRole('button',{name:'预览'}).count(),1);
  await a.getByText(sample, { exact: true }).waitFor();
  assert.equal(await a.evaluate(() => window.injected), undefined);
  await a.getByLabel('验收意见').fill('请修正');
  await click(a, '退回返修');
  await a.getByLabel('返修要求').fill('重新核查');
  await click(a, '建立第 2 轮');
  await a.getByText('派发第 2 轮').waitFor();
  assert.deepEqual(
    writes.map((w) => w[0]),
    ['reply', 'confirm', 'rework'],
  );
  await click(a, '派发第 2 轮');
  await b.getByText('进行中', { exact: true }).waitFor();
  review();
  await a.getByLabel('验收意见').fill('核实通过');
  await click(a, '验收通过');
  await b.getByText('已完成', { exact: true }).waitFor();
  assert.deepEqual(
    writes.map((w) => w[0]),
    ['reply', 'confirm', 'rework', 'dispatch', 'confirm'],
  );
  assert.equal(await a.getByLabel('业务草稿').inputValue(), '保留业务');
  assert.equal(await a.getByLabel('对话', { exact: true }).inputValue(), '保留对话');
  assert.deepEqual(auth, new Set(['cookie', 'bearer']));
  update({
    id: 'new-question',
    title: '另一项求助',
    kind: 'question',
    actions: ['reply'],
    status: 'running',
    evidence: null,
    question: {
      question_id: 'different',
      status: 'open',
      prompt: '等待输入',
      runtime_state: 'waiting_input',
    },
  });
  await a.getByLabel('回复内容').fill('不能跨授权保留');
  const before = snapshots;
  async function until(check) {
    for (let i = 0; i < 100; i++) {
      if (check()) return;
      await new Promise((r) => setTimeout(r, 50));
    }
    throw Error('stream timeout');
  }
  await until(() => streams.size === 2);
  for (const res of streams) res.end();
  await until(() => snapshots >= before + 2 && streams.size === 2);
  await click(a, '待办通知');
  await a.locator('.wi-row').click();
  await a.getByLabel('回复内容').waitFor();
  assert.equal(await a.getByLabel('回复内容').inputValue(), '');
  await a.getByLabel('回复内容').fill('不可外泄');
  revoked = true;
  // No SSE event, stream reset or change to the work.
  for (const p of pages) await p.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  for (const p of pages) await p.locator('.wi-panel').waitFor({ state: 'hidden' });
  assert.equal(await a.locator('.wi-nav b').count(), 0);
  assert.equal(await a.locator('.wi-amber').count(), 0);
  console.log(
    'PASS Chrome Cookie + Bearer, read sync, drafts, reply, receipt, rework, explicit dispatch, acceptance, revoked stream',
  );
} finally {
  await browser.close();
  server.closeAllConnections();
  server.close();
}
