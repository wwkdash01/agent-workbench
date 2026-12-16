import {useState,useRef,type ReactNode,type ComponentType} from 'react';
import {CopilotChat,CopilotKitProvider,useAgent} from '@copilotkit/react-core/v2';
import '@copilotkit/react-core/v2/styles.css';
import {platformPage} from './pages';
import {newId,type Selection} from './client';
import {useSession,ConversationSettings} from './context';
import {Conversation} from './Conversation';

type Options = {
  fallback: ReactNode;
  runtimeUrl: string;
  headers?: () => Record<string,string>;
  tool: ComponentType<{name:string;result?:string;toolCallId:string}>;
  suggestions: (selected?:Selection)=>string[];
  referenceValue?: (selected:Selection)=>unknown;
};
export default function Chat(props:Options) {
  const {thread}=useSession();
  return <Session key={thread} {...props}/>;
}

function Session({fallback,runtimeUrl,headers:auth,tool,suggestions,referenceValue}:Options){
  const {thread,reference,api,connections,go}=useSession();
  const [mode,choose]=useState('');
  const [target,setTarget]=useState('');
  const [busy,setBusy]=useState(false);
  const [status,display]=useState('');
  const follow=useRef('');
  async function connect(audience:string,op:string){
    if(busy)return;
    if(op==='disconnect'&&!confirm('确认解除该平台的工具授权？'))return;
    setBusy(true);
    try{
      const r=await api<{connected:boolean;authorization_url?:string}>('connections/'+audience+'/'+op,{});
      if(op==='start'&&r.authorization_url){window.location.assign(r.authorization_url);return}
      display(audience+(r.connected?' 已连接':' 未连接'));
    }catch{display('连接状态无法核实，请稍后查询')}
    finally{setBusy(false)}
  }
  const [failed,setFailed]=useState(false);
  const [error,setError]=useState('');
  const selection=useRef('');
  const prepare=()=>{
    setError('');
    follow.current='';
    if(mode){
      if(!connections|| (mode==='dios'&&!/^[a-zA-Z0-9_-]{1,128}$/.test(target))){
        setError('请确认跟随目标和连接权限');return false;
      }
      const call=newId();
      const path=mode==='non1'?'/workforce/work':'/dios/access/targets/'+target;
      const page=platformPage(path+'?follow='+call);
      if(!page){setError('未登记跟随页面，本轮未发送');return false}
      go(page.route);
      follow.current=mode+':'+call;
      choose('');
    }
    selection.current=reference?encodeURIComponent(JSON.stringify(referenceValue?.(reference) ?? reference)):'';
    return true;
  };
  if(failed)return <>{fallback}<button className="aw-quick" onClick={()=>setFailed(false)}>重新连接</button></>;
  return <ConversationSettings.Provider value={{prepare,error,tool,suggestions:suggestions(reference)}}>
    {connections&&<details className="aw-connections">
      <summary>平台连接 · {mode?'本轮跟随 '+mode:'直接办理'}</summary>
      {['non1','dios'].map(a=><div key={a}>
        <strong>{a==='non1'?'No.N1':'DiOS'}</strong>
        {['status','start','disconnect'].map((op,i)=><button key={op} disabled={busy} onClick={()=>void connect(a,op)}>{['查询','连接','解除'][i]}</button>)}
      </div>)}
      <span role="status">{status}</span>
      <label>下一轮 <select value={mode} onChange={e=>choose(e.target.value)}>
        <option value="">直接办理</option><option value="non1">跟随 No.N1 工作</option><option value="dios">跟随 DiOS 配置</option>
      </select></label>
      {mode==='dios'&&<input aria-label="目标智能体 ID" placeholder="目标智能体 ID" value={target} onChange={e=>setTarget(e.target.value)}/>}
    </details>}
    <CopilotKitProvider runtimeUrl={runtimeUrl}
      headers={() => {
        const headers:Record<string,string>={...auth?.()};
        if(follow.current)headers['X-Workbench-Follow']=follow.current;
        if(selection.current)headers['X-Workbench-Reference']=selection.current;
        return headers;
      }}
      showDevConsole={false} enableInspector={false} showIntelligenceIndicator={false}
      defaultWebMCPTools={false} onError={({code})=>{
        if(code==='runtime_info_fetch_failed'||code==='agent_connect_failed')setFailed(true);
        else setError('本轮未正常完成，请核对执行结果。');
      }}>
      <ConnectedChat threadId={thread}/>
    </CopilotKitProvider>
  </ConversationSettings.Provider>;
}

function ConnectedChat({threadId}:{threadId:string}){
  const {isReady}=useAgent();
  if(!isReady)return <p className="wb-placeholder">正在加载助手…</p>;
  return <CopilotChat threadId={threadId} inspectorTools={false} chatView={Conversation}/>;
}
