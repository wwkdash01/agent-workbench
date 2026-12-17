import React, {lazy, Suspense, useState, useRef, useEffect} from 'react';
import {BrowserRouter} from 'react-router-dom';
import Shell from '../ui/Shell';
import {client, newId} from '../ui/client';
import {external} from '../ui/pages';
import {SessionContext} from '../ui/context';
import ActionForm from '../ui/controls/ActionForm';

const Chat = lazy(() => import('../ui/Chat'));
const api = client('/api');
const fields = [
  {name:'title', label:'核查对象'},
  {name:'focus', label:'核查重点', options:[{label:'质量',value:'quality'}, {label:'数量',value:'quantity'}]},
];
const entries = [{key:'/example',label:'核查单',icon:<span>▤</span>}];
function allowed(route) {
  if (route === '/example' || route === '/workbench/chat') return true;
  const u = new URL(route, location.origin);
  return u.origin === location.origin && u.pathname.startsWith('/workspace/') && !!external(u.pathname,u.search);
}
function Tool({name,result}) {
  let label = '工具调用';
  if (name === 'get_review') label = '读取核查单';
  if (name === 'non1_delegate_work') label = '立即委派';
  if (name === 'non1_dispatch_work') label = '派发工作';
  let status = result ? '已收到回复' : '等待回复';
  if (['non1_delegate_work', 'non1_dispatch_work'].includes(name) && result) {
    try {
      const envelope=JSON.parse(result);
      const item=(envelope?.isError===false?envelope.structuredContent:envelope)?.work_item;
      if (/^work-[a-f0-9]{32}$/.test(item?.id) && Number.isSafeInteger(item.round_number)) {
        status = item.id+' · 第 '+item.round_number+' 轮';
        if (item.execution_mode === 'independent') status += ' · 员工独立执行';
        if (item.execution_mode === 'delegated') status += ' · 代表派工人执行';
      }
    } catch {}
  }
  return <div className="wb-tool"><span>{label}</span><small>{status}</small></div>;
}

function Review({enabled,owner,preview}) {
  const session=React.useContext(SessionContext);
  const [saved,setSaved]=useState(null);
  const [notice,note]=useState('');
  const key = useRef(null);
  const lastReview='workbench:'+owner+':last-review';
  useEffect(()=>{
    const id = sessionStorage.getItem(lastReview);
    const controller=new AbortController();
    if(id && /^[a-f0-9-]{36}$/.test(id)) {
      fetch('/api/reviews/'+id, {signal:controller.signal})
        .then(r=>r.ok?r.json():null)
        .then(record=>{if(record && sessionStorage.getItem(lastReview)===id) setSaved(record);})
        .catch(()=>{});
    }
    return ()=>controller.abort();
  },[lastReview]);
  async function save(values) {
    key.current ??= newId();
    try {
      const res=await fetch('/api/reviews',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...values,id:key.current})});
      if (!res.ok) throw Error();
      setSaved(await res.json());
      sessionStorage.setItem(lastReview,key.current);
      note('核查单已保存');
      key.current=null;
    } catch {note('保存未确认。请保留原内容，先读取记录。')}
  }
  async function load() {
    try {
      const res=await fetch('/api/reviews/'+(key.current||saved.id));
      if (!res.ok) throw Error();
      setSaved(await res.json());
      key.current=null;
      note('已读取记录');
    } catch {note('未能读取核查单')}
  }
  return <article className="review">
    <header><span className="review-kicker">REVIEW</span><h2>核查单</h2></header>
    {preview && <p className="review-guide">保存下方示例或填写你的核查对象，再引用到左侧对话。</p>}
    <ActionForm fields={fields} initialValues={preview ? {title:'B01 · 逆变器到货核查',focus:'quantity'} : undefined} submitLabel="保存核查单" onSubmit={save}
      validate={v=>v.title.length>120?{title:'最多 120 字'}:{}}
      actions={[{key:'read',label:'读取记录',disabled:!saved&&!key.current,onClick:load}]}/>
    <p className="review-status" role="status">{notice}</p>
    {saved && <div className="review-result"><span><strong>{saved.title}</strong> · {saved.focus==='quality'?'质量':'数量'}</span>
      {enabled && <button onClick={()=>session.setReference({view:'review',label:saved.title,objectId:saved.id,revision:1})}>引用到对话</button>}
    </div>}
  </article>;
}
export default function Desk({user,logout}) {
  const [enabled,enable]=useState();
  useEffect(()=>{fetch('/api/features').then(r=>r.json()).then(d=>enable(d.assistant===true)).catch(()=>enable(false))},[]);
  if (enabled===undefined) return <p>正在加载工作台…</p>;
  if (!enabled) return <main className="review-off"><a href="/workspace">返回账户</a><Review owner={user.id} enabled={false}/></main>;
  return <BrowserRouter><Shell api={api} allowed={allowed} storage={'workbench:'+user.id}
    entries={entries} brand={small=><span className="starter-logo"><b>W</b>{!small && 'Workbench'}</span>}
    account={user.preview ? <span className="preview-label">本地演示 · 未连接平台</span> : <button onClick={logout}>{user.display_name} · 退出</button>}
    renderPage={()=> <Review owner={user.id} preview={user.preview} enabled/>} describe={()=>({label:'核查单',id:'review'})}
    chat={<Suspense fallback={<p>正在加载助手…</p>}><Chat runtimeUrl="/api/workbench/runtime"
        tool={Tool} suggestions={ref=>user.preview ? [ref?'生成这份单据的核查清单':'如何体验核查单？'] : []} fallback={<p>助手暂时不可用</p>}/></Suspense>} team={null}/>
  </BrowserRouter>;
}
