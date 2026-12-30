// Deterministic browser checks. All API responses are mocked; no emails are sent.
import {chromium,expect} from '@playwright/test';
const browser=await chromium.launch();
try{
const context=await browser.newContext({viewport:{width:1440,height:1000},colorScheme:'light'});
const page=await context.newPage();
const errors=[];page.on('pageerror',e=>errors.push(e.message));
let logged=false,failAnalysis=false,analysisRequests=0;
let categories=[{id:1,name:'Hotel Reservation',count:1,description:'Confirmed hotel bookings',extraction_fields:['hotel_name'],archived_at:null}];
const user={id:1,company_id:1,name:'Demo User',role:'owner'};
let detail={can_reply:false,email:{id:1,gmail_message_id:'demo-message',sender:'Guest <guest@example.test>',subject:'Booking confirmed',body:'Booking confirmed for the hotel discussed earlier.',category_id:null,received_at:new Date().toISOString(),account_address:'demo@example.test'},interpretation:{category_id:1,category:'Hotel Reservation',classification_status:'needs_review',extracted_data:{hotel_name:null}},replies:[],thread:[]};
await page.route('**/*',async route=>{
 const path=new URL(route.request().url()).pathname;
 let data,status=200;
 if(path==='/auth/me'){status=logged?200:401;data=logged?user:{detail:'Authentication required.'};}
 else if(path==='/auth/login'){logged=true;data={user,csrf_token:'mock-csrf'};}
 else if(path==='/dashboard/workspace'){data={overview:{company:{id:1,name:'Test Travel'},counts:{total:1,categorized:0,needs_review:1,pending:0},categories,reply_mode:'disabled',classification_connected:true,demo:true},mail:{items:[{...detail.email,preview:'Booking confirmed',is_sample:true,category:null,classification_status:'needs_review'}],total:1,page:1,limit:20}};}
 else if(path==='/dashboard/emails/1')data=detail;
 else if(path.endsWith('/classify')){analysisRequests++;status=failAnalysis?502:200;data=failAnalysis?{detail:'Workflow unavailable; try later.'}:{status:'classified'};}
 else if(path.endsWith('/category')){detail.email.category_id=1;data={status:'reviewed'};}
 else if(path.endsWith('/archive')){categories[0].archived_at=JSON.parse(route.request().postData()).archived?new Date().toISOString():null;data={status:'updated'};}
 else if(path==='/dashboard/categories/1'){Object.assign(categories[0],JSON.parse(route.request().postData()||'{}'));data={status:'updated'};}
 else return route.continue();
 return route.fulfill({status,contentType:'application/json',body:JSON.stringify(data)});
});
await page.goto('http://127.0.0.1:8010/app');
await page.getByLabel('Appearance',{exact:true}).selectOption('dark');
await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
await page.reload();await expect(page.getByLabel('Appearance',{exact:true})).toHaveValue('dark');
await page.getByLabel('Login name').fill('mock');await page.getByLabel('Password',{exact:true}).fill('mock-password');await page.getByRole('button',{name:'Sign in to workspace'}).click();
// Regression: inspect the ordinary row BEFORE clicking or hovering it.
const row=page.locator('.mail-row').first();
await page.mouse.move(0,0);
await expect(row).toHaveCSS('background-color','rgb(25, 42, 39)');
await expect(row.locator('h3')).toHaveCSS('color','rgb(237, 247, 241)');
await expect(row.locator('.mail-copy p')).toHaveCSS('color','rgb(185, 207, 195)');
await row.hover();
await expect(row).toHaveCSS('background-color','rgb(25, 42, 39)');
await page.screenshot({path:'../.local/dark-inbox-rows.png',fullPage:true});
await page.locator('.mail-row').first().click();
await expect(row).toHaveCSS('background-color','rgb(38, 62, 52)');
await page.mouse.move(0,0);
await expect(row).toHaveCSS('background-color','rgb(38, 62, 52)');
await expect(page.getByText('Not provided',{exact:true})).toBeVisible();
page.once('dialog',d=>d.dismiss());
await page.getByRole('button',{name:'Analyze again',exact:true}).click();
expect(analysisRequests).toBe(0);
page.on('dialog',d=>d.accept());
failAnalysis=true;await page.getByRole('button',{name:'Analyze again',exact:true}).click();
await expect(page.locator('.error.banner')).toContainText('Workflow unavailable');
failAnalysis=false;await page.getByRole('button',{name:'Analyze again',exact:true}).click();
await expect(page.locator('.success.banner')).toContainText('Analysis completed');
await page.getByRole('button',{name:'Confirm suggested category'}).click();
await expect(page.locator('.interpretation').getByText('Reviewed',{exact:true})).toBeVisible();
await page.screenshot({path:'../.local/dark-dashboard.png',fullPage:true});
await page.getByLabel('Appearance',{exact:true}).selectOption('light');
await expect(page.locator('html')).toHaveAttribute('data-theme','light');
await page.getByRole('button',{name:'Back to inbox',exact:true}).click();
await expect(row).toHaveCSS('background-color','rgb(255, 255, 255)');
await row.hover();
await expect(row).toHaveCSS('background-color','rgb(255, 255, 255)');
await page.screenshot({path:'../.local/light-dashboard.png',fullPage:true});
await page.getByRole('button',{name:'Workspace settings',exact:true}).click();
await page.getByRole('button',{name:'Edit',exact:true}).click();
await page.getByLabel('Category name',{exact:true}).fill('Confirmed stays');
await page.getByRole('button',{name:'Save category',exact:true}).click();
await expect(page.locator('.rule strong')).toHaveText('Confirmed stays');
await page.getByRole('button',{name:'Archive',exact:true}).click();
await page.getByText('Archived categories',{exact:true}).click();
await expect(page.getByRole('button',{name:'Restore',exact:true})).toBeVisible();
await page.getByRole('button',{name:'Restore',exact:true}).click();
await expect(page.getByRole('button',{name:'Archive',exact:true})).toBeVisible();
await page.getByLabel('Appearance',{exact:true}).selectOption('system');await page.emulateMedia({colorScheme:'dark'});
await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
await page.setViewportSize({width:390,height:844});
await expect(page.getByLabel('Appearance',{exact:true})).toBeVisible();
if(errors.length)throw Error(errors.join(';'));
console.log('UI checks passed: themes/persistence/system, inline analysis success/failure, null labels, confirm category, edit/archive/restore, mobile. No database writes or sends.');
}finally{await browser.close();}
