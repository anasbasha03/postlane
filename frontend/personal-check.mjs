// Personal inbox checks. Every API/provider call is mocked; no paid AI calls.
import {chromium,expect} from '@playwright/test';
const names=['LinkedIn Jobs','LinkedIn Notifications','Indeed Jobs','Crypto Related','Forex Related','FundedNext','Others','Spam'];
const categories=names.map((name,index)=>({id:20+index,name,count:0,description:'Fixture instructions',extraction_fields:[],archived_at:null,system_role:name==='Spam'?'spam':null}));
categories.push({id:1,name:'Hotel Reservation',count:0,description:'Old category',extraction_fields:[],archived_at:new Date().toISOString()});
const browser=await chromium.launch();
try {
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  const errors=[],unexpected=[];let logged=false;
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/*',async route=>{
    const path=new URL(route.request().url()).pathname;
    const user={id:1,company_id:1,name:'Alex',role:'owner'};
    let data,status=200;
    if(path==='/auth/me'){status=logged?200:401;data=logged?user:{detail:'Sign in'};}
    else if(path==='/auth/login'){logged=true;data={user,csrf_token:'fixture'};}
    else if(path==='/dashboard/workspace')data={overview:{company:{id:1,name:'Postlane Personal'},counts:{total:0,categorized:0,needs_review:0,pending:0},categories,classification_connected:true,reply_mode:'n8n',demo:false},mail:{items:[],total:0,page:1,limit:20}};
    else if(path.startsWith('/dashboard/')||path.startsWith('/auth/')||path.startsWith('/workflow/')){unexpected.push(path);return route.abort();}
    else return route.continue();
    return route.fulfill({status,contentType:'application/json',body:JSON.stringify(data)});
  });
  await page.goto('http://127.0.0.1:8010/app');
  await expect(page.getByText('YOUR PERSONAL EMAIL WORKSPACE',{exact:true})).toBeVisible();
  await expect(page.getByText('Your applications, opportunities and updates.',{exact:false})).toBeVisible();
  await expect(page.getByText('EMAIL INTELLIGENCE FOR TRAVEL TEAMS',{exact:true})).toHaveCount(0);
  await page.getByLabel('Login name').fill('fixture');await page.getByLabel('Password',{exact:true}).fill('fixture-password');
  await page.getByRole('button',{name:'Sign in to workspace',exact:true}).click();
  const nav=page.locator('.sidebar>nav.category-nav');
  await expect(nav.locator('.category-name')).toHaveText(names);
  await expect(page.locator('.workspace')).toContainText('Postlane Personal');
  await expect(page.getByText('Travel team workspace',{exact:true})).toHaveCount(0);
  await expect(page.getByText('Demo workspace',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('heading',{name:'No messages here yet',exact:true})).toBeVisible();
  await expect(page.locator('.previous-categories nav')).toBeHidden();
  for(const name of names) {
    await nav.getByRole('button',{name:`${name} 0`,exact:true}).click();
    await expect(page.getByRole('heading',{name,exact:true})).toBeVisible();
  }
  await page.getByRole('button',{name:'Workspace settings',exact:true}).click();
  await expect(page.locator('.rule:visible>strong')).toHaveText(names);
  await expect(page.locator('.archived-rules .rule')).toBeHidden();
  await page.getByText('Archived categories',{exact:true}).click();
  await expect(page.locator('.archived-rules .rule')).toBeVisible();
  await expect(page.locator('.archived-rules').getByRole('button',{name:'Restore',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'All messages 0',exact:true}).click();
  for(const theme of ['dark','light']) {
    await page.getByLabel('Appearance',{exact:true}).selectOption(theme);
    await expect(nav.locator('.category-name')).toHaveText(names);
    await page.screenshot({path:`../.local/personal-inbox-${theme}.png`,fullPage:true});
  }
  await page.setViewportSize({width:390,height:844});
  await expect(page.getByLabel('Messages from')).toHaveValue('today');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  expect(unexpected).toEqual([]);expect(errors).toEqual([]);
  console.log('Personal inbox UI passed: personal branding, eight active categories with separate LinkedIn jobs/notifications, fresh inbox, archived history/restore, category filters, both themes and mobile. No real writes or AI calls.');
} finally {await browser.close();}
