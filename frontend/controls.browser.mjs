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
  window.writes=0;window.reads=0;
  root.render(<Form fields={fields}
    actions={[{key:"read",label:"查看",onClick:()=>window.reads++}]}
    onSubmit={()=>window.writes++}/>);
 `}});
const browser=await chromium.launch({channel:'chrome'});
try{
  const p=await browser.newPage();
  await p.setContent('<div id="root"></div>');
  await p.addScriptTag({content:built.outputFiles[0].text});
  await p.getByText('提交').click();
  assert.equal(await p.locator('[aria-invalid=true]').count(),2);
  await p.getByLabel('对象').fill('我的草稿');
  await p.getByLabel('负责人').selectOption('di');
  await p.getByText('查看').click();
  assert.equal(await p.evaluate(()=>window.reads),1);
  assert.equal(await p.evaluate(()=>window.writes),0);
  await p.getByText('提交').click();
  assert.equal(await p.evaluate(()=>window.writes),1);
  console.log('PASS real controls, invalid input, independent button and manual submit');
}finally{await browser.close()}
