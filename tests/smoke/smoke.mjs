// 浏览器冒烟：遍历两个彩种的全部页面，检查脚本报错、横向溢出和 NaN/undefined。
// 先生成 web/data/latest.json，再运行：node tests/smoke/smoke.mjs（需要 playwright + chromium）
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { extname, join, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';

const { chromium } = createRequire(import.meta.url)('playwright');
const root = fileURLToPath(new URL('../../web', import.meta.url));
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json' };

const server = createServer(async (req, res) => {
  let path = join(root, normalize(req.url.split('?')[0]));
  if (path.endsWith('/')) path += 'index.html';
  try {
    const body = await readFile(path);
    res.writeHead(200, { 'content-type': mime[extname(path)] || 'application/octet-stream' });
    res.end(body);
  } catch {
    res.writeHead(404);
    res.end();
  }
});
await new Promise((resolve) => server.listen(0, resolve));

const problems = [];
const browser = await chromium.launch();
for (const width of [1280, 390]) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  page.on('pageerror', (e) => problems.push(`${width}px 脚本错误: ${e.message}`));
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`${width}px 控制台: ${m.text()}`); });
  await page.goto(`http://localhost:${server.address().port}/`);
  await page.waitForSelector('#today-card h2');
  for (const lottery of ['pl3', 'fc3d']) {
    await page.click(`[data-lottery=${lottery}]`);
    for (const tab of await page.$$('[role=tab]')) {
      await tab.click();
      const name = `${width}px ${lottery} ${(await tab.innerText()).trim()}`;
      const state = await page.evaluate(() => ({
        overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
        bad: (document.querySelector('main').textContent.match(/.{0,20}\b(undefined|NaN)\b.{0,20}/) || [])[0],
        emptyTables: [...document.querySelectorAll('main tbody')]
          .filter((tb) => tb.offsetParent !== null && tb.id !== 'advice-tbody' && tb.rows.length === 0)
          .map((tb) => tb.id || 'unnamed-tbody'),
      }));
      if (state.overflow) problems.push(`${name}: 横向溢出`);
      if (state.bad) problems.push(`${name}: 出现 ${state.bad}`);
      if (state.emptyTables.length) problems.push(`${name}: 空表格 ${state.emptyTables.join(',')}`);
    }
  }
  await page.close();
}
await browser.close();
server.close();

if (problems.length) {
  console.error(problems.join('\n'));
  process.exit(1);
}
console.log('冒烟检查通过');
