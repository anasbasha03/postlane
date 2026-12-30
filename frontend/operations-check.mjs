// Deterministic local-product UI checks. No provider calls or database writes.
import {chromium, expect} from '@playwright/test';
const browser = await chromium.launch();
try {
  const page = await browser.newPage({viewport:{width:1366,height:900}});
  await page.addInitScript(()=>sessionStorage.setItem('csrf','mock-csrf'));
  const errors = [], requests = [], dialogs = [];
  let aiPaused=true;
  page.on('pageerror', error => errors.push(error.message));
  page.on('dialog', dialog => {dialogs.push(dialog.message());dialog.accept();});
  const user = {id:1,company_id:1,name:'Operator',role:'owner'};
  const categories = [{id:1,name:'Reservations',count:0,extraction_fields:[],archived_at:null},
    {id:7,name:'Spam',system_role:'spam',count:1,extraction_fields:[],archived_at:null}];
  const email = {id:10,subject:'Provider spam test',sender:'test@example.test',body:'Safe https://example.test/info <script>alert(1)</script>',
    received_at:new Date().toISOString(),provider_spam:true,is_unread:true,gmail_message_id:'test-message',category_id:null,account_address:'office@example.test'};
  await page.route('**/*', async route => {
    const path = new URL(route.request().url()).pathname;
    let data;
    if(path==='/auth/me') data=user;
    else if(path==='/dashboard/workspace') data={overview:{company:{id:1,name:'Test Company'},counts:{total:1,categorized:1,needs_review:0,pending:0},categories,classification_connected:true,demo:false},
      mail:{items:[{...email,preview:'Safe text',category:'Spam',classification_status:'provider_spam'}],total:1,page:1,limit:20}};
    else if(path==='/dashboard/system') data={backend:'online',database:'online',n8n:'online',anthropic_configured:true,ai_processing_paused:aiPaused,automatic_ai_since:'2026-10-04T13:38:04Z',automatic_ai_pending:2,worker:{alive:true},n8n_editor:'http://localhost:5678',
      accounts:[{id:3,email_address:'office@example.test',enabled:true,connection_status:'reconnect_needed',last_success_at:null,last_error:'Reconnect Gmail.'}],
      jobs:[{kind:'classify',status:'failed',count:2}],failures:[{id:9,kind:'classify',status:'failed',attempts:1,last_error:'Processing failed.',automatic_eligible:true},{id:8,kind:'classify',status:'failed',attempts:8,last_error:'Historical backlog held.',automatic_eligible:false}]};
    else if(path==='/dashboard/emails/10') data={email,can_reply:false,interpretation:null,replies:[],thread:[],attachments:[{filename:'booking.pdf',mime_type:'application/pdf',size:200}]};
    else if(path==='/dashboard/ai/processing' && route.request().method()==='POST'){
      const body=JSON.parse(route.request().postData());requests.push({path,body});aiPaused=body.paused;data={ai_processing_paused:aiPaused};
    }
    else if(route.request().method()==='POST' && (path.startsWith('/dashboard/mailbox/') || path.startsWith('/dashboard/jobs/'))){
      requests.push({path,body:JSON.parse(route.request().postData()||'null')}); data={status:'scheduled'};
    } else if(path.startsWith('/dashboard/') || path.startsWith('/auth/')) return route.fulfill({status:404,body:'{}'});
    else return route.continue();
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  await page.goto('http://127.0.0.1:8010/app');
  await expect(page.getByRole('button',{name:'Unread: Provider spam test',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Unread: Provider spam test',exact:true}).click();
  await expect(page.getByRole('button',{name:'Analyze again',exact:true})).toBeDisabled();
  await expect(page.getByLabel('Confirm or change category')).toBeDisabled();
  await expect(page.getByText('booking.pdf',{exact:false})).toBeVisible();
  await expect(page.locator('.email-body a')).toHaveAttribute('href','https://example.test/info');
  await expect(page.locator('.email-body script')).toHaveCount(0);
  await page.getByRole('button',{name:'Mailbox settings',exact:true}).click();
  await expect(page.getByText('2 emails waiting',{exact:true})).toBeVisible();
  await expect(page.locator('.diagnostics')).not.toHaveAttribute('open');
  await expect(page.locator('.service-status')).toBeHidden();
  await expect(page.getByRole('button',{name:'Retry processing',exact:true})).toBeHidden();
  await expect(page.getByText('Needs reconnection',{exact:true})).toBeVisible();
  await page.getByText('Advanced settings',{exact:true}).click();
  await expect(page.locator('.service-status-row')).toHaveCount(4);
  await expect(page.getByText('Earlier processing failures (held)',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Retry processing',exact:true})).toHaveCount(1);
  await page.getByLabel('Initial email history').selectOption('days');
  await page.getByLabel('Days',{exact:true}).fill('14');
  await page.getByRole('button',{name:'Rescan chosen history'}).click();
  await expect.poll(()=>requests.length).toBe(1);
  expect(requests[0].body).toMatchObject({email_address:'office@example.test',mode:'days',days:14});
  await page.getByRole('button',{name:'Sync now',exact:true}).click();
  await expect.poll(()=>requests.length).toBe(2);
  await page.getByRole('button',{name:'Retry processing',exact:true}).click();
  await expect.poll(()=>requests.length).toBe(3);
  await page.getByText('Connection settings',{exact:true}).click();
  await page.getByLabel('Gmail address').fill('office@example.test');
  await page.getByRole('button',{name:'Verify and connect Gmail'}).click();
  await expect.poll(()=>requests.length).toBe(4);
  expect(requests[3].path).toBe('/dashboard/mailbox/connect');
  await expect(page.locator('.ai-status .tag')).toHaveText('Paused');
  const previousDialogs=dialogs.length;
  await page.getByRole('button',{name:'Resume AI processing',exact:true}).click();
  await expect(page.getByRole('button',{name:'Pause AI processing',exact:true})).toBeVisible();
  expect(requests[4]).toEqual({path:'/dashboard/ai/processing',body:{paused:false}});
  expect(dialogs.length).toBe(previousDialogs);
  await page.getByRole('button',{name:'Pause AI processing',exact:true}).click();
  await expect(page.getByRole('button',{name:'Resume AI processing',exact:true})).toBeVisible();
  expect(requests[5]).toEqual({path:'/dashboard/ai/processing',body:{paused:true}});
  expect(dialogs.length).toBe(previousDialogs);
  for(const request of requests) expect(request.body || {}).not.toHaveProperty('company_id');
  await page.getByLabel('Appearance',{exact:true}).selectOption('dark');
  await page.screenshot({path:'../.local/local-system-dark.png',fullPage:true});
  await page.setViewportSize({width:768,height:1024});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  expect(errors).toEqual([]);
  console.log('Operations UI passed: collapsed diagnostics, reconnect state, rescan, sync, retry, connect, popup-free AI pause/resume, unread, provider Spam protection, safe links, attachments, dark/tablet/mobile. No real writes, model calls or sends.');
} finally { await browser.close(); }
