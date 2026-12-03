# Scraps

Scraps is the implementation of Sentry's design system. It contains the components, themes, and design tokens used to build Sentry's product interface.

The source code is open, but the system is designed for Sentry and is not intended for use in other products. This package is not a general-purpose design system.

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

The `exports` field in [package.json](./package.json) defines the published API.
Import from its explicit subpaths, including `@sentry/scraps/code/inlineCode`
and `@sentry/scraps/hotkey/kbd`. The package has no root export; unlisted module
paths remain private.
Add an entry only when its runtime and type dependencies belong to the package
or are declared dependencies. Both `Hotkey` and `Kbd` are isolated and exported
from `@sentry/scraps/hotkey`; `Kbd` also has its own `@sentry/scraps/hotkey/kbd`
entry point. App stories cover more components than this API. Published consumers
have no fallback to app components.

Consumers provide Emotion's `ThemeProvider` with `lightTheme` or `darkTheme`.
Load Rubik, Roboto Mono, and their metric-adjusted fallbacks in your app stylesheet.

```css
@import '@sentry/scraps/fonts.css';
```

The stylesheet uses relative URLs to separate WOFF2 files. For direct asset imports, use paths such as `@sentry/scraps/fonts/rubik-variable.woff2`.

To self-host without a bundler, copy `fonts.css` and the `fonts/` directory from the installed package into the same public directory, then link to `fonts.css` in your page. Keep `fonts/OFL.txt` with the font files.

## Theme CSS

`@sentry/scraps/theme.css` is the one stylesheet a page needs: it loads
`fonts.css`, the theme variables, and a small reset in `@layer scraps.reset`
(`box-sizing`, body margin, and body font and colors from the variables).
Unlayered styles override the reset. Layers that are declared after `scraps`
also override it, so with Tailwind import `theme.css` before `tailwindcss`:

```css
@import '@sentry/scraps/theme.css';
@import 'tailwindcss';
```

Each part also has its own export: `@sentry/scraps/fonts.css`,
`@sentry/scraps/variables.css`, and `@sentry/scraps/reset.css`. The reset reads
the variables, so load `variables.css` with it.

## Theme CSS variables

`@sentry/scraps/variables.css` declares the theme's semantic tokens as `--scraps-*`
custom properties in `@layer scraps.tokens`. It is generated from the
[design tokens](https://github.com/getsentry/design-engineering/tree/main/packages/tokens);
do not edit `src/theme/variables.css` or `src/theme/variables.tsx` by hand.

```css
@import '@sentry/scraps/variables.css';

.panel {
  padding: var(--scraps-space-md);
  background: var(--scraps-background-primary);
}
```

The nearest ancestor's `data-color-scheme` attribute picks the values: none or
`light` is light, `dark` is dark, and `system` follows `prefers-color-scheme`.
In dark mode, the nearest ancestor's `data-theme-dark` attribute (`ash` or
`midnight`) picks a dark theme; any other value or none keeps the default dark
theme. Scheme values live in `@layer colorScheme` and theme overrides in
`@layer themeVariant`, both inside `scraps.tokens`.
`themeVariables` from `@sentry/scraps/theme` has the same shape as the theme's
`tokens` and `shadow`, with `var(--scraps-*)` values. Components still read
literal values from the Emotion theme, so loading this file does not change
how they render yet.

## shadcn/ui theme

The repository root `registry.json` makes getsentry/sentry a shadcn GitHub
registry. Its `scraps` item installs `@sentry/scraps`, imports `theme.css` into
Tailwind's `base` layer so utilities still override it, and points the CSS variables that stock shadcn/ui components read at `--scraps-*`
variables. It also adds `success`, `warning`, and `promotion` colors, Scraps
radii, and the Rubik and Roboto Mono font stacks.

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps
```

Like Scraps components, shadcn components then follow `data-color-scheme` and
`data-theme-dark` (see [Theme CSS variables](#theme-css-variables)), not the
`.dark` class. The `scraps/theme-provider` item replaces the
`components/theme-provider.tsx` from shadcn's Vite dark mode guide. It keeps the
same `ThemeProvider` and `useTheme` API, wraps the app in `ScrapsProvider`, and
sets both `data-color-scheme` and the `.dark` class on `<html>`, so Scraps
colors and Tailwind's `dark:` variant switch together. The guide's `ModeToggle`
works unchanged.

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/theme-provider
```

The theme loads the bundled Rubik and Roboto Mono fonts through `theme.css`.

[registry.json](./registry.json) is generated from `themeVariables`, and a test
fails when it is stale or names a variable that theme.css doesn't declare.
Regenerate it after token changes:

