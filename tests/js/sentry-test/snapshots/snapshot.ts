/* eslint-disable import/no-nodejs-modules */
import {existsSync, mkdirSync} from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

import {createElement, type ReactElement} from 'react';
import {renderToString} from 'react-dom/server';
import createCache from '@emotion/cache';
import {CacheProvider} from '@emotion/react';
import createEmotionServer from '@emotion/server/create-instance';
import {chromium, type Browser} from 'playwright';

import type {
  SnapshotImageMetadata,
  SnapshotTestMetadata,
} from 'sentry-test/snapshots/snapshot-image-metadata';

import {APP_STYLESHEET, APP_STYLESHEET_DIR} from './appStylesheet';

const PROJECT_ROOT = path.resolve(import.meta.dirname, '../../../..');

// Snapshot pages load from this origin so the built stylesheet and its assets
// resolve the way they do in production. Requests to it are served from disk.
const SNAPSHOT_ORIGIN = 'http://snapshots.test';

function renderToHTML(
  element: ReactElement,
  theme: 'light' | 'dark',
  rootDisplay: 'inline-block' | 'block' = 'inline-block'
): string {
  const cache = createCache({key: 'snap'});
  const {extractCriticalToChunks, constructStyleTagsFromChunks} =
    createEmotionServer(cache);

  const wrapped = createElement(CacheProvider, {value: cache}, element);
  const html = renderToString(wrapped);
  const chunks = extractCriticalToChunks(html);
  const styleTags = constructStyleTagsFromChunks(chunks);

  return `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="color-scheme" content="${theme}" />
  <link rel="stylesheet" href="/${APP_STYLESHEET}" />
  ${styleTags}
  <style>
    *, *::before, *::after { animation: none !important; transition: none !important; }
    body { background: transparent !important; container-type: inline-size; }
    #root { display: ${rootDisplay}; }
  </style>
</head>
<body class="theme-${theme}">
  <div id="root">${html}</div>
</body>
</html>`;
}

function getOutputDir(): string {
  if (process.env.SNAPSHOT_OUTPUT_DIR) {
    return path.resolve(process.env.SNAPSHOT_OUTPUT_DIR);
  }
  return path.resolve(PROJECT_ROOT, '.artifacts/snapshots');
}

let _browserPromise: Promise<Browser> | null = null;

function getBrowser(): Promise<Browser> {
  if (!_browserPromise) {
    _browserPromise = chromium
      .launch({args: ['--font-render-hinting=none', '--disable-skia-runtime-opts']})
      .catch(err => {
        _browserPromise = null;
        throw err;
      });
  }
  return _browserPromise;
}

export async function closeBrowser(): Promise<void> {
  if (_browserPromise) {
    const browser = await _browserPromise;
    _browserPromise = null;
    await browser.close();
  }
}

interface TakeSnapshotOptions {
  displayName: string;
  fileSlug: string;
  group: string | null;
  metadata: SnapshotTestMetadata;
  renderFn: () => ReactElement;
  testFilePath: string;
  theme: 'light' | 'dark';
  interaction?: SnapshotInteraction;
  viewport?: {width: number; height?: number};
  viewportLabel?: string;
}

/**
 * A pointer interaction to perform before capturing, so snapshots can cover
 * `:hover` / `:active` states. Each value is a CSS selector; the first match is
 * used. `:focus-visible` is intentionally unsupported — Chromium only applies it
 * to keyboard-driven focus, so it cannot be forced reliably from a screenshot.
 */
export interface SnapshotInteraction {
  active?: string;
  hover?: string;
}

export async function takeSnapshot({
  fileSlug,
  displayName,
  renderFn,
  testFilePath,
  group,
  theme,
  metadata,
  viewport,
  viewportLabel,
  interaction,
}: TakeSnapshotOptions): Promise<void> {
  const element = renderFn();
  const fullHTML = renderToHTML(element, theme, viewport ? 'block' : 'inline-block');

  const browser = await getBrowser();
  const context = await browser.newContext({
    deviceScaleFactor: 2,
    colorScheme: theme,
    ...(viewport && {viewport: {width: viewport.width, height: viewport.height ?? 720}}),
  });

  try {
    await context.route(`${SNAPSHOT_ORIGIN}/**`, route => {
      const {pathname} = new URL(route.request().url());
      if (pathname === '/') {
        return route.fulfill({contentType: 'text/html', body: fullHTML});
      }
      const file = new URL(`.${pathname}`, APP_STYLESHEET_DIR);
      return existsSync(file)
        ? route.fulfill({path: fileURLToPath(file)})
        : route.fulfill({status: 404});
    });
    const page = await context.newPage();
    await page.goto(`${SNAPSHOT_ORIGIN}/`, {waitUntil: 'load'});

    // Wait for fonts to load
    await page.evaluate(() => document.fonts.ready);

    // Drive pointer states (:hover / :active) before capturing, if requested.
    let releaseActive: (() => Promise<void>) | undefined;
    if (interaction?.hover) {
      await page.locator(interaction.hover).first().hover();
    }
    if (interaction?.active) {
      await page.locator(interaction.active).first().hover();
      await page.mouse.down();
      releaseActive = () => page.mouse.up();
    }

    const rootElement = page.locator('#root');
    const screenshot = await rootElement.screenshot({type: 'png', omitBackground: true});

    await releaseActive?.();

    const relativePath = path.relative(PROJECT_ROOT, testFilePath);
    const dirOfTestFile = path.dirname(relativePath);
    const coreFilename = fileSlug.replace(/[^\w-]/g, '-');
    const imageFilename = `${coreFilename}.png`;

    const outputDir = path.join(getOutputDir(), dirOfTestFile);
    if (!existsSync(outputDir)) {
      mkdirSync(outputDir, {recursive: true});
    }

    const autoTags: Record<string, string> = {theme};
    if (viewportLabel) {
      autoTags.viewport = viewportLabel;
    }
    const tags = {...metadata.tags, ...autoTags};

    const meta: SnapshotImageMetadata = {
      display_name: metadata.display_name ?? displayName,
      group: metadata.group ?? group,
      tags: Object.keys(tags).length > 0 ? tags : undefined,
      canvas_theme: theme,
      context: {test_file_path: relativePath},
    };

    await Promise.all([
      fs.writeFile(path.join(outputDir, imageFilename), screenshot),
      fs.writeFile(
        path.join(outputDir, `${coreFilename}.json`),
        JSON.stringify(meta, null, 2)
      ),
    ]);
  } finally {
    await context.close();
  }
}
