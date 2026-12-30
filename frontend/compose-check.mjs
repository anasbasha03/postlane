// Browser compose checks with every API call mocked. Never sends email.
import {chromium, expect} from '@playwright/test';
const browser = await chromium.launch();
try {
  const context = await browser.newContext({viewport:{width:1366,height:900}});
  const page = await context.newPage();
  const errors=[]; page.on('pageerror',e=>errors.push(e.message));
  let logged=false, available=true, fail=false, sends=[];
  await page.route('**/*', async route => {
    const path=new URL(route.request().url()).pathname;
    let status=200, data;
    if(path==='/auth/me'){status=logged?200:401; data={id:1,company_id:1,name:'Demo',role:'owner'};}
    else if(path==='/auth/login'){logged=true;data={user:{id:1,company_id:1,name:'Demo',role:'owner'},csrf_token:'mock'};}
    else if(path==='/dashboard/workspace') data={overview:{company:{id:1,name:'Test Travel'},counts:{total:0,categorized:0,needs_review:0,pending:0},categories:[],reply_mode:'n8n',classification_connected:true,demo:true},mail:{items:[],total:0,page:1,limit:20}};
    else if(path==='/dashboard/compose') data={available,sender:available?'sender@example.com':null};
    else if(path==='/dashboard/messages'){
      sends.push(JSON.parse(route.request().postData())); status=fail?502:200;
      data=fail?{detail:'Unconfirmed'}:{status:'sent'};
    }
    else if(path.startsWith('/dashboard/messages/')) data={status:'unknown'};
    else if(path.startsWith('/dashboard/')||path.startsWith('/auth/')){status=404;data={};}
    else return route.continue();
    return route.fulfill({status,contentType:'application/json',body:JSON.stringify(data)});
  });
  await page.goto('http://127.0.0.1:8010/app');
  await page.getByLabel('Login name').fill('mock'); await page.getByLabel('Password',{exact:true}).fill('mock');
  await page.getByRole('button',{name:'Sign in to workspace'}).click();
  async function fill(){
    await page.getByRole('button',{name:'Send a Message',exact:true}).click();
    await expect(page.getByText('From: sender@example.com')).toBeVisible();
    await page.getByLabel('To',{exact:true}).fill('to@example.com, second@example.com');
    await page.getByLabel('CC',{exact:true}).fill('cc@example.com');
    await page.getByLabel('BCC',{exact:true}).fill('bcc@example.com');
    await page.getByLabel('Subject',{exact:true}).fill('Hotel enquiry');
    await page.getByLabel('Body',{exact:true}).fill('Please send rates for two rooms.');
  }
  await fill();
  await page.screenshot({path:'../.local/compose-light.png'});
  await page.getByRole('button',{name:'Close composer'}).click();
  await page.getByLabel('Appearance',{exact:true}).selectOption('dark');
  await fill();
  await expect(page.getByRole('dialog')).toHaveCSS('background-color','rgb(25, 42, 39)');
  await page.screenshot({path:'../.local/compose-dark.png'});
  await page.getByRole('button',{name:'Review and send'}).click();
  if(sends.length)throw Error('Sent before confirmation');
  await expect(page.getByRole('region',{name:'Review recipients'})).toContainText('bcc@example.com');
  await page.getByRole('button',{name:'Confirm and send'}).click();
  await expect(page.getByRole('status')).toContainText('Message sent');
  if(sends.length!==1||sends[0].to.length!==2||sends[0].cc[0]!=='cc@example.com'||sends[0].bcc[0]!=='bcc@example.com')throw Error('Recipient payload mismatch');
  await page.getByRole('button',{name:'Close composer'}).click();
  fail=true; await fill();
  await page.getByRole('button',{name:'Review and send'}).click();
  await page.getByRole('button',{name:'Confirm and send'}).click();
  await expect(page.getByRole('alert')).toContainText('could not be confirmed');
  await expect(page.getByLabel('To',{exact:true})).toBeDisabled();
  await page.getByRole('button',{name:'Check send status'}).click();
  await expect(page.getByRole('alert')).toContainText('unconfirmed');
  if(sends.length!==2)throw Error('Unknown delivery was resent');
  await page.getByRole('button',{name:'Close composer'}).click();
  available=false;
  await page.setViewportSize({width:390,height:844});
  await page.getByRole('button',{name:'Send a Message',exact:true}).click();
  await expect(page.getByText('This company has no connected sending mailbox.')).toBeVisible();
  await expect(page.getByLabel('To',{exact:true})).toBeDisabled();
  const box=await page.getByRole('dialog').boundingBox();
  if(box.x<0||box.x+box.width>390)throw Error('Composer overflows mobile');
  await page.screenshot({path:'../.local/compose-mobile.png'});
  if(errors.length)throw Error(errors.join(';'));
  console.log('Compose UI passed: recipients, confirmation, success, unknown delivery without retry, tenant unavailability, dark/light/mobile. No email sent.');
} finally { await browser.close(); }
