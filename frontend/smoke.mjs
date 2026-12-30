// Browser smoke test: no real email is sent and no company data is changed.
import {chromium} from '@playwright/test';
import {readFile} from 'node:fs/promises';
const accounts=JSON.parse(await readFile(new URL('../.local/demo-access.json',import.meta.url),'utf8'));
const browser=await chromium.launch();
const page=await browser.newPage({viewport:{width:1440,height:1000}});
const errors=[]; page.on('pageerror',error=>errors.push(error.message));
await page.goto('http://127.0.0.1:8010/app');
await page.getByRole('heading',{name:'Your workday starts here.'}).waitFor();
await page.screenshot({path:'../.local/login.png'});
async function login(account){
  await page.getByLabel('Login name').fill(account.login);
  await page.getByLabel('Password',{exact:true}).fill(account.password);
  await page.getByRole('button',{name:'Sign in to workspace'}).click();
  await page.locator('.workspace strong').filter({hasText:account.company}).waitFor();
  await page.locator('.mail-row').first().waitFor();
}
await login(accounts[0]);
await page.screenshot({path:'../.local/dashboard.png',fullPage:true});
// Use a populated category from current data rather than assuming sample bookings remain.
const populatedCategory=await page.evaluate(async()=>{
  const overview=await (await fetch('/dashboard/overview')).json();
  return overview.categories.find(c=>c.count>0)?.name;
});
if(populatedCategory)await page.locator('.category-nav button').filter({hasText:populatedCategory}).click();
await page.locator('.mail-row').first().click();
await page.locator('.email-body').waitFor();
await page.screenshot({path:'../.local/email-detail.png',fullPage:true});
const forbidden=await page.evaluate(async()=> (await fetch('/dashboard/emails/13')).status);
if(forbidden!==404)throw new Error('Cross-company access was not denied');
await page.getByRole('button',{name:'Sign out',exact:true}).click();
await page.getByLabel('Login name').waitFor();
await login(accounts[1]);
const count=await page.locator('.mail-row').count();
if(count!==2)throw new Error('Second company did not show its two emails');
await page.setViewportSize({width:390,height:844});
await page.screenshot({path:'../.local/mobile.png',fullPage:true});
if(errors.length)throw new Error('Browser runtime errors: '+errors.join('; '));
await browser.close();
console.log('Browser smoke passed: login, category, detail, cross-tenant denial, logout, second-company isolation, mobile rendering; no email sent.');
