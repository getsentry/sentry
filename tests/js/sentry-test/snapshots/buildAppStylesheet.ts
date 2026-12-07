/* eslint-disable import/no-nodejs-modules */
import {existsSync} from 'node:fs';
import path from 'node:path';

import {createRsbuild, loadConfig, type RsbuildConfig} from '@rsbuild/core';

import {APP_STYLESHEET_DIR, APP_STYLESHEET_PATH} from './appStylesheet';

const PROJECT_ROOT = path.resolve(import.meta.dirname, '../../../..');
const ENTRY = 'sentry';

/**
 * Jest global setup: builds the stylesheet the app loads on every page
 * (`entrypoints/sentry.css`) with the app's own rsbuild config, so snapshots
 * get the same CSS, import resolution, and assets as production.
 */
export default async function buildAppStylesheet(): Promise<void> {
  // Under Jest's NODE_ENV=test the build emits sentry.css as an empty JS module,
  // so build it the way the deploy does. Workers keep Jest's NODE_ENV.
  const jestNodeEnv = process.env.NODE_ENV;
  process.env.NODE_ENV = 'production';
  try {
    await build();
  } finally {
    process.env.NODE_ENV = jestNodeEnv;
  }

  const stylesheet = path.join(APP_STYLESHEET_DIR, APP_STYLESHEET_PATH);
  if (!existsSync(stylesheet)) {
    throw new Error(`Building the app stylesheet did not emit ${stylesheet}`);
  }
}

async function build(): Promise<void> {
  const {content} = await loadConfig({cwd: PROJECT_ROOT});
  const app = content.environments?.app;
  const appRspack = app?.tools?.rspack;
  const entry = app?.source?.entry?.[ENTRY];
  if (!app || !entry || typeof appRspack !== 'function') {
    throw new Error(
      `rsbuild.config.ts no longer has an app environment with a ${ENTRY} entry`
    );
  }

  const rsbuildConfig: RsbuildConfig = {
    ...content,
    environments: {
      app: {
        ...app,
        source: {...app.source, entry: {[ENTRY]: entry}},
        output: {
          ...app.output,
          distPath: {root: APP_STYLESHEET_DIR},
          cleanDistPath: true,
        },
        tools: {
          ...app.tools,
          rspack: async (config, utils) => {
            const appConfig = (await appRspack(config, utils)) ?? config;
            const entries = appConfig.entry;
            if (
              typeof entries !== 'object' ||
              Array.isArray(entries) ||
              !entries[ENTRY]
            ) {
              throw new Error(`The app rspack config no longer has a ${ENTRY} entry`);
            }
            // The app's rspack config replaces the entries and output path with
            // its own, so narrow them again.
            return {
              ...appConfig,
              entry: {[ENTRY]: entries[ENTRY]},
              output: {...appConfig.output, path: APP_STYLESHEET_DIR},
            };
          },
        },
      },
    },
  };

  const rsbuild = await createRsbuild({cwd: PROJECT_ROOT, rsbuildConfig});
  await rsbuild.build();
}
