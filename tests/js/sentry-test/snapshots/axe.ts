/* eslint-disable import/no-nodejs-modules */
import {createRequire} from 'node:module';

import type axe from 'axe-core';
import type {Page} from 'playwright';

import {darkTheme, lightTheme} from '@sentry/scraps/theme';

// Importing axe in Node crashes on the `window` shim from snapshot-setup.ts.
const AXE_PATH = createRequire(import.meta.url).resolve('axe-core/axe.min.js');

const WCAG_AA_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];

/**
 * Rules that some snapshots still break. Every other WCAG A and AA rule in axe
 * is enforced. To enforce one of these, delete it and fix the snapshots that fail.
 */
const NOT_YET_ENFORCED = [
  'aria-allowed-attr',
  'aria-progressbar-name',
  'aria-required-children',
  'aria-required-parent',
  'aria-valid-attr-value',
  'color-contrast',
  'label',
  'label-content-name-mismatch',
  'link-in-text-block',
  'link-name',
  'listitem',
  'nested-interactive',
  'scrollable-region-focusable',
  'svg-img-alt',
  'target-size',
];

declare global {
  interface Window {
    axe: typeof axe;
  }
}

/**
 * Checks the rendered component against the WCAG 2.2 A and AA rules axe can
 * automate, and describes each failing element. Changes the page, so take
 * screenshots first.
 */
export async function findAxeViolations(
  page: Page,
  theme: 'light' | 'dark'
): Promise<string[]> {
  // Snapshots are captured on a transparent page, which axe reads as white even
  // in dark mode. Restore the app background so contrast is measured against it.
  const {background} = (theme === 'dark' ? darkTheme : lightTheme).tokens;
  await page.addStyleTag({
    content: `html body { background: ${background.primary} !important; }`,
  });
  await page.addScriptTag({path: AXE_PATH});
  const {violations} = await page.evaluate(
    // Scoping to #root skips page-level rules, which a lone component cannot meet.
    options => window.axe.run('#root', options),
    {
      runOnly: WCAG_AA_TAGS,
      resultTypes: ['violations' as const],
      rules: Object.fromEntries(NOT_YET_ENFORCED.map(id => [id, {enabled: false}])),
    }
  );

  return violations.flatMap(({id, nodes}) =>
    nodes.map(node => `${id}: ${node.html}\n${node.failureSummary}`)
  );
}
