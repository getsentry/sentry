/* eslint-disable import/no-nodejs-modules */
import {existsSync, mkdirSync, readFileSync} from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';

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

const PROJECT_ROOT = path.resolve(import.meta.dirname, '../../../..');
const FONT_CSS = ['static/packages/scraps/fonts.css', 'static/css/icon-font.css']
  .map(filename => {
    const stylesheet = path.join(PROJECT_ROOT, filename);
    return readFileSync(stylesheet, 'utf8').replaceAll(
      /url\('((?:\.\/|\.\.\/)fonts\/[\w-]+\.woff2)'\)/g,
      (_match, url: string) => {
        const font = readFileSync(path.resolve(path.dirname(stylesheet), url));
        return `url('data:font/woff2;base64,${font.toString('base64')}')`;
      }
    );
  })
  .join('\n');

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
  <style>${FONT_CSS}</style>
  ${styleTags}
  <style>
    :root { color-scheme: ${theme}; }
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; animation: none !important; transition: none !important; }
    body { font-family: 'Rubik', sans-serif; background: transparent; container-type: inline-size; }
    #root { display: ${rootDisplay}; }
  </style>
</head>
<body>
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
    const page = await context.newPage();
    await page.setContent(fullHTML, {waitUntil: 'load'});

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
