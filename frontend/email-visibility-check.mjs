// All application/provider requests are mocked or blocked. Never runs AI/sends.
// Optional --stored-email reads that connected-account email via READ ONLY SQL
// and renders its original HTML in memory, without copying it into a fixture.
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {chromium,expect} from '@playwright/test';

const storedIndex=process.argv.indexOf('--stored-email');
const storedId=storedIndex>=0?Number(process.argv[storedIndex+1]):null;
if(storedId!==null&&(!Number.isSafeInteger(storedId)||storedId<1))throw Error('Invalid email ID');
let stored;
let verifyStored;
if(storedId!==null) {
  const code=`import json,sys
from local_config import load_config
settings=load_config('.local/customer-runtime')
from database import get_db_connection
with get_db_connection() as connection:
    connection.execute('SET TRANSACTION READ ONLY')
    row=connection.execute('SELECT id,body,body_html FROM emails WHERE id=%s AND email_account_id=%s',(int(sys.argv[1]),int(settings['CONNECTED_GMAIL_ACCOUNT_ID']))).fetchone()
    if not row: raise SystemExit('Connected-account email not found')
    print(json.dumps(row))`;
  const read=()=>execFileSync(fileURLToPath(new URL('../.venv/Scripts/python.exe',import.meta.url)),['-B','-c',code,String(storedId)],{cwd:'..',encoding:'utf8'});
  const original=read();stored=JSON.parse(original);
  const digest=text=>createHash('sha256').update(text).digest('hex');
  verifyStored=()=>expect(digest(read())).toBe(digest(original));
}
const fixture=`<html><head><style>
  .mobile-logo{display:none}
  .css-hidden{display:none!important}
  .cascade-visible{display:none}
  @media only screen and (max-width:600px){
    .desktop-logo{display:none!important}
    .mobile-logo{display:block!important}
  }
  @import url("https://sender.example.test/untrusted.css");
</style></head><body style="background-color:#eeeeee">
  <div style="display:none!important;opacity:0">Hidden preheader</div>
  <div style="background-color:#ffffff">
    <img class="desktop-logo" width="200" src="https://sender.example.test/desktop.png" alt="Desktop logo">
    <img class="mobile-logo" style="display:none" width="150" src="https://sender.example.test/mobile.png" alt="Mobile logo">
    <p>Actual email message</p><p>Tori 💜</p>
    <p style="color:#ffffff;font-size:8px">Thank you for being part of our community.
      <strong>Managing Your Communication Preferences</strong><a href="https://sender.example.test/preferences">Hidden preferences link</a>
    </p>
    <p>Useful information after the signature</p>
    <a href="https://example.test/unsubscribe">Unsubscribe</a>
    <p class="css-hidden" style="display:block">CSS-hidden text</p>
    <p class="cascade-visible" style="display:block">Inline override remains visible</p>
    <p style="color:white;background-color:purple;font-size:8px">White text on a coloured background remains</p>
    <p style="color:#fff;font-size:16px">Normal-size concealed text</p>
    <p style="color:#fff;background:linear-gradient(purple,black)">White text over a gradient remains</p>
    <p style="opacity:0">Invisible tracking text</p><p style="color:transparent">Transparent text</p>
    <div style="visibility:hidden">Hidden parent text<span style="visibility:visible">Visible child override</span></div>
    <img src="https://sender.example.test/pixel.gif" width="1" height="1" alt="Tracking pixel">
    <script>window.parent.hacked=true</script><img src=x onerror="window.parent.hacked=true">
    <a href="javascript:alert(1)">Unsafe link</a><form><input value="secret"></form>
  </div>
</body></html>`;
const browser=await chromium.launch();
try {
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  await page.addInitScript(()=>sessionStorage.setItem('csrf','fixture'));
  const errors=[];const remoteRequests=[];
  page.on('pageerror',error=>errors.push(error.message));
  let externalRequests=0,readCalls=0;
  const image=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/1ioAAAAASUVORK5CYII=','base64');
  const html=stored?.body_html||fixture;
  const email={id:1,subject:'Visibility regression',sender:'sender@example.test',body:stored?.body||'Actual email message',body_html:html,received_at:new Date().toISOString(),is_unread:false,gmail_message_id:'fixture'};
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(url.origin!=='http://127.0.0.1:8010') {
      externalRequests++;remoteRequests.push(url.pathname);
      // Sender images/CSS never reach the real internet, even after consent.
      return route.fulfill({contentType:'image/png',body:image});
    }
    let data;
    if(path==='/auth/me')data={id:1,company_id:1,name:'Fixture owner',role:'owner'};
    else if(path==='/dashboard/workspace')data={overview:{company:{id:1,name:'Fixture'},counts:{total:1,categorized:0,needs_review:0,pending:1},categories:[],classification_connected:false,reply_mode:'disabled',demo:true},mail:{items:[{...email,preview:'Email message',classification_status:'pending'}],total:1,page:1,limit:20}};
    else if(path==='/dashboard/emails/1')data={email,interpretation:null,can_reply:false,replies:[],thread:[],attachments:[]};
    else if(path==='/dashboard/emails/1/read'){readCalls++;data={id:1,is_unread:false};}
    else if(path.startsWith('/auth/')||path.startsWith('/dashboard/')||path.startsWith('/workflow/'))return route.abort();
    else return route.continue();
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  await page.goto('http://127.0.0.1:8010/app');
  await page.locator('.mail-row').click();
  const reader=page.frameLocator('iframe[title="Email message"]');
  const absent=async text=>expect.poll(()=>reader.locator('body').evaluate((body,needle)=>body.textContent.includes(needle),text)).toBe(false);
  await absent('Thank you for being part');await absent('Managing Your Communication');
  expect(externalRequests).toBe(0);expect(readCalls).toBe(0);
  if(stored) {
    await expect(reader.locator('body')).toContainText('Every trading video');
    await expect(reader.locator('body')).toContainText('Tori');
    await expect(reader.getByRole('link',{name:'Save your free seat here'})).toBeVisible();
    await expect(reader.locator('.image-placeholder')).toHaveCount(1);
  } else {
    for(const text of ['Hidden preheader','CSS-hidden text','Invisible tracking text','Transparent text','Hidden parent text','Hidden preferences link','Normal-size concealed text'])await absent(text);
    for(const text of ['Actual email message','Useful information after the signature','Inline override remains visible','White text on a coloured background remains','White text over a gradient remains','Visible child override'])await expect(reader.locator('body')).toContainText(text);
    await expect(reader.getByRole('link',{name:'Unsubscribe',exact:true})).toBeVisible();
    await expect(reader.getByText('Unsafe link',{exact:true})).not.toHaveAttribute('href');
    await expect(reader.getByText('[Image: Desktop logo]',{exact:true})).toBeVisible();
    await absent('Mobile logo');await absent('Tracking pixel');
  }
  await expect(reader.locator('[style],[class]:not(.image-placeholder),script,form,input,style:not(head style)')).toHaveCount(0);
  expect(await page.evaluate(()=>window.hacked)).toBeUndefined();
  await page.getByRole('button',{name:'Show images',exact:true}).click();
  await expect(reader.locator('img')).toHaveCount(1);
  await expect.poll(()=>externalRequests).toBeGreaterThan(0);
  await expect(reader.locator('img')).toHaveAttribute('width','200');
  await absent('Thank you for being part');
  for(const theme of ['dark','light']) {
    await page.getByLabel('Appearance',{exact:true}).selectOption(theme);
    await expect(reader.locator('body')).toHaveCSS('color',theme==='dark'?'rgb(237, 247, 241)':'rgb(32, 51, 43)');
    await absent('Thank you for being part');
  }
  await page.setViewportSize({width:390,height:844});
  await expect(reader.locator('img')).toHaveCount(1);
  await expect(reader.locator('img')).toHaveAttribute('width','150');
  await absent('Thank you for being part');
  await page.setViewportSize({width:1440,height:1000});
  await expect(reader.locator('img')).toHaveAttribute('width','200');
  expect(remoteRequests.some(path=>path.endsWith('.css')||path.endsWith('pixel.gif'))).toBe(false);
  if(verifyStored)verifyStored();
  if(errors.length)throw Error(errors.join(';'));
  console.log(stored?'Stored Tori email display passed: hidden footer absent, main text/link retained, one responsive logo, both themes. Original data unchanged; all provider requests mocked.':'Visibility regression passed: hidden footer/preheader, responsive logo/cascade, visible text after signature, links, tracking pixel, theme and HTML safety. All requests mocked; no AI calls or sends.');
} finally {await browser.close();}
