# Changelog

## 0.2.0

### New Features ✨

- (explore) Add chart transformation controls by @nsdeschenes in [#128225](https://github.com/getsentry/sentry/pull/128225)

### Bug Fixes 🐛

- (ui) Replace question mark icons with info icons by @TkDodo in [#130015](https://github.com/getsentry/sentry/pull/130015)

### Internal Changes 🔧

#### Frontend

- Use tsrs for standalone type checks by @TkDodo in [#131670](https://github.com/getsentry/sentry/pull/131670)
- Use tsrs for type-aware lint by @TkDodo in [#131641](https://github.com/getsentry/sentry/pull/131641)
- Upgrade Oxlint to 1.94.0 by @TkDodo in [#131639](https://github.com/getsentry/sentry/pull/131639)

#### Other

- (deps-dev) Bump @testing-library/jest-dom from 7.0.1 to 8.0.0 in the react-testing-library-dependencies group across 1 directory by @dependabot in [#132960](https://github.com/getsentry/sentry/pull/132960)
- (lint) Drop typescript from no-default-exports by @scttcper and @claude in [#133970](https://github.com/getsentry/sentry/pull/133970)
- (tests) Run workspace suites in isolation by @TkDodo and @natemoo-re in [#127351](https://github.com/getsentry/sentry/pull/127351)

### Other

- Added: icon 'Square' to package by @Jesse-Box and @TkDodo in [#134143](https://github.com/getsentry/sentry/pull/134143)
- deps(ui): Upgrade Oxlint and Oxfmt by @scttcper and @codex in [#132976](https://github.com/getsentry/sentry/pull/132976)
- deps(ui): Upgrade rspack to 2.3.4 to fix React Compiler sourcemaps by @scttcper and @claude in [#132438](https://github.com/getsentry/sentry/pull/132438)
- deps(ui): Upgrade rspack to 2.3.1 and swc packages by @scttcper and @claude in [#129407](https://github.com/getsentry/sentry/pull/129407)
- deps(ui): Upgrade oxlint to 1.90 and oxfmt to 0.75 by @scttcper and @claude in [#129397](https://github.com/getsentry/sentry/pull/129397)

## 0.1.0

- Publish Sentry's SVG icons as explicit subpath exports, with `IconDefaultsProvider` and `SvgIcon` for shared sizing and variants.
