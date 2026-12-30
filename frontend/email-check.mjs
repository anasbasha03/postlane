// Display and read-state checks use mocked APIs; no real mail or model calls.
import {chromium,expect} from '@playwright/test';
const browser=await chromium.launch();
try {
  const context=await browser.newContext({viewport:{width:1440,height:1000},timezoneId:'Asia/Kolkata'});
  const page=await context.newPage();
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  let unread=true,readCalls=0,externalRequests=0;
  const periods=[];
  const image=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/1ioAAAAASUVORK5CYII=','base64');
  const html=`<html><head><style>body{height:9000px;background:red}</style></head><body><p>Hello Alex</p><div style="height:900px"> </div><p>Your hotel booking is confirmed.</p><a href="https://example.test/booking">Open booking</a><p><img src="cid:photo@example.test" alt="Hotel photo"></p><p><img src="https://sender.example.test/banner.png" alt="Travel offer"></p><script>window.parent.hacked=true</script><img src=x onerror="window.parent.hacked=true"><a href="javascript:alert(1)">Unsafe</a><form action="https://sender.example.test"><input value="secret"></form></body></html>`;
  const user={id:1,company_id:1,name:'Owner',role:'owner'};
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(url.hostname==='sender.example.test'){externalRequests++;return route.fulfill({contentType:'image/png',body:image});}
    let data;
    if(path==='/auth/me')data=user;
    else if(path==='/dashboard/workspace'){
      periods.push({period:url.searchParams.get('period'),offset:url.searchParams.get('utc_offset_minutes')});
      data={overview:{company:{id:1,name:'Test Travel'},counts:{total:1,categorized:1,needs_review:0,pending:0},categories:[],classification_connected:false,reply_mode:'disabled',demo:true},mail:{items:[{id:1,sender:'Guest <guest@example.test>',subject:'Booking',preview:'Confirmed',received_at:new Date().toISOString(),is_unread:unread,is_sample:false,classification_status:'classified'}],total:1,page:1,limit:20}};
    }else if(path==='/dashboard/emails/1')data={email:{id:1,gmail_message_id:'message1',sender:'Guest <guest@example.test>',subject:'Booking',received_at:new Date().toISOString(),body:'Hello\n\n\n\nAnas',body_html:html,is_unread:unread},interpretation:null,can_reply:false,replies:[],thread:[],attachments:[]};
    else if(path==='/dashboard/emails/1/read'){readCalls++;unread=false;data={id:1,is_unread:false};}
    else if(path==='/dashboard/emails/1/image'){
      expect(url.searchParams.get('cid')).toBe('photo@example.test');
      return route.fulfill({contentType:'image/png',body:image});
    } else return route.continue();
    return route.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  await page.addInitScript(()=>sessionStorage.setItem('csrf','fixture'));
  await page.goto('http://127.0.0.1:8010/app');
  await expect(page.getByLabel('Messages from')).toHaveValue('today');
  await expect.poll(()=>periods.at(-1)).toEqual({period:'today',offset:'330'});
  await expect(page.locator('.unread-label')).toBeVisible();
  await page.locator('.mail-row').click();
  await expect(page.locator('.unread-label')).toHaveCount(0);expect(readCalls).toBe(1);
  const reader=page.frameLocator('iframe[title="Email message"]');
  await expect(reader.getByText('Hello Alex',{exact:true})).toBeVisible();
  await expect(reader.getByRole('link',{name:'Open booking'})).toHaveAttribute('href','https://example.test/booking');
  await expect(reader.getByRole('img',{name:'Hotel photo'})).toBeVisible();
  await expect.poll(()=>reader.getByRole('img',{name:'Hotel photo'}).evaluate(image=>image.naturalWidth)).toBeGreaterThan(0);
  expect(externalRequests).toBe(0);
  expect(await page.evaluate(()=>window.hacked)).toBeUndefined();
  await expect(reader.locator('script,form,style:not(head style)')).toHaveCount(0);
  await expect(reader.getByText('Unsafe',{exact:true})).not.toHaveAttribute('href');
  expect(await page.locator('.rich-email iframe').evaluate(frame=>frame.getBoundingClientRect().height)).toBeLessThan(1000);
  await page.getByRole('button',{name:'Show images',exact:true}).click();
  await expect(reader.getByRole('img',{name:'Travel offer'})).toBeVisible();
  await expect.poll(()=>externalRequests).toBeGreaterThan(0);
  await page.getByLabel('Appearance',{exact:true}).selectOption('dark');
  await expect(reader.locator('body')).toHaveCSS('color','rgb(237, 247, 241)');
  await page.getByLabel('Appearance',{exact:true}).selectOption('light');
  await expect(reader.locator('body')).toHaveCSS('color','rgb(32, 51, 43)');
  for(const period of ['week','month','lifetime','today']){
    await page.getByLabel('Messages from').selectOption(period);
    await expect(page.locator('.mail-row')).toBeVisible();
    await expect.poll(()=>periods.at(-1).period).toBe(period);
  }
  await page.setViewportSize({width:390,height:844});
  await expect(page.getByLabel('Messages from')).toBeVisible();
  if(errors.length)throw Error(errors.join(';'));
  console.log('Email UI checks passed: Today default/timezone, four periods, read badge, sanitized HTML, links, CID image, external image consent, compact spacing, both themes and mobile. No real sends or AI calls.');
} finally {await browser.close();}