```sh
pnpm --dir static/packages/scraps build:registry
```

The same registry is also hosted at `https://scraps.sentry.dev/r/{name}.json`,
which [vercel.json](./vercel.json) builds from master with
`build:registry:hosted`. Map the `@sentry` namespace to it in `components.json`:

```json
{"registries": {"@sentry": "https://scraps.sentry.dev/r/{name}.json"}}
```

Then `pnpm dlx shadcn@latest add @sentry/scraps @sentry/scraps/button` installs
the theme and a Scraps `Button` at `components/ui/scraps/button.tsx`.

Scraps components read their theme from [`ScrapsProvider`](#scrapsprovider),
so wrap the app in it before rendering them.

## shadcn/ui components

Each Scraps component item installs a file under `components/ui/scraps/` that
re-exports the component from `@sentry/scraps`, so it doesn't replace shadcn's
own `components/ui` files. Render them inside `ScrapsProvider`, for example
through the `scraps/theme-provider` item.

### Backdrop

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/backdrop
```

The scrim Scraps draws behind drawers and modals. It covers the viewport with
`position: fixed`, fades in with `framer-motion`, and takes its layer from
`zIndex` (`drawer`, `modal`, or `widgetBuilderDrawer`). It doesn't take
`className`, `style`, or event props other than `onClick`. Its exit fade only
runs inside an `AnimatePresence` from the `framer-motion` version that
`@sentry/scraps` installs.

```tsx
import {Backdrop} from '@/components/ui/scraps/backdrop';

function Scrim({onClose}: {onClose: () => void}) {
  return <Backdrop zIndex="modal" onClick={onClose} />;
}
```

### Badge

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/badge
```

`variant` is required, and an unsupported value throws. Use it for status
labels: `muted`, `internal`, `info`, `success`, `warning`, `danger`,
`highlight`, or `promotion`. For a linked label, use shadcn's `Badge`.

```tsx
import {Badge} from '@/components/ui/scraps/badge';

<Badge variant="success">Resolved</Badge>
<Badge variant="warning">Regressed</Badge>
<Badge variant="muted">Archived</Badge>
```

### Chip

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/chip
```

A `property`, `operator`, and `value` pill, such as a search filter. With
`onDismiss` it gets a labeled remove button that you can reach with the
keyboard. `readonly` drops the button. `size` is `xs`, `sm`, or `md`.

```tsx
import {Chip} from '@/components/ui/scraps/chip';

<Chip property="browser" operator="is" value="Chrome" onDismiss={removeFilter} />
<Chip value="unresolved" readonly />
```

### Container

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/container
```

A `div` with token-based `padding`, `background`, `borderColor`, and `radius`.
`containerType="inline-size"` makes it the query container for bare responsive
keys such as `md` inside it. `screen:` keys follow the viewport instead.

```tsx
import {Container} from '@/components/ui/scraps/container';

<Container
  containerType="inline-size"
  padding={{zero: 'md', md: 'xl'}}
  background="secondary"
  borderColor="primary"
  radius="md"
>
  Settings
</Container>;
```

### DescriptionList

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/description-list
```

Term and details pairs on a `dl` grid. `columns`, `gap`, `striped`, and
`terms` (`muted` or `strong`) change the layout.

```tsx
import {DescriptionList} from '@/components/ui/scraps/description-list';

<DescriptionList>
  <DescriptionList.Term>Occurred</DescriptionList.Term>
  <DescriptionList.Details>Jan 1, 2026 12:00:00 PM UTC</DescriptionList.Details>
  <DescriptionList.Term>Release</DescriptionList.Term>
  <DescriptionList.Details>frontend@1.2.0</DescriptionList.Details>
</DescriptionList>;
```

### EmptyState

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/empty-state
```

A centered `title`, with an optional `description`, `illustration`, and
`action`.

```tsx
import {Button} from '@/components/ui/scraps/button';
import {EmptyState} from '@/components/ui/scraps/empty-state';

<EmptyState
  title="No issues match your search."
  description="Try widening your search or adjusting your filters."
  action={<Button onClick={clearFilters}>Clear filters</Button>}
/>;
```

### Flex

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/flex
```

A flexbox with token-based `gap`, plus `align`, `justify`, `direction`, and
`wrap`. Each takes a responsive object.

```tsx
import {Flex} from '@/components/ui/scraps/flex';

<Flex gap="md" align="center" justify="between" wrap="wrap">
  <span>Project</span>
  <span>Environment</span>
  <span>Release</span>
</Flex>;
```

### Grid

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/grid
```

A CSS grid with token-based `gap` and `columns`, `rows`, or `areas`.

```tsx
import {Grid} from '@/components/ui/scraps/grid';

<Grid columns={{zero: '1fr', 'screen:md': 'repeat(3, 1fr)'}} gap="md">
  <div>Errors</div>
  <div>Transactions</div>
  <div>Replays</div>
</Grid>;
```

### Hotkey

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/hotkey
```

`Hotkey` shows a shortcut in TanStack's key format, with `Mod` as `⌘` on macOS
and `Ctrl` elsewhere. The item also exports `useHotkeys`, which registers the
same string and ignores key presses in inputs.

```tsx
import {Hotkey, useHotkeys} from '@/components/ui/scraps/hotkey';

useHotkeys([{hotkey: 'Mod+K', callback: openSearch}]);

<button type="button" onClick={openSearch}>
  Search <Hotkey value="Mod+K" />
</button>;
```

### Image

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/image
```

An `img` that requires `alt` and takes `aspectRatio`, `objectFit`, and a
token-based `radius`.

```tsx
import {Image} from '@/components/ui/scraps/image';

<Image
  src="/screenshot.png"
  alt="Issue details page"
  aspectRatio="16 / 9"
  objectFit="cover"
  radius="md"
/>;
```

### IndeterminateLoader

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/indeterminate-loader
```

A progress bar for work of unknown length. It has `role="progressbar"` and the
label `Loading`; pass `aria-label` to describe the work. `variant="monochrome"`
uses the current text color.

```tsx
import {IndeterminateLoader} from '@/components/ui/scraps/indeterminate-loader';

<IndeterminateLoader aria-label="Loading issues" />;
```

### InlineCode

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/inline-code
```

A `code` element for fragments inside text. `variant` is `neutral` or `accent`.

```tsx
import {InlineCode} from '@/components/ui/scraps/inline-code';

<p>
  Run <InlineCode>pnpm install</InlineCode> first.
</p>;
```

### Kbd

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/kbd
```

A single key cap. Use `Hotkey` for whole shortcuts.

```tsx
import {Kbd} from '@/components/ui/scraps/kbd';

<p>
  Press <Kbd>Esc</Kbd> to close.
</p>;
```

### NumberDragInput

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/number-drag-input
```

A number input that also changes its value when you drag across it, along
`axis` (`x` or `y`). Hold Shift to step by `shiftKeyMultiplier`. You can still
type a value. It takes the props of a native `input`, so give it a `label`.

```tsx
import {NumberDragInput} from '@/components/ui/scraps/number-drag-input';

<label>
  Threshold
  <NumberDragInput
    value={threshold}
    onChange={event => setThreshold(Number(event.target.value))}
    min={0}
    max={100}
  />
</label>;
```

### NumberInput

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/number-input
```

A number field with increment and decrement buttons, built on React Aria. Arrow
keys step the value and `min` and `max` clamp it. `onChange` receives the number.

```tsx
import {NumberInput} from '@/components/ui/scraps/number-input';

<NumberInput
  aria-label="Retention days"
  value={days}
  onChange={setDays}
  min={1}
  max={90}
/>;
```

### OTPInput

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/otp-input
```

One-time code entry. `format` sets the slots, with `0` for a digit, `A` for a
letter or digit, and `-` for a visual separator. Typos in `format` are type
errors. Pasting a whole code fills every slot, and `onComplete` gets the code
once every slot is filled.

```tsx
import {OTPInput} from '@/components/ui/scraps/otp-input';

<OTPInput aria-label="Verification code" format="000-000" onComplete={verify} />;
```

### Prose

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/prose
```

An `article` (or `as` another element) that spaces and styles plain headings,
paragraphs, lists, tables, blockquotes, and code inside it.

```tsx
import {Prose} from '@/components/ui/scraps/prose';

<Prose>
  <h2>Release notes</h2>
  <p>
    This release fixes <code>TypeError</code> in the issue stream.
  </p>
  <ul>
    <li>Faster search</li>
    <li>New filters</li>
  </ul>
</Prose>;
```

### Quote

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/quote
```

A `blockquote` in a `figure`, with an optional `source` caption.

```tsx
import {Quote} from '@/components/ui/scraps/quote';

<Quote source={{author: 'Ada Lovelace', label: 'Notes on the Analytical Engine'}}>
  The Analytical Engine weaves algebraic patterns.
</Quote>;
```

### Radio

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/radio
```

A native `input type="radio"`. Give each radio in a group the same `name`, so
arrow keys move the selection, and wrap them in a `fieldset` with a `legend`.
`size` is `xs`, `sm`, or `md`.

```tsx
import {Radio} from '@/components/ui/scraps/radio';

<fieldset>
  <legend>Environment</legend>
  <label>
    <Radio name="env" value="production" defaultChecked /> Production
  </label>
  <label>
    <Radio name="env" value="staging" /> Staging
  </label>
</fieldset>;
```

### SegmentedControl

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/segmented-control
```

A radio group drawn as connected buttons, built on React Aria. It's
controlled: `value` is the selected item's `key`, and `onChange` receives the
new key. Arrow keys move the selection. Name it with `aria-label`.

```tsx
import {SegmentedControl} from '@/components/ui/scraps/segmented-control';

<SegmentedControl aria-label="Time range" value={range} onChange={setRange}>
  <SegmentedControl.Item key="24h">24h</SegmentedControl.Item>
  <SegmentedControl.Item key="7d">7d</SegmentedControl.Item>
  <SegmentedControl.Item key="30d">30d</SegmentedControl.Item>
</SegmentedControl>;
```

### Separator

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/separator
```

An `hr`. `orientation` is required.

```tsx
import {Separator} from '@/components/ui/scraps/separator';

<Separator orientation="horizontal" />
<div className="flex h-6 items-center gap-2">
  Docs
  <Separator orientation="vertical" />
  Support
</div>
```

### Spinner

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/spinner
```

A circular loading indicator. It has no role or label of its own, so put it in
a status region with text. `size` is in pixels, and `mini` is a small preset.

```tsx
import {Spinner} from '@/components/ui/scraps/spinner';

<div role="status">
  <Spinner mini />
  <span className="sr-only">Loading issues</span>
</div>;
```

### Stack

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/stack
```

A column by default, with token-based `gap` and `Stack.Separator` between
items.

```tsx
import {Stack} from '@/components/ui/scraps/stack';

<Stack gap="md">
  <span>Profile</span>
  <Stack.Separator />
  <span>Notifications</span>
</Stack>;
```

### StatusIndicator

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/status-indicator
```

A pulsing dot. `variant` is `accent`, `danger`, `warning`, `success`,
`promotion`, or `muted`. Without `aria-label` it is hidden from assistive
technology, so put a visible label next to it.

```tsx
import {StatusIndicator} from '@/components/ui/scraps/status-indicator';

<span className="inline-flex items-center gap-2">
  <StatusIndicator variant="success" />
  Operational
</span>;
```

### Surface

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/surface
```

A `Container` with a layered background: `primary`, `secondary`, `tertiary`,
or `overlay`. `overlay` adds a shadow, which `elevation` sets to `low`,
`medium`, or `high`.

```tsx
import {Surface} from '@/components/ui/scraps/surface';

<Surface variant="secondary" padding="lg">
  <Surface variant="overlay" elevation="medium" padding="md">
    Popover content
  </Surface>
</Surface>;
```

### Switch

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/switch
```

A native checkbox drawn as a toggle, so Space toggles it and forms submit it.
It has no label of its own. `size` is `sm` or `lg`.

```tsx
import {Switch} from '@/components/ui/scraps/switch';

<label>
  <Switch checked={enabled} onChange={event => setEnabled(event.target.checked)} /> Email
  alerts
</label>;
```

### TextArea

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/textarea
```

A native `textarea` with Scraps input styles. `autosize` grows it with its
content, from `rows` up to `maxRows`.

```tsx
import {TextArea} from '@/components/ui/scraps/textarea';

<label>
  Description
  <TextArea autosize rows={3} maxRows={8} name="description" />
</label>;
```

### ToggleCard

```sh
pnpm dlx shadcn@latest add getsentry/sentry/scraps/toggle-card
```

A card that acts as a radio, checkbox, or button, depending on `variant`.
`ToggleCard.Indicator` draws the check mark. Selection variants are controlled
with `checked` and `onChange`, and use a native input, so keyboard input and
forms work as they do for one.

```tsx
import {ToggleCard} from '@/components/ui/scraps/toggle-card';

<ToggleCard
  variant="radio"
  name="plan"
  value="team"
  checked={plan === 'team'}
  onChange={event => setPlan(event.currentTarget.value)}
>
  <ToggleCard.Indicator />
  Team plan
</ToggleCard>;
```

## Date and duration formatting

Components and plain formatters share the same presentation options:

```tsx
import {DateTime, formatDateTime} from '@sentry/scraps/dateTime';
import {getDuration} from '@sentry/scraps/duration';

const date = '2025-01-01T12:00:00Z';
formatDateTime(date, {timezone: 'America/New_York', mode: 'time'});
<DateTime date={date} mode="time" precision="second" />;
getDuration(65, {precision: 1, style: 'short'}); // "1.1min"
getDuration(55, {minimumUnit: 'minute'}); // "1 minute"
```

Dates accept a `Date`, epoch milliseconds, or an ISO timestamp with an explicit
`Z` or UTC offset. Offset-free strings, calendar-only dates, invalid dates, and
unknown timezone identifiers return `Invalid date`.

Use `mode` to choose `dateTime`, `date`, or `time`. Time precision is
`minute`, `second`, or `millisecond`; year display is `auto`, `always`, or
`never`. Set `timezone: 'UTC'` for UTC output and `clock` to `'12'` or
`'24'`. UTC output includes its timezone label by default; `showTimezone`
controls the label explicitly. Formatting-engine types and patterns are private.

Parsing and timezone conversion use a private Temporal ponyfill, without changing
browser globals. Rendering preserves Intl's locale-specific date order, literal
characters, and time punctuation while honoring the configured clock. French
output includes `1 janv. 2025` and `1:05:06,123 PM`; Japanese output includes
`2025年1月1日` and `午後1:05`. These locale conventions replace Moment's fixed
month-first layout. Timezone labels use Intl by default. An application can supply
`getTimezoneAbbreviation(epochMilliseconds, timezone, locale)` in its formatting snapshot
to retain its existing labels. Returning `undefined` uses the Intl fallback.
Sentry supplies its already-loaded timezone lookup, preserving labels such as
`AEDT`, `AEST`, and `+0545` without adding Moment or a timezone dataset to Scraps.

Without configuration, dates use UTC and a 12-hour clock. Applications call
`configureFormatting` before rendering with one source. Its `getSnapshot`
returns the same object until preferences change, and `subscribe` notifies
consumers after a new snapshot is ready. Each snapshot contains `timezone`,
`clock`, `locale`, and matching `messages` with `t`, `tn`, and `pgettext`.
The source feeds a Zustand store shared by plain formatters and React consumers.
Plain formatters read its current snapshot; React consumers subscribe to changes.
The cleanup returned by `configureFormatting` disconnects the source and restores
the previous snapshot.

`DateTimeProvider` accepts partial timezone and clock overrides and inherits
unspecified values from its parent. Explicit component or function options win
over defaults. Use `useDateTimeFormatter()` to bind a formatter to the nearest
provider for callbacks and copied text. A free `formatDateTime` call reads
application preferences, without a React subtree's overrides.

`getDuration` accepts seconds and uses the same configured messages. Its
`minimumUnit` is a unit name such as `'millisecond'` or `'minute'`, and its
`style` is `'long'`, `'short'`, or `'narrow'`. The default style is long,
the minimum is one millisecond, and `precision` controls decimal places.
Month and year conversions remain approximate elapsed durations.

## ScrapsProvider

Wrap the app once in `ScrapsProvider` and import `@sentry/scraps/theme.css`
in your stylesheet (see [Theme CSS](#theme-css)). It sets up the theme and
mounts the hosts that `openModal()`, `openConfirmModal()`, `toast()`, and
`useDrawer().openDrawer()` render into. Without those hosts the calls do
nothing, and development builds log a warning.

```tsx
import {ScrapsProvider} from '@sentry/scraps/provider';

<ScrapsProvider colorScheme="system">
  <App />
</ScrapsProvider>;
```

- `colorScheme` (`light`, `dark`, or `system`, the default), `dark`, and
  `light` set the theme. The provider writes them to `<html>` as
  `data-color-scheme`, `data-theme-dark`, and `data-theme-light`.
- `link` renders `Link` and `Tabs` destinations through your router, for
  example `{component: RouterLink, behavior: props => props}`.
- `onCursor` is the default `Pagination` handler, usually a URL update.
- `location` is the current route. Drawers close when its pathname changes.
- `dateTime` sets the timezone and clock for `DateTime`.

### ThemeScope

`ThemeScope` from `@sentry/scraps/theme` gives a subtree its own scheme, for
example a dark panel on a light page. Values that aren't set come from the
nearest parent scope. Tooltips and menus that portal out of the scope keep its
scheme.

```tsx
import {ThemeScope} from '@sentry/scraps/theme';

<ThemeScope colorScheme="dark">
  <Panel />
</ThemeScope>;
```

## Prepare a release

Run the `Release` GitHub workflow and select the `static/packages/scraps` workspace.
Leave the version blank to use the workspace's automatic versioning policy.
Craft uses conventional commits to choose the next version and update
[CHANGELOG.md](./CHANGELOG.md). To override the version, enter an exact version
or `major`, `minor`, `patch`, or `auto`.
