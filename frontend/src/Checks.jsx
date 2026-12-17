import React, {useEffect, useRef, useState} from "react";

async function read(path, signal) {
  const response = await fetch(path,{signal:AbortSignal.any([signal,AbortSignal.timeout(18000)]),
    cache:"no-store", credentials:"same-origin",redirect:"error"});
  if (!response.ok) throw Object.assign(new Error(), {status: response.status});
  return response.json();
}

function problem(error) {
  if(error.status===403) return "未授权";
  if(error.status===401 || error.status===404) return "无法核实";
  return "不可用";
}

export default function Checks({user}) {
  const [rows,setRows]=useState([]);
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState("");
  const pending=useRef(null);
  useEffect(()=>()=>pending.current?.abort(),[]);
  async function run(){
    const controller=new AbortController();
    pending.current=controller;
    const signal=controller.signal;
    setBusy(true); setRows([]); setMessage("");
    try {
      const {rows,employee,sample}=await read("/api/check",signal);
      const add=(label,status,hint)=>rows.push({label,status,hint,owner:"No.N1 管理员"});
      if(employee){
        let state, failure="无法核实";
        try {state=await read("/workforce/api/v1/state",signal);}
        catch(error){failure=problem(error);}
        const dispatch=state?.access?.dispatch_allowed;
        add("原生会话派发资格",dispatch===true?"已授予":dispatch===false?"未授权":failure,
          "仅反映当前浏览器的 No.N1 会话。请核对账号、部门和目标员工权限。");
        let inputStatus=failure;
        if(state?.employees?.some(e=>e.id===employee)) {
          try {
            const inputs=await read("/workforce/api/v1/employees/"+encodeURIComponent(employee)+"/inputs",signal);
            if(Array.isArray(inputs)) inputStatus=(sample?inputs.some(x=>x.id===sample):inputs.length>0)?"可见":"缺少输入";
          } catch(error){inputStatus=problem(error);}
        }
        add("原生会话员工输入",inputStatus,"核对员工可见范围及登记输入。未建立同站会话时请先从原生入口登录。");
      }
      if((await read("/api/me",signal)).id!==user.id) throw {status:401};
      if(!signal.aborted) setRows(rows);
    } catch(error) {
      if(!signal.aborted) setMessage(error.status===401?"会话已失效，请重新登录。":
        [403,404].includes(error.status)?"未开放自检或未获得自检资格，请联系身份管理员。":"自检服务不可用，请联系应用部署人员。");
    } finally { if(!signal.aborted) setBusy(false); }
  }
  return <main className="starter-check">
    <nav><a href="/workspace">返回账户</a><a href="/example">打开核查单</a></nav>
    <h1>接入自检</h1>
    <p>{user.display_name} · 检查当前登录与服务连接。不会发起对话、调用业务工具、派工或处理待办。</p>
    <button disabled={busy} onClick={run}>{busy?"正在核实…":"运行只读检查"}</button>
    <div role="status">{message}</div>
    {rows.map(r=><article key={r.label}><strong>{r.label}</strong><span>{r.status}</span>
      <small>{r.owner}</small><p>{r.hint}</p></article>)}
    {rows.length>0 && <a href="/workbench/chat">进入对话，手动验证前台</a>}
  </main>;
}
