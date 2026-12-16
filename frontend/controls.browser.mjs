// Bundle only the public component and render real controls in Chrome.
import assert from 'node:assert/strict';
import {build} from 'esbuild';
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const built=await build({write:false,bundle:true,jsx:'automatic',define:{'process.env.NODE_ENV':'"production"'},
 stdin:{loader:'jsx',resolveDir:process.cwd(),contents:`
  import {createRoot} from 'react-dom/client';
  import Form from './ui/controls/ActionForm';
  const root=createRoot(document.querySelector('#root'));
  const fields=[{name:'what',label:'对象'},{name:'who',label:'负责人',options:[{label:'小迪',value:'di'}]}];
  window.receipts=[];window.writes=0;window.reads=0;
  window.show=(intent,ready=true)=>root.render(<Form fields={fields} intent={intent} ready={ready}
    actions={[{key:"read",label:"查看",onClick:()=>window.reads++}]}
    onSubmit={()=>window.writes++} readback={(id,values)=>window.receipts.push([id,values])}/>);
  window.show(null);
 `}});
const browser=await chromium.launch({channel:'chrome'});
try{
  const p=await browser.newPage();
  await p.setContent('<div id="root"></div>');
  await p.addScriptTag({content:built.outputFiles[0].text});
  const values={what:'A01',who:'di'};
  const apply=(id,v=values,ready=true)=>p.evaluate(([id,values,ready])=>window.show({id,values},ready),[id,v,ready]);
  const wait=n=>p.waitForFunction(n=>window.receipts.length===n,n,{timeout:1800});
  await apply('a');await wait(1);
  assert.equal(await p.locator('[data-highlighted=true]').count(),2);
  assert.equal(await p.locator('button[type=submit]').isDisabled(),true);
  await apply('a');await p.waitForTimeout(50);
  await apply('b',{...values,who:'wrong'});await wait(2);
  await apply('c',{...values,other:'unknown'});await wait(3);
  await apply('d',values,false);await wait(4);
  await p.evaluate(()=>window.show(null));
  await p.getByLabel('对象').fill('我的草稿');
  await apply('e');await wait(5);
  assert.equal(await p.getByLabel('对象').inputValue(),'我的草稿');
  assert.deepEqual(await p.evaluate(()=>window.receipts),[['a',values],['b',null],['c',null],['d',null],['e',null]]);
  assert.equal(await p.evaluate(()=>window.writes),0);
  await p.evaluate(()=>window.show(null));
  await p.getByText('查看').click();
  assert.equal(await p.evaluate(()=>window.reads),1);
  assert.equal(await p.evaluate(()=>window.writes),0);
  await p.getByText('提交').click();
  assert.equal(await p.evaluate(()=>window.writes),1);
  console.log('PASS real controls, invalid input, dirty draft, duplicate intent, independent button and manual submit');
}finally{await browser.close()}
