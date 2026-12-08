/* eslint-disable import/no-nodejs-modules -- Linter rule tests run in Node.js. */
import {mkdirSync, mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import path from 'node:path';
/* eslint-enable import/no-nodejs-modules */

import {RuleTester} from 'oxlint/plugins-dev';

import {noDefaultExportsOutsideRoutes} from './noDefaultExportsOutsideRoutes';

const root = mkdtempSync(path.join(tmpdir(), 'no-default-exports-outside-routes-'));
mkdirSync(path.join(root, 'app/router'), {recursive: true});
writeFileSync(
  path.join(root, 'app/router/routes.tsx'),
  `
const routes = [
  {component: make(() => import('sentry/views/issues'))},
  {component: make(() => import('sentry/views/settings/index'))},
  {component: make(() => import(
    'sentry/views/multiline'
  ))},
  {component: make(() => import("./doubleQuoted"))},
  {component: make(() => import('../relative/view'))},
  {component: make(() => import('unknown/views/unaliased'))},
];
`
);
afterAll(() => rmSync(root, {recursive: true, force: true}));

const options = [
  {routeFiles: ['app/router/routes.tsx', 'missing/routes.tsx'], aliases: {sentry: 'app'}},
];
const ruleTester = new RuleTester({cwd: root});
const routeModule = 'export default function View() { return null; }';

ruleTester.run(
  'no-default-exports-outside-routes route modules',
  noDefaultExportsOutsideRoutes,
  {
    valid: [
      ['aliased route', 'app/views/issues.tsx'],
      ['folder route', 'app/views/issues/index.tsx'],
      ['explicit index route', 'app/views/settings/index.tsx'],
      ['multiline import', 'app/views/multiline.ts'],
      ['double-quoted relative route', 'app/router/doubleQuoted.tsx'],
      ['parent-relative route', 'app/relative/view.jsx'],
    ]
      .map(([_name, filename]) => ({code: routeModule, filename: filename!, options}))
      .concat(
        [
          'function View() { return null; } export {View as default};',
          "export * as default from './view';",
          "export {default} from './view';",
        ].map(code => ({code, filename: 'app/views/issues.tsx', options}))
      ),
    invalid: [
      ['not a route', 'app/views/other.tsx'],
      ['sibling of a route', 'app/views/issuesList.tsx'],
      ['route file itself', 'app/router/routes.tsx'],
      ['unknown alias', 'unknown/views/unaliased.tsx'],
      ['route path outside the alias', 'views/issues.tsx'],
    ].map(([_name, filename]) => ({
      code: routeModule,
      filename: filename!,
      options,
      errors: 1,
      output: 'export function View() { return null; }',
    })),
  }
);

ruleTester.run(
  'no-default-exports-outside-routes without options',
  noDefaultExportsOutsideRoutes,
  {
    valid: [],
    invalid: [
      {
        code: routeModule,
        filename: 'app/views/issues.tsx',
        errors: 1,
        output: 'export function View() { return null; }',
      },
    ],
  }
);

ruleTester.run('no-default-exports-outside-routes', noDefaultExportsOutsideRoutes, {
  valid: [
    {code: 'export function MyComponent() { return <div />; }', filename: 'valid.tsx'},
    {code: 'export const MyComponent = () => <div />;', filename: 'valid.tsx'},
    {code: 'export const util = () => null;', filename: 'valid.tsx'},
    {
      code: `
        export const a = 1;
        export const b = 2;
      `,
      filename: 'valid.tsx',
    },
    {code: 'export class MyClass {}', filename: 'valid.tsx'},
    {code: 'const x = 1;', filename: 'valid.tsx'},
    {
      code: "export {default as MyComponent} from './myComponent';",
      filename: 'valid.tsx',
    },
    {
      code: "export * from './a'; export * as Components from './b';",
      filename: 'valid.tsx',
    },
  ],
  invalid: [
    {
      code: `
        function example() {}
        export default example;
      `,
      output: `
        export function example() {}
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        export function alsoExported() {}
        export default function defaultExported() {}
      `,
      output: `
        export function alsoExported() {}
        export function defaultExported() {}
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        function MyComponent() { return <div />; }
        export default MyComponent;
      `,
      output: `
        export function MyComponent() { return <div />; }
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        const Panel = styled('div')\`padding: 0;\`;
        export default Panel;
      `,
      output: `
        export const Panel = styled('div')\`padding: 0;\`;
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        const MyComponent = () => <div />;
        export default MyComponent;
      `,
      output: `
        export const MyComponent = () => <div />;
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        class MyComponent extends React.Component {};
        export default MyComponent;
      `,
      output: `
        export class MyComponent extends React.Component {};
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        enum MyShape {};
        export default MyShape;
      `,
      output: `
        export enum MyShape {};
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        interface MyShape {};
        export default MyShape;
      `,
      output: `
        export interface MyShape {};
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        type MyShape = {};
        export default MyShape;
      `,
      output: `
        export type MyShape = {};
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        let count = 0;
        export default count;
      `,
      output: `
        export let count = 0;
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default function myFunction() { return 1; }',
      output: 'export function myFunction() { return 1; }',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default class MyClass {}',
      output: 'export class MyClass {}',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default function() { return 1; }',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default class {}',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        const x = 1;
        export default x as number;
      `,
      output: `
        export const x = 1;
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        function myFn() {}
        export default myFn as unknown as () => void;
      `,
      output: `
        export function myFn() {}
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default { key: "value" };',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default [1, 2, 3];',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        import imported from './imported';
        const local = 1;
        export default imported;
      `,
      output: null,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'function example() {} export default example;',
      output: 'export function example() {}',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'const a = 1; export {a as default};',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: "export {default} from './a';",
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: "export {a as 'default'} from './a';",
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: "export * as default from './a';",
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: "export * as 'default' from './a';",
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default "hello";',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default 42;',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: 'export default () => null;',
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    // A wrapped component has no declaration to export by name.
    ...[
      `
        export function MyComponentInner() { return <div />; }
        export default wrap(MyComponentInner);
      `,
      'export default withConfig(MyComponent);',
      'export default styled(MyComponent)`color: red;`;',
      'export default withConfig(MyComponent) as React.FC;',
    ].map(code => ({code, errors: [{messageId: 'forbidden'}], filename: 'invalid.tsx'})),
    {
      code: `
        const a = 1, b = 2;
        export default b;
      `,
      output: `
        export const a = 1, b = 2;
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        export const a = 1;
        export default function foo() {}
      `,
      output: `
        export const a = 1;
        export function foo() {}
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
    {
      code: `
        export const a = 1;
        function bar() {}
        export default bar;
      `,
      output: `
        export const a = 1;
        export function bar() {}
      `,
      errors: [{messageId: 'forbidden'}],
      filename: 'invalid.tsx',
    },
  ],
});
