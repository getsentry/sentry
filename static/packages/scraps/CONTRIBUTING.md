# Contributing to Scraps

This guide is for working on `@sentry/scraps` inside the Sentry repository. For using the package in an app, see the [README](./README.md).

## Development in Sentry

The package source lives in [src](./src). Component docs (`.mdx`) sit next to their components and render in the app's Scraps viewer; `.npmignore` and the build config keep them out of the published package.

Move components, their tests, and their docs into `src` as they become isolated. The [Scraps contribution guide](../../app/components/core/overview/contributing.mdx) covers component contributions and the Figma process for changing design tokens.

Run package checks from the repository root:

```sh
pnpm --dir static/packages/scraps test
pnpm --dir static/packages/scraps typecheck
```

Typechecking checks source and tests together and emits declarations into the
ignored `.types` directory. The app uses these declarations through a TypeScript
project reference. Run `pnpm run typecheck` to check the full project in
dependency order. The release build continues to use `dist`.

To check package imports through the Sentry app's aliases, run the app integration test:

```sh
pnpm test-ci static/app/components/core/scraps.spec.tsx
```

## Build and pack

```sh
pnpm --dir static/packages/scraps pack --pack-destination .artifacts
```

The `prepack` hook builds JavaScript and declarations with
[Rslib](./rslib.config.mjs), including from a clean checkout. The package ships `dist`, the font stylesheet and WOFF2 assets, the manifest, README, and licenses.

## Public API

The `exports` field in [package.json](./package.json) defines the published API.
Import from its explicit subpaths, including `@sentry/scraps/code/inlineCode`
and `@sentry/scraps/hotkey/kbd`. The package has no root export; unlisted module
paths remain private.
Add an entry only when its runtime and type dependencies belong to the package
or are declared dependencies. Both `Hotkey` and `Kbd` are isolated and exported
from `@sentry/scraps/hotkey`; `Kbd` also has its own `@sentry/scraps/hotkey/kbd`
entry point. App stories cover more components than this API. Published consumers
have no fallback to app components.

## Design tokens

`src/theme/variables.css` and `src/theme/variables.tsx` are generated from the
[design tokens](https://github.com/getsentry/design-engineering/tree/main/packages/tokens).
Do not edit them by hand.

## shadcn registry

The repository root `registry.json` makes getsentry/sentry a shadcn GitHub
registry. [registry.json](./registry.json) is generated from `themeVariables`
and the files in [src/shadcn/ui](./src/shadcn/ui), and a test fails when it is
stale or names a variable that theme.css doesn't declare.

To publish a component, export its props type as `<Component>Props` and add a
file to `src/shadcn/ui` with a summary comment ending in a period and one
export. The registry installs the file as is:

```ts
// An animated scrim behind drawers and modals.
export {Backdrop, type BackdropProps} from '@sentry/scraps/backdrop';
```

Regenerate the registry after token or component changes:

```sh
pnpm --dir static/packages/scraps build:registry
```

The hosted copy at `https://scraps.sentry.dev/r/{name}.json` is built from
master by [vercel.json](./vercel.json) with `build:registry:hosted`.

## Prepare a release

Run the `Release` GitHub workflow and select the `static/packages/scraps` workspace.
Leave the version blank to use the workspace's automatic versioning policy.
Craft uses conventional commits to choose the next version and update
[CHANGELOG.md](./CHANGELOG.md). To override the version, enter an exact version
or `major`, `minor`, `patch`, or `auto`.
