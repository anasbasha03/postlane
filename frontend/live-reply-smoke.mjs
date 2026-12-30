// Explicit opt-in: sends ONE real reply only to our self-addressed demo message.
import {chromium} from '@playwright/test';
import {readFile} from 'node:fs/promises';
if(!process.argv.includes('--send-real')) throw new Error('Use --send-real only for the authorized self-mail demo.');
const [account]=JSON.parse(await readFile(new URL('../.local/demo-access.json',import.meta.url),'utf8'));
const testMail=JSON.parse(await readFile(new URL('../.local/last-test-mail.json',import.meta.url),'utf8'));
const browser=await chromium.launch();
try {
  const page=await browser.newPage({viewport:{width:1440,height:1100}});
  await page.goto('http://127.0.0.1:8010/app');
  await page.getByLabel('Login name').fill(account.login);
  await page.getByLabel('Password',{exact:true}).fill(account.password);
  await page.getByRole('button',{name:'Sign in to workspace'}).click();
  await page.locator('.workspace strong').filter({hasText:account.company}).waitFor();
  const mailbox=await page.request.get('http://127.0.0.1:8010/dashboard/emails?q=Postlane%20Demo');
  const messages=(await mailbox.json()).items;
  let target;
  for(const message of messages){
    const detail=await (await page.request.get('http://127.0.0.1:8010/dashboard/emails/'+message.id)).json();
    if(detail.email.gmail_message_id===testMail.gmail_message_id){target=detail;break;}
  }
  if(!target||!target.email.sender.toLowerCase().includes(target.email.account_address.toLowerCase())) throw new Error('Authorized self-addressed test message was not found. Nothing sent.');
  if(target.replies.length) throw new Error('This test message already has reply history. Nothing resent.');
  if(!target.interpretation) throw new Error('Live AI classification has not been stored yet. Nothing sent.');
  await page.getByLabel('Search emails').fill('Postlane Demo');
  const response=page.waitForResponse(r=>r.url().endsWith('/dashboard/emails/'+target.email.id)&&r.request().method()==='GET');
  await page.locator('.mail-row').filter({hasText:target.email.subject}).first().click();
  await response;
  await page.getByLabel('Reply message').fill('Postlane demo reply: airport pickup request acknowledged. This is a test only; no real booking or service is confirmed.');
  await page.getByRole('button',{name:'Send reply',exact:true}).click();
  const delivery=page.waitForResponse(r=>r.url().endsWith('/reply')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Confirm',exact:true}).click();
  const result=await (await delivery).json();
  if(result.status!=='sent') throw new Error('Delivery was not confirmed; do NOT automatically retry. Check Gmail Sent.');
  await page.getByRole('status').filter({hasText:'Reply sent'}).waitFor();
  await page.locator('.reply-history').filter({hasText:'Postlane demo reply:'}).waitFor();
  await page.screenshot({path:'../.local/live-reply.png',fullPage:true});
  console.log('LIVE DEMO PASSED: Gmail ingestion, stored Claude classification, dashboard display, confirmed real self-reply and Gmail delivery receipt. Email ID: '+target.email.id);
} finally {await browser.close();}
