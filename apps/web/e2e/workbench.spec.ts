import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';

async function submitExample(page: Page) {
  await page.goto('/');
  await page.getByRole('button', {name:'Use example repository'}).click();
  await page.getByRole('button', {name:'Analyze repository', exact:true}).click();
  await expect(page).toHaveURL(/\/work\/[a-f0-9]{32}/);
}

async function submitPinned(page: Page, repo: string, revision: string) {
  await page.goto('/');
  await page.getByLabel('Public GitHub repository URL').fill(`https://github.com/${repo}`);
  await page.getByText('Analyze a specific revision', {exact:true}).click();
  await page.getByLabel('Branch, tag, or commit SHA').fill(revision);
  await page.getByRole('button',{name:'Analyze repository',exact:true}).click();
  await expect(page.getByRole('heading',{name:repo.split('/')[1],exact:true})).toBeVisible({timeout:120_000});
  const id = new URL(page.url()).pathname.split('/').at(-1);
  const metadata = await (await page.request.get('/api/snapshots/'+id)).json();
  expect(metadata).toMatchObject({analysis_current:true, snapshot:{revision}});
  return {id,metadata};
}

function renderedEdges(page: Page) {
  return page.locator('.react-flow__edge-path').evaluateAll(paths => paths.filter(element =>
    (element as SVGPathElement).getTotalLength() > 0 && getComputedStyle(element).stroke !== 'none',
  ).length);
}

