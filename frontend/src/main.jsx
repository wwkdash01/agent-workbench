import React, { useEffect, useRef, useState } from "react";
import {createRoot} from "react-dom/client";
import "./theme.css";
import Checks from "./Checks";

const Desk = React.lazy(()=>import("./Desk"));
function deskRoute() {
  const path = location.pathname;
  return path === '/example' || path === '/workbench/chat' || path.startsWith('/workspace/');
}
const messages = {
  401: "本次登录未完成，请重新登录。",
  403: "账号未启用或尚未分配此应用，请联系管理员。",
  503: "身份服务暂时不可用，请稍后重试。",
};
function Arrow() {
  return <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M4 12h15m-6-6 6 6-6 6"/></svg>
}
function Mark(){
  return <svg width="32" height="32" viewBox="0 0 32 32" fill="none" aria-hidden="true">
    <rect width="32" height="32" rx="9" fill="#096457"/><path d="m6 10 5 13 5-13 5 13 5-13" stroke="white" strokeWidth="2.5" strokeLinejoin="round"/>
  </svg>
}
function App() {
  const [user, setUser] = useState();
  const [error, setError] = useState("");
  const [check, setCheck] = useState("");
  const sequence = useRef(0);
  const channel = useRef(null);
  async function load(initial = false) {
    const seq = ++sequence.current;
    setCheck("");
    try {
      const res = await fetch("/api/me", {cache:"no-store"});
      const next = res.ok ? await res.json() : null;
      if (seq !== sequence.current) return;
      if (res.ok) {
        if (initial && location.pathname === '/workspace') {
          const dest = sessionStorage.getItem('workbench.return');
          sessionStorage.removeItem('workbench.return');
          if (dest && (dest === '/example' || dest === '/workbench/chat' || dest.startsWith('/workspace/'))) {
            const u=new URL(dest,location.origin);
            if (u.origin === location.origin) history.replaceState(null, '', dest);
          }
        }
        setUser(next);
        setError("");
      } else {
        setUser(null);
        setError(res.status === 401 ? "" : messages[res.status] || messages[503]);
        if (initial && res.status === 401 && (deskRoute() || location.pathname === "/workspace")) {
          if(deskRoute()) sessionStorage.setItem("workbench.return",location.pathname+location.search);
          location.replace("/auth/login");
        }
      }
    } catch {if (seq === sequence.current) {setUser(null); setError(messages[503]);}}
  }
  useEffect(() => {
    // Share only a recheck signal. Each tab resolves the current user server-side.
    const bus = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("workbench.session");
    channel.current = bus;
    if (bus) {
      bus.onmessage = () => load();
      bus.postMessage("check");
    }
    const code = new URLSearchParams(location.search).get("error");
    if (code && Object.hasOwn(messages, code)) {
      setUser(null);
      setError(messages[code]);
      history.replaceState(null, "", "/");
    } else load(true);
    const onShow = e => {if (e.persisted) load();};
    window.addEventListener("pageshow", onShow);
    const checkVisible = () => { if (!document.hidden && sequence.current) load(); };
    document.addEventListener("visibilitychange", checkVisible);
    return () => {
      bus?.close();
      channel.current = null;
      sequence.current++;
      window.removeEventListener("pageshow", onShow);
      document.removeEventListener("visibilitychange", checkVisible);
    };
  }, []);
  async function logout() {
    sequence.current++;
    try {
      const res = await fetch("/auth/logout", {method:"POST"});
      if (res.ok) {channel.current?.postMessage("check"); return location.replace("/");}
    } catch {}
    setError("退出未完成，请重试。");
  }
  async function restricted(){
    try {
      const res = await fetch("/api/restricted");
      if (res.status === 403) {
        const body = await res.json();
        if (body.detail === "当前账号未获得该业务权限") return setCheck(body.detail);
      }
      await load();
    } catch {setCheck("暂时无法核验，请稍后再试。");}
  }
  if (user && location.pathname==="/workspace/check") return <Checks key={user.id} user={user}/>;
  if (user && deskRoute()) {
    return <React.Suspense fallback={<p>正在加载工作台…</p>}><Desk key={user.id} user={user} logout={logout}/></React.Suspense>;
  }
  return <div className="identity">
    <header><Mark/>Workbench<span className="divide"/>工作台{user && <button className="quiet" onClick={logout}>退出应用</button>}</header>
    <main>
      <div className="motif" aria-hidden="true">{[0,1,2,3].map(i=><i key={i}/>)}</div>
      <section>
        <div className="kicker"><span/> {user?"当前身份":"统一身份登录"}</div>
        <h1>{user ? "你好，" + user.display_name : "进入工作台"}</h1>
        {user === undefined ? <p>正在核验登录状态…</p> : user ? <>
          <p>已通过 HQIT 认证。业务功能按权限开放。</p>
          <dl><dt>应用用户 ID</dt><dd>{user.id}</dd><dt>身份来源</dt><dd>HQIT-IdP</dd></dl>
          <a href="/example">打开工作台<Arrow/></a>
          <div className="row"><button onClick={restricted}>检查受限操作<Arrow/></button>
          <button className="light" onClick={() => load()}>刷新身份</button></div>
          <a href="/workspace/check" className="light">接入自检</a>
          <div role="status">{check}</div>
        </> : <>
          <p>使用企业账号登录。首次进入时，系统会为你创建应用身份。</p>
          <a href="/auth/login">使用 HQIT 登录<Arrow/></a>
        </>}
        {error && <div role="alert">{error}</div>}
      </section>
    </main>
    <footer>Agent Workbench<span>HQIT-IdP</span></footer>
  </div>;
}
createRoot(document.getElementById("root")).render(<App/>);
