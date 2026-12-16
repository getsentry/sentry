import {vi} from 'vitest';

import {__jestCompat} from './jestCompat.ts';

// Jest uses the package mocks in its roots' __mocks__ folders even without a
// jest.mock() call. A spec can still call jest.unmock().
const ROOT_MOCKS = {
  prismjs: 'static/app/__mocks__/prismjs.tsx',
  'react-date-range': 'static/app/__mocks__/react-date-range.tsx',
  'react-lazyload': 'static/app/__mocks__/react-lazyload.tsx',
  '@amplitude/analytics-browser':
    'static/gsApp/__mocks__/@amplitude/analytics-browser.tsx',
};

for (const [name, file] of Object.entries(ROOT_MOCKS)) {
  vi.doMock(name, async () =>
    __jestCompat.factory(await import(/* @vite-ignore */ `/${file}`))
  );
}
