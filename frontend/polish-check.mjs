// Customer-facing UI regression. All APIs are mocked; no settings/mail/AI writes.
import {chromium,expect} from '@playwright/test';
const browser=await chromium.launch();
try {
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  await page.addInitScript(()=>sessionStorage.setItem('csrf','fixture'));
  const errors=[],dialogs=[],writes=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('dialog',dialog=>{dialogs.push(dialog.message());dialog.dismiss();});
  let paused=true,online=true,connected=true,configured=true,role='owner';
  const periods={today:{total:2,categorized:1,needs_review:1},week:{total:7,categorized:6,needs_review:1},month:{total:20,categorized:18,needs_review:2},lifetime:{total:100,categorized:96,needs_review:4}};
  const category={id:1,name:'Hotel Reservation',count:1,description:'Confirmed bookings',extraction_fields:['hotel_name'],archived_at:null};
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    let data;
    if(path==='/auth/me')data={id:1,company_id:1,name:'Owner',role};
    else if(path==='/dashboard/workspace') {
      const counts=periods[url.searchParams.get('period')||'today'];
      data={overview:{company:{id:1,name:'Test Travel'},counts:{...counts,pending:0},categories:[{...category,count:counts.categorized}],classification_connected:true,reply_mode:'disabled',demo:true},mail:{items:[],total:counts.total,page:1,limit:20}};
    } else if(path==='/dashboard/system')data={backend:'online',database:'online',n8n:online?'online':'unavailable',worker:{alive:online},n8n_editor:'http://localhost:5678',anthropic_configured:configured,ai_processing_paused:paused,automatic_ai_pending:0,
      accounts:connected?[{id:3,email_address:'office@example.test',enabled:true,connection_status:'connected',last_success_at:new Date().toISOString(),last_error:null}]:[],
      jobs:[{kind:'classify',status:'done',count:100},{kind:'ingest',status:'done',count:100}],
      failures:[{id:9,kind:'classify',status:'done',attempts:1,last_error:'Demo inbox cleared by owner; historical jobs held.',automatic_eligible:true}]};
    else if(path==='/dashboard/ai/processing'&&route.request().method()==='POST') {
      const payload=JSON.parse(route.request().postData());writes.push({path,payload});paused=payload.paused;data={ai_processing_paused:paused};
    } else if(path.startsWith('/dashboard/')||path.startsWith('/auth/')||path.startsWith('/workflow/'))return route.abort();
    else return route.continue();
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  await page.goto('http://127.0.0.1:8010/app');
  const card=page.locator('.stats>div').first(),period=page.getByLabel('Messages from');
  await expect(period).toHaveValue('today');
  expect(await period.evaluate(element=>element.closest('.stats>div')!==null)).toBe(true);
  await expect(page.getByText('Counts and categories follow this period.',{exact:true})).toHaveCount(0);
  await expect(page.getByText('Messages from',{exact:true})).toHaveCount(0);
  await expect(page.getByText('n8n configured',{exact:true})).toHaveCount(0);
  await expect(page.locator('.page-heading .eyebrow,.page-heading .muted')).toHaveCount(0);
  const selectBox=await period.boundingBox(),cardBox=await card.boundingBox();
  expect(selectBox.x+selectBox.width<=cardBox.x+cardBox.width).toBe(true);
  expect(selectBox.y-cardBox.y).toBeLessThan(40);
  for(const choice of ['today','week','month','lifetime','today']) {
    await period.selectOption(choice);
    await expect(card.locator('strong')).toHaveText(String(periods[choice].total));
    await expect(page.locator('.stats>div').nth(1).locator('strong')).toHaveText(String(periods[choice].categorized));
    await expect(page.getByRole('button',{name:`Hotel Reservation ${periods[choice].categorized}`,exact:true})).toBeVisible();
  }
  await page.getByRole('button',{name:'Workspace settings',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Integration configuration',exact:true})).toHaveCount(0);
  await expect(page.getByText('Categories belong to this company only.',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Add category',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Delete unused',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Mailbox settings',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Connected mailbox',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Mailbox settings',exact:true})).toHaveClass(/active/);
  await expect(page.getByRole('button',{name:'All messages',exact:false})).not.toHaveClass(/active/);
  await expect(page.locator('.mailbox-heading')).toContainText('Connected');
  await expect(page.locator('.diagnostics')).not.toHaveAttribute('open');
  await expect(page.locator('.service-status')).toBeHidden();
  await expect(page.locator('.queue-counts')).toBeHidden();
  await expect(page.locator('.operations .error')).toHaveCount(0);
  expect(writes.length).toBe(0);
  await page.getByRole('button',{name:'Resume AI processing',exact:true}).click();
  await expect(page.getByRole('button',{name:'Pause AI processing',exact:true})).toBeVisible();
  expect(dialogs).toEqual([]);expect(writes).toEqual([{path:'/dashboard/ai/processing',payload:{paused:false}}]);
  await page.getByRole('button',{name:'Pause AI processing',exact:true}).click();
  await expect(page.getByRole('button',{name:'Resume AI processing',exact:true})).toBeVisible();
  expect(dialogs).toEqual([]);expect(writes.length).toBe(2);
  await page.getByText('Advanced settings',{exact:true}).click();
  await expect(page.locator('.service-status-row')).toHaveCount(4);
  await expect(page.locator('.queue-counts')).toContainText('Email analysis · Completed: 100');
  await expect(page.getByText('Demo inbox cleared by owner; historical jobs held.',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Retry processing',exact:true})).toHaveCount(0);
  await page.getByText('Advanced settings',{exact:true}).click();
  for(const theme of ['dark','light']) {
    await page.getByLabel('Appearance',{exact:true}).selectOption(theme);
    await expect(page.locator('.mailbox-settings')).toHaveCSS('background-color',theme==='dark'?'rgb(25, 42, 39)':'rgb(255, 255, 255)');
    await page.screenshot({path:`../.local/mailbox-clean-${theme}.png`,fullPage:true});
  }
  online=false;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('Mailbox services need attention');
  online=true;connected=false;configured=false;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByLabel('Gmail address')).toBeVisible();
  await expect(page.getByText('Setup required',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Resume AI processing',exact:true})).toBeDisabled();
  connected=true;configured=true;
  await page.getByRole('button',{name:'All messages',exact:false}).click();
  for(const width of [1440,768,390]) {
    await page.setViewportSize({width,height:900});
    await expect(period).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  }
  await page.getByLabel('Appearance',{exact:true}).selectOption('dark');
  await expect(card.locator('.stats-header>span')).toHaveCSS('color','rgb(185, 207, 195)');
  await page.screenshot({path:'../.local/inbox-clean-dark.png',fullPage:true});
  role='staff';await page.reload();
  await expect(page.locator('.stats')).toBeVisible();
  await expect(page.getByRole('button',{name:'Mailbox settings',exact:true})).toHaveCount(0);
  expect(writes.length).toBe(2);expect(errors).toEqual([]);
  console.log('Professional UI passed: in-card period/counts, no setup clutter, collapsed diagnostics, popup-free explicit resume/pause, completed-job filtering, real service errors, onboarding, owner-only controls, themes and responsive layout. All APIs mocked; no paid requests or persistent changes.');
} finally {await browser.close();}
