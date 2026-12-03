import {pluginReact} from '@rsbuild/plugin-react';
import {defineConfig} from '@rslib/core';

export default defineConfig({
  lib: [{format: 'esm', bundle: false, dts: {build: true}, syntax: 'es2022'}],
  source: {
    entry: {
      index: ['./src/**', '!src/**/*.spec.tsx', '!src/**/*.spec.ts', '!src/**/*.mdx'],
    },
  },
  output: {
    target: 'web',
    // Ship component docs next to the code they describe, for readers of
    // node_modules.
    copy: [{from: '**/*.mdx', context: 'src'}],
  },
  plugins: [pluginReact({swcReactOptions: {importSource: '@emotion/react'}})],
});
