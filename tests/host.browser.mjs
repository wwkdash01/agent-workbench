import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE);
const {site,session,enabled}=JSON.parse(readFileSync(0,'utf8'));
const browser=await chromium.launch({channel:'chrome'});
const p=await browser.newPage({viewport:{width:1500,height:1020}});
p.setDefaultTimeout(8500);
const errors=[];
try {
  await p.context().addCookies([{name:'workbench_session',value:session,url:site,httpOnly:true}]);
  p.on('pageerror',e=>errors.push(e.message.slice(0,100)));
  p.on('response',r=>{if(r.status()>=400)errors.push([new URL(r.url()).pathname,r.status()])});
  await p.route('**/*',r=>new URL(r.request().url()).origin===site?r.continue():r.abort());
  await p.goto(site+'/example');
  await p.getByLabel('核查对象').fill('A01');
  await p.getByLabel('核查重点').selectOption('quality');
  await p.getByText('保存核查单',{exact:true}).click();
  await p.getByText('核查单已保存',{exact:true}).waitFor();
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
  assert.deepEqual(errors,[]);
} catch(e) {
  console.log(errors, (await p.locator('body').innerText()).slice(0,220));
  throw e;
} finally {await browser.close()}
