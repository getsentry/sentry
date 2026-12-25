import path from 'node:path';

import {defineConfig} from '@rsbuild/core';
import {pluginReact} from '@rsbuild/plugin-react';

const SCRAPS = path.resolve(import.meta.dirname, '../../../static/packages/scraps');
const scrapsAlias = {
  '@sentry/scraps/reset.css$': path.join(SCRAPS, 'reset.css'),
  '@sentry/scraps': path.join(SCRAPS, 'src'),
};

export default defineConfig({
  root: import.meta.dirname,
  mode: 'production',
  source: {entry: {index: './page.tsx'}},
  html: {title: 'Screen reader flows'},
  output: {distPath: {root: 'dist'}, assetPrefix: './', sourceMap: false},
  plugins: [
    pluginReact({swcReactOptions: {importSource: '@emotion/react'}, fastRefresh: false}),
  ],
  tools: {
    swc: {jsc: {experimental: {plugins: [['@swc/plugin-emotion', {}]]}}},
    rspack: {resolve: {alias: scrapsAlias}},
  },
});
