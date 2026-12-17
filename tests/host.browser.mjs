import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE);
const {site,session,enabled,key}=JSON.parse(readFileSync(0,'utf8'));
const browser=await chromium.launch({channel:'chrome'});
const p=await browser.newPage({viewport:{width:1500,height:1020}});
p.setDefaultTimeout(8500);
const errors=[];
try {
  await p.context().addCookies([{name:'workbench_session',value:session,url:site,httpOnly:true}]);
  p.on('pageerror',e=>errors.push(e.message.slice(0,100)));
  p.on('response',r=>{if(r.status()>=400)errors.push([new URL(r.url()).pathname,r.status()])});
  await p.route('**/*',r=>new URL(r.request().url()).origin===site?r.continue():r.abort());
  if(enabled) {
    await p.route('**/workforce/api/v1/**', r=>{
      assert.equal(r.request().method(),'GET');
      const body=r.request().url().endsWith('/state')?
        {access:{dispatch_allowed:false},employees:[{id:'demo'}]}:[{id:'another'}];
      return r.fulfill({json:body});
    });
  }
  await p.goto(site+'/workspace/check');
  await p.getByText('运行只读检查').click();
  await p.getByText('应用数据库',{exact:true}).waitFor();
  if(enabled) {
    await p.getByText('缺少输入',{exact:true}).waitFor();
    await p.getByText('未授权',{exact:true}).waitFor();
  } else await p.getByText('未启用',{exact:true}).waitFor();
  await p.goto(site+'/example');
  await p.getByLabel('核查对象').fill('A01');
  await p.getByLabel('核查重点').selectOption('quality');
  await p.getByText('保存核查单',{exact:true}).click();
  await p.getByText('核查单已保存',{exact:true}).waitFor();
  await p.reload();
  await p.getByText('A01',{exact:true}).first().waitFor();
  await p.getByText('读取记录',{exact:true}).click();
  await p.getByText('已读取记录',{exact:true}).waitFor();
  if(enabled){
    await p.getByText('引用到对话',{exact:true}).click();
    const box=p.locator('.aw-input textarea');
    await box.fill('读取这一条');
    await box.press('Enter');
    await p.getByText('Checked 1',{exact:true}).first().waitFor();
    await p.reload();
    await p.getByText('Checked 1',{exact:true}).first().waitFor();
    await box.fill('继续');
    await box.press('Enter');
    await p.getByText('Checked 2',{exact:true}).first().waitFor();
  }
  if(key){
    // Observe the wire from the test only. The plain HTML page has no scripts.
    await p.addInitScript(()=>{
      window.visibility=[];
      addEventListener('message',e=>{
        if(e.source===parent && e.origin===location.origin && e.data?.type==='workbench.visibility')
          window.visibility.push(e.data);
      });
    });
    await p.goto(site+'/example');
    await p.getByLabel('打开工作区').first().click();
    await p.locator('.aw-picker button').filter({hasText:'No.N1 工作'}).click();
    const frame=p.frameLocator('.aw-external iframe');
    await frame.getByText('count=0').waitFor();
    await frame.locator('input').fill('draft');
    const child=p.frames().find(f=>f.url()===site+'/workforce/work');
    const visible=async wanted=>{
      await child.waitForFunction(v=>window.visibility.at(-1)?.visible===v,wanted);
      assert.deepEqual(await child.evaluate(()=>window.visibility.at(-1)),
        {type:'workbench.visibility',visible:wanted});
    };
    await visible(true);
    await p.locator('.aw-tabs a').filter({hasText:'核查单'}).click();
    await visible(false);
    await p.locator('.aw-tabs a').filter({hasText:'No.N1 工作'}).click();
    await visible(true);
    assert.equal(await frame.locator('input').inputValue(),'draft');
    // Node process calls MCP outside Chrome. No secret is delivered to the page.
    const rpc=await fetch(site+'/plain-mcp',{method:'POST',headers:{
      Authorization:'Bearer '+key,Accept:'application/json, text/event-stream','Content-Type':'application/json'
    },body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/call',params:{name:'record',arguments:{}}})});
    assert.equal((await rpc.json()).result.content[0].text,'saved');
    await frame.getByText('count=0').waitFor();
    await p.getByLabel('刷新网页').click();
    await frame.getByText('count=1').waitFor();
    console.log('AN12 plain HTML reads=0,1 writes=1 visibility=true,false,true draft preserved');
  }
  assert.deepEqual(errors,[]);
} catch(e) {
  console.log(errors, (await p.locator('body').innerText()).slice(0,220));
  throw e;
} finally {await browser.close()}
