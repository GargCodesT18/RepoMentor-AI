import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';
import type { Answer } from '../src/contracts';

test('compact landing is keyboard navigable and preserves the analysis form', async ({page}) => {
  await page.setViewportSize({width:320,height:740});
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto('/');

  await page.keyboard.press('Tab');
  const skip = page.getByRole('link',{name:'Skip to content'});
  await expect(skip).toBeFocused();
  await expect(skip).toBeInViewport();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('main')).toBeFocused();

  const repository = page.getByLabel('Public GitHub repository URL');
  await page.getByRole('link',{name:'Analyze a repo',exact:true}).click();
  await expect(repository).toBeFocused();
  await page.getByRole('button',{name:'Use example repository'}).click();
  await expect(repository).toHaveValue(/github\.com\//);
  await page.getByText('Analyze a specific revision',{exact:true}).click();
  await expect(page.getByLabel('Branch, tag, or commit SHA')).toBeVisible();
  await expect(page.locator('.network-fallback')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320);
  expect((await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21aa']).analyze()).violations).toEqual([]);
});

test('inspect a synthetic snapshot from submission through grounded answers', async ({page}) => {
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.goto('/');
  await page.getByLabel('Public GitHub repository URL').fill('https://github.com/fixture/demo');
  await page.getByRole('button',{name:'Analyze repository', exact:true}).click();
  await expect(page.getByRole('heading',{name:'Repository guide'})).toBeVisible({timeout:30_000});
  await expect(page.locator('.guide')).toContainText('main.py');
  const dashboard = await new AxeBuilder({page}).withTags(['wcag2a','wcag2aa','wcag21aa']).analyze();
  expect(dashboard.violations).toEqual([]);
  await page.setViewportSize({width:390,height:844});
  await expect(page.getByRole('link',{name:'New analysis'})).toBeVisible();
  await expect(page.getByRole('link',{name:'Open on GitHub'})).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
  await page.setViewportSize({width:1280,height:720});
  await page.getByRole('link',{name:'Browse source'}).click();
  await page.locator('.explorer').getByRole('button',{name:/lib\//}).click();
  await page.getByLabel('Find source files').fill('pricing');
  await page.getByRole('button',{name:'pricing.py'}).click();
  await expect(page.getByLabel('Source code')).toContainText('def discount');
  await page.getByRole('link',{name:'View in graph'}).click();
  await expect(page.locator('.react-flow__node')).toHaveCount(2);
  await expect(page.locator('.react-flow__minimap-node')).toHaveCount(2);
  await expect(page.getByText('Incoming',{exact:true})).toBeVisible();
  await page.getByRole('link',{name:'Simulate impact'}).click();
  await page.getByRole('button',{name:'Simulate change'}).click();
  await page.getByText('main',{exact:true}).click();
  await expect(page.locator('.finding[open]')).toContainText('main.py');
  await page.getByRole('link',{name:'Investigation'}).click();
  await page.getByLabel('Traceback or error log').fill('  File "lib/pricing.py", line 2, in discount\nTypeError: price');
  await page.getByRole('button',{name:'Investigate',exact:true}).click();
  await expect(page.getByText(/1 mapped observations/)).toBeVisible();
  await page.locator('.results .citation').first().click();
  await expect(page.locator('.marked-line')).toContainText('return price');
  await page.getByRole('link',{name:'Ask about file'}).click();
  await expect(page.getByLabel('Question about this repository')).toHaveValue(/lib\/pricing.py/);
  await page.getByRole('button',{name:'Ask',exact:true}).click();
  await expect(page.locator('.answer .citation').first()).toBeVisible();
  await page.getByLabel('Question about this repository').fill('Where should I start?');
  await page.getByRole('button',{name:'Ask',exact:true}).click();
  const onboarding = page.getByRole('article').filter({has:page.getByRole('heading',{name:'Where should I start?'})});
  await expect(onboarding.getByRole('heading',{name:'Local findings'})).toBeVisible();
  await expect(onboarding.locator('.citation').first()).toContainText('main.py');
  await expect(onboarding.getByText(/hosted interpretation is unavailable/i)).toHaveCount(0);
  await onboarding.getByText('How this was found',{exact:true}).click();
  await expect(onboarding.getByText('Built a repository reading guide')).toBeVisible();

  // Reuse the fixture's verified source while exercising hosted rendering without a provider.
  await page.route('**/api/snapshots/*/explain', async route => {
    const response = await route.fetch();
    const answer: Answer = await response.json();
    const hit = answer.retrieval.hits.find(item => item.chunk.source.path === 'lib/pricing.py');
    if (!hit) throw new Error('Expected pricing.py among the verified sources.');
    const source = hit.chunk.source;
    answer.explanation = {
      mode: 'hosted',
      status: 'ok',
      evidence: [source],
      interpretation: {
        claims: [{statement:'The discount function halves the input price.', citations:[source.id]}],
        uncertainty: 'This applies to the current snapshot.',
      },
    };
    await route.fulfill({response, json:answer});
  }, {times:1});
  await page.getByLabel('Question about this repository').fill('What does discount do?');
  await page.getByRole('button',{name:'Ask',exact:true}).click();
  const hostedAnswer = page.getByRole('article').filter({has:page.getByRole('heading',{name:'What does discount do?'})});
  await expect(hostedAnswer.getByRole('heading',{name:'Answer',exact:true})).toBeVisible();
  await expect(hostedAnswer.getByText('The discount function halves the input price.')).toBeVisible();
  await expect(hostedAnswer.getByText('This applies to the current snapshot.')).toBeVisible();
  await expect(hostedAnswer.locator('details.finding[open]')).toHaveCount(0);
  await hostedAnswer.getByRole('button',{name:/lib\/pricing\.py/}).click();
  await expect(page.getByLabel('Source code')).toContainText('return price / 2');
  await page.keyboard.press('Escape');
  await page.setViewportSize({width:390,height:844});
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
