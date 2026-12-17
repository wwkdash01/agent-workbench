import assert from 'node:assert/strict';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE);
const browser = await chromium.launch({channel: 'chrome'});
const page = await browser.newPage({viewport:{width:1360,height:760}});
const site = 'http://127.0.0.1:' + (process.env.WORKBENCH_PORT || '18781');
page.setDefaultTimeout(12000);
const errors = [];
page.on('pageerror', e => errors.push(e.message));
page.on('request', req => {
  if (new URL(req.url()).origin !== site) errors.push('Unexpected external request');
});
page.on('response', res => { if(res.status()>=400) errors.push([res.status(),new URL(res.url()).pathname]); });
try {
  await page.goto(site);
  await page.getByText('本地演示 · 未连接平台').first().waitFor();
  await page.getByText('保存核查单',{exact:true}).click();
  await page.getByText('引用到对话',{exact:true}).click();
  const box=page.locator('.aw-input textarea');
  await box.fill('帮我整理这批逆变器的到货核查步骤。');
  await box.press('Enter');
  const answer=page.getByText(/尚未派发工作/).first();
  await answer.waitFor();
  await page.getByLabel('发送消息').waitFor();
  await page.evaluate(()=>document.fonts.ready);
  if(process.env.SCREENSHOT) await page.screenshot({path:process.env.SCREENSHOT});
  await page.reload();
  await answer.waitFor();
  await page.getByText('读取记录',{exact:true}).click();
  await page.getByText('已读取记录',{exact:true}).waitFor();
  assert.deepEqual(errors,[]);
  console.log('Preview passed: save, reference, response, reload, read, no external requests.');
} catch (e) {
  console.error(errors, (await page.locator('body').innerText()).slice(0,500));
  throw e;
} finally {await browser.close();}