test('real public GitHub workflow, source navigation, exports, and cache', async ({page, browser}) => {
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto('/');
  await expect(page.getByRole('heading', {name:/See how your codebase fits/})).toBeVisible();
  await expect(page.locator('.network-fallback')).toBeVisible();
  const landing = await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21aa']).analyze();
  expect(landing.violations).toEqual([]);
  const screenshotDir = process.env.REPOMENTOR_SCREENSHOTS;
  if (screenshotDir) {
    const desktop = page.viewportSize()!;
    await page.screenshot({path:screenshotDir+'/repomentor-landing.png',fullPage:true});
    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path:screenshotDir+'/repomentor-landing-mobile.png'});
    await page.setViewportSize(desktop);
  }
  await submitExample(page);
  const jobPath = new URL(page.url()).pathname;
  const jobId = jobPath.split('/').at(-1)!;
  // The real job may already be running by the time the router renders.
  const status = await page.request.get('/api/jobs/'+jobId);
  expect(['queued','running','completed']).toContain((await status.json()).status);
  await expect(page.getByRole('heading',{name:'regression_ml_end_to_end',exact:true})).toBeVisible({timeout:100_000});
  if (screenshotDir) await page.screenshot({path:screenshotDir+'/repomentor-dashboard.png'});
  const dashboard = await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21aa']).analyze();
  expect(dashboard.violations).toEqual([]);
  await page.getByRole('link',{name:'Architecture',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Architecture explorer'})).toBeVisible();
  await expect(page.locator('.react-flow__node').first()).toBeVisible();
  await expect.poll(() => renderedEdges(page)).toBeGreaterThan(0);
  await expect(page.locator('.react-flow__minimap-node').first()).toBeVisible();
  if (screenshotDir) await page.screenshot({path:screenshotDir+'/repomentor-architecture.png',fullPage:true});
  await page.getByRole('button',{name:'Function calls'}).click();
  await expect(page.getByRole('button',{name:'Function calls'})).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'Modules',exact:true}).click();
  const nodes = page.getByLabel('Visible nodes');
  await expect(nodes.locator('option').nth(1)).toBeAttached();
  await nodes.selectOption({index:1});
  await page.getByRole('button',{name:'Open source',exact:true}).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByLabel('Source code')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).not.toBeVisible();
  await page.getByRole('link',{name:'Change impact',exact:true}).click();
  await page.getByLabel('Changed file, class, or function').fill('src/feature_pipeline/process.py');
  await page.getByLabel('Matching targets').selectOption('src/feature_pipeline/process.py');
  await page.getByRole('button',{name:'Simulate change'}).click();
  await expect(page.getByRole('heading',{name:'Potentially affected code'})).toBeVisible();
  await expect(page.getByRole('button',{name:/Test candidates \([1-9]/})).toBeVisible();
  await page.getByRole('link',{name:'Investigation',exact:true}).click();
  await page.getByLabel('Traceback or error log').fill('  File "src/feature_pipeline/process.py", line 110, in remove_outliers\nValueError: failed');
  await page.getByRole('button',{name:'Investigate',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Candidate causes'})).toBeVisible();
  await expect(page.getByText(/1 mapped observations/)).toBeVisible();
  await page.getByRole('link',{name:'Assistant',exact:true}).click();
  await page.getByLabel('Question about this repository').fill('remove_outliers clean_and_merge');
  await page.getByRole('button',{name:'Ask',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Retrieved evidence'})).toBeVisible();
  await expect(page.locator('.answer .citation').first()).toBeVisible();
  await expect(page.getByRole('heading',{name:'Local findings'})).toBeVisible();
  await page.locator('.answer .citation').first().click();
  await expect(page.getByLabel('Source code')).toBeVisible();
  await page.getByRole('button',{name:'Close source'}).click();
  await page.getByRole('link',{name:'Evolution & reports',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Historical hotspots'})).toBeVisible();
  const month = page.getByRole('group',{name:'Monthly Git commits'}).getByRole('button').first();
  await month.click();
  await expect(month).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:/show all/i}).click();
  const download = page.waitForEvent('download');
  await page.getByRole('link',{name:'Export JSON'}).click();
  expect((await download).suggestedFilename()).toContain('repomentor.json');
  const other = await browser.newContext({baseURL:new URL(page.url()).origin});
  expect((await other.request.get('/api/snapshots/'+jobId)).status()).toBe(404);
  await other.close();
  await submitExample(page);
  await expect(page.getByText('Cached snapshot',{exact:true})).toBeVisible({timeout:100_000});
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  if (screenshotDir) await page.screenshot({path:screenshotDir+'/repomentor-dashboard-mobile.png'});
});

test('WebGL hero mounts and reacts to reduced motion', async ({page}) => {
  await page.emulateMedia({reducedMotion:'no-preference'});
  await page.goto('/');
  const threeCanvas = page.locator('.network-frame canvas[data-engine]');
  await expect(threeCanvas).toBeVisible({timeout:25_000});
  expect(await threeCanvas.evaluate(canvas => (canvas as HTMLCanvasElement).width)).toBeGreaterThan(100);
  await page.emulateMedia({reducedMotion:'reduce'});
  await expect(threeCanvas).toHaveCount(0);
  await expect(page.locator('.network-fallback')).toBeVisible();
});

test('cancellation stops a public-repository job', async ({page}) => {
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto('/');
  await page.getByLabel('Public GitHub repository URL').fill('https://github.com/pallets/itsdangerous');
  await page.getByRole('button',{name:'Analyze repository',exact:true}).click();
  await page.getByRole('button',{name:'Cancel analysis'}).click();
  await expect(page.getByRole('heading',{name:'Analysis cancelled',exact:true})).toBeVisible();
  const id = new URL(page.url()).pathname.split('/').at(-1);
  expect(await (await page.request.get('/api/jobs/'+id)).json()).toMatchObject({status:'cancelled'});
});

test('pinned C++ snapshot exposes an include and its impact in the browser', async ({page}) => {
  await page.emulateMedia({reducedMotion:'reduce'});
  const {id,metadata} = await submitPinned(page,'damirdenis-tudor/2d-tank-simulator','a37212b16bb8adce3738db9485a6e40668f1b31c');
  expect(metadata.module_edges).toBe(34);
  const header = 'GitSource/BuilderPattern/Builder/Builder.h';
  const source = 'GitSource/BuilderPattern/Builder/Builder.cpp';
  await expect(page.getByRole('table',{name:'Analysis coverage by language'})).toContainText('C++');
  await page.getByRole('link',{name:'Architecture',exact:true}).click();
  await expect(page.locator('.react-flow__node')).toHaveCount(70);
  await expect.poll(() => renderedEdges(page)).toBe(34);
  const viewport = page.locator('.react-flow__viewport');
  const scale = async () => Number((await viewport.getAttribute('style'))?.match(/scale\(([\d.]+)\)/)?.[1] ?? 1);
  await expect.poll(scale).toBeLessThan(1);
  const initialScale = await scale();
  await page.getByRole('button',{name:/zoom in/i}).click();
  await expect.poll(scale).toBeGreaterThan(initialScale);
  const zoomed = await scale();
  await page.getByRole('button',{name:/fit view/i}).click();
  await expect.poll(scale).toBeLessThan(zoomed);
  await expect.poll(() => page.locator('.flow').evaluate(element => {
    const bounds = element.getBoundingClientRect();
    return [...element.querySelectorAll('.react-flow__node')].every(node => {
      const box = node.getBoundingClientRect();
      return box.left >= bounds.left-1 && box.right <= bounds.right+1
        && box.top >= bounds.top-1 && box.bottom <= bounds.bottom+1;
    });
  })).toBe(true);
  await page.getByLabel('Graph language').selectOption('C++');
  await page.getByLabel('Relationship type').selectOption('include');
  await expect.poll(() => renderedEdges(page)).toBe(34);
  const response = await page.request.get(`/api/snapshots/${id}/graph?language=C%2B%2B&related_languages=true&relationship=include&limit=80`);
  const graph = await response.json();
  expect(graph.edges).toHaveLength(34);
  expect(graph.edges).toContainEqual(expect.objectContaining({
    source:source+'::<module>', target:header+'::<module>',
    evidence:[expect.objectContaining({kind:'include',location:expect.objectContaining({path:source,line:1})})],
  }));
  await page.getByLabel('Search graph nodes').fill('Builder/Builder.h');
  await page.getByLabel('Visible nodes').selectOption(header+'::<module>');
  await expect(page.getByText('Incoming',{exact:true})).toBeVisible();
  const point = await page.locator('.react-flow__edge-interaction').evaluate(element => {
    const path = element as SVGPathElement;
    const {x,y} = path.getPointAtLength(path.getTotalLength()/2).matrixTransform(path.getScreenCTM()!);
    return {x,y};
  });
  await page.mouse.click(point.x,point.y);
  await expect(page.getByRole('heading',{name:'Edge inspector'})).toBeVisible();
  await page.getByRole('button',{name:/include · .*Builder\.cpp:1/}).click();
  await expect(page.getByLabel('Source code').locator('.marked-line')).toHaveText('1#include "Builder.h"');
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Back to node inspector'}).click();
  await page.getByRole('link',{name:'Simulate impact'}).click();
  await expect(page.getByLabel('Matching targets')).toHaveValue(header);
  await page.getByLabel('Graph depth').selectOption('0');
  await page.getByRole('button',{name:'Simulate change'}).click();
  await expect(page.getByRole('button',{name:'Affected (0)'})).toBeVisible();
  await page.getByLabel('Graph depth').selectOption('1');
  await page.getByRole('button',{name:'Simulate change'}).click();
  await expect(page.getByText(source,{exact:true})).toBeVisible();
  const branch = await page.request.post('/api/jobs', {data:{url:'https://github.com/damirdenis-tudor/2d-tank-simulator/tree/master'}});
  expect(branch.status()).toBe(202);
  const submitted = await branch.json();
  expect(submitted.revision).toBe('master');
  await expect.poll(async () => (await (await page.request.get('/api/jobs/'+submitted.id)).json()).status, {timeout:60_000}).toBe('completed');
  const snapshot = await (await page.request.get('/api/snapshots/'+submitted.id)).json();
  expect(snapshot.snapshot.revision).toMatch(/^[a-f0-9]{40}$/);
});

test('Excalidraw graphs paginate and cite a pinned TypeScript dependency', async ({page}) => {
  await page.emulateMedia({reducedMotion:'reduce'});
  const {metadata} = await submitPinned(page,'excalidraw/excalidraw','2c3dcc06ec807e81ab9437eceb1a8f7a3c590743');
  expect(metadata.module_edges).toBeGreaterThan(0);
  await page.getByRole('link',{name:'Architecture',exact:true}).click();
  await page.getByLabel('Graph language').selectOption('TypeScript');
  await expect.poll(() => renderedEdges(page)).toBeGreaterThan(0);
  await page.getByRole('button',{name:'Next graph page'}).click();
  await expect(page.getByText(/^81–160 of \d+ nodes$/)).toBeVisible();
  await page.getByRole('button',{name:'Previous graph page'}).click();
  await expect(page.getByText(/^80 of \d+ nodes$/)).toBeVisible();
  const source = 'examples/with-nextjs/src/app/page.tsx';
  await page.getByLabel('Search graph nodes').fill(source);
  await page.getByLabel('Visible nodes').selectOption(source+'::<module>');
  await expect.poll(() => renderedEdges(page)).toBeGreaterThan(0);
  await page.getByRole('button',{name:/import · .*page\.tsx:9/}).click();
  await expect(page.getByLabel('Source code').locator('.marked-line')).toContainText('import("../excalidrawWrapper")');
  await page.keyboard.press('Escape');
  await page.setViewportSize({width:390,height:844});
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const dependency = 'examples/with-nextjs/src/excalidrawWrapper.tsx';
  await page.getByLabel('Search graph nodes').fill(dependency);
  await page.getByLabel('Visible nodes').selectOption(dependency+'::<module>');
  await page.getByRole('link',{name:'Simulate impact'}).click();
  await expect(page.getByLabel('Matching targets')).toHaveValue(dependency);
  await page.getByLabel('Graph depth').selectOption('1');
  const impact = page.waitForResponse(response =>
    response.request().method() === 'POST' && new URL(response.url()).pathname.endsWith('/impact'),
    {timeout:45_000},
  );
  await page.getByRole('button',{name:'Simulate change'}).click();
  expect((await impact).ok()).toBe(true);
  await expect(page.getByText(source,{exact:true})).toBeVisible();
});

test('mobile, invalid URL, and failed acquisition', async ({page}) => {
  await page.setViewportSize({width:390,height:844});
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto('/');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  const screenshotDir = process.env.REPOMENTOR_SCREENSHOTS;
  if (screenshotDir) await page.screenshot({path:screenshotDir+'/repomentor-mobile.png',fullPage:true});
  await page.getByLabel('Public GitHub repository URL').fill('https://example.com/wrong/repo');
  await page.getByRole('button',{name:'Analyze repository',exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('public HTTPS GitHub');
  await page.getByLabel('Public GitHub repository URL').fill('https://github.com/openai/repomentor-test-missing-repository-246812');
  await page.getByRole('button',{name:'Analyze repository',exact:true}).click();
  await expect(page.getByRole('heading',{name:/analysis stopped/i})).toBeVisible({timeout:100_000});
  await expect(page.getByRole('link',{name:'Back to repositories'})).toBeVisible();
});
