// Verify the existing opened email through the actual local API/dashboard.
// Private demo credentials stay in memory. Paid/model/send routes are blocked.
import fs from 'node:fs';
import {chromium,expect} from '@playwright/test';
const browser=await chromium.launch();
try {
  const context=await browser.newContext();
  const page=await context.newPage();
  await page.route('**/classify',route=>route.abort());
  await page.route('**/reply',route=>route.abort());
  await page.route('**/dashboard/messages',route=>route.abort());
  const access=JSON.parse(fs.readFileSync('../.local/demo-access.json','utf8'))[0];
  await page.goto('http://127.0.0.1:8010/app');
  await page.getByLabel('Login name',{exact:true}).fill(access.login);
  await page.getByLabel('Password',{exact:true}).fill(access.password);
  await page.getByRole('button',{name:'Sign in to workspace',exact:true}).click();
  await expect(page.locator('.mail-row').first()).toBeVisible();
  const metadata=await context.request.get('http://127.0.0.1:8010/dashboard/emails/136');
  expect(metadata.ok()).toBe(true);
  const detail=await metadata.json();expect(detail.email.is_unread).toBe(false);
  const row=page.locator('.mail-row').filter({hasText:detail.email.subject});
  await expect(row).toHaveCount(1);
  await expect(row.locator('.unread-label')).toHaveCount(0);
  await row.click();await expect(page.locator('.reader')).toBeVisible();
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(row).toBeVisible();await expect(row.locator('.unread-label')).toHaveCount(0);
  await expect(page.locator('.error.banner')).toHaveCount(0);
  console.log('Live dashboard read verification passed: the opened email remains read after selection and refresh. No AI request or email send.');
  await page.getByRole('button',{name:'Sign out',exact:true}).click();
} finally {await browser.close();}
