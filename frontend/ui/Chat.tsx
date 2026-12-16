import {useState,useRef,type ReactNode,type ComponentType} from 'react';
import {CopilotChat,CopilotKitProvider,useAgent} from '@copilotkit/react-core/v2';
import '@copilotkit/react-core/v2/styles.css';
import {type Selection} from './client';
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
  const {thread,reference,api,connections}=useSession();
  const [busy,setBusy]=useState(false);
  const [status,display]=useState('');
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
    selection.current=reference?encodeURIComponent(JSON.stringify(referenceValue?.(reference) ?? reference)):'';
    return true;
  };
  if(failed)return <>{fallback}<button className="aw-quick" onClick={()=>setFailed(false)}>重新连接</button></>;
  return <ConversationSettings.Provider value={{prepare,error,tool,suggestions:suggestions(reference)}}>
    {connections&&<details className="aw-connections">
      <summary>平台连接</summary>
      {['non1','dios'].map(a=><div key={a}>
        <strong>{a==='non1'?'No.N1':'DiOS'}</strong>
        {['status','start','disconnect'].map((op,i)=><button key={op} disabled={busy} onClick={()=>void connect(a,op)}>{['查询','连接','解除'][i]}</button>)}
      </div>)}
      <span role="status">{status}</span>
    </details>}
    <CopilotKitProvider runtimeUrl={runtimeUrl}
      headers={() => {
        const headers:Record<string,string>={...auth?.()};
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
