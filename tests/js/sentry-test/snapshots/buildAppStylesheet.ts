/* eslint-disable import/no-nodejs-modules */
import {existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

import {createRsbuild, loadConfig, mergeRsbuildConfig} from '@rsbuild/core';

import {APP_STYLESHEET, APP_STYLESHEET_DIR} from './appStylesheet';

const PROJECT_ROOT = fileURLToPath(new URL('../../../../', import.meta.url));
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

  const stylesheet = new URL(APP_STYLESHEET, APP_STYLESHEET_DIR);
  if (!existsSync(stylesheet)) {
    throw new Error(
      `Building the app stylesheet did not emit ${fileURLToPath(stylesheet)}`
    );
  }
}

async function build(): Promise<void> {
  const {content} = await loadConfig({cwd: PROJECT_ROOT});
  const outputPath = fileURLToPath(APP_STYLESHEET_DIR);

  const config = mergeRsbuildConfig(content, {
    environments: {
      app: {
        output: {distPath: {root: outputPath}},
        tools: {
          // Runs after the app's own rspack hook, which replaces the entries and
          // output path with its own, so narrow them again.
          rspack: appConfig => {
            const entries = appConfig.entry;
            if (
              typeof entries !== 'object' ||
              Array.isArray(entries) ||
              !entries[ENTRY]
            ) {
              throw new Error(`The app rspack config no longer has a ${ENTRY} entry`);
            }
            return {
              ...appConfig,
              entry: {[ENTRY]: entries[ENTRY]},
              output: {...appConfig.output, path: outputPath},
            };
          },
        },
      },
    },
  });

  const rsbuild = await createRsbuild({cwd: PROJECT_ROOT, config, environment: ['app']});
  await rsbuild.build();
}
