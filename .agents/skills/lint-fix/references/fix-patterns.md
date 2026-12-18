# Fix Patterns per Rule

Load this reference when fixing violations of a specific `@sentry` or `@sentry/scraps` rule. It covers every incubator rule, then the other Scraps rules with manual fixes. None of the incubator rules has an autofix.

When a violation of an incubator rule can't be fixed without changing behavior, skip it: it stays counted in the file's entry in `oxlint-suppressions.json` and stays in the backlog. Don't hide it with an `oxlint-disable` comment. Use an `oxlint-disable-next-line <rule>` comment only to keep deliberate behavior that the rule can't tell apart from a violation, and say why in the comment.

Lines that already carry an `oxlint-disable` comment for the rule are deliberate exceptions, not backlog: the backlog doesn't list them, and they aren't yours to fix. Leave the comment and the code under it as they are.

## Incubator Rules

### @sentry/prefer-nuqs

**What the rule flags**: `navigate()` (or `x.navigate()`) called with an object that only changes the query on the current page: `{query}`, `{pathname: location.pathname, query}`, or `{...location, query}`, with no options other than `replace`/`preventScrollReset`. A different `pathname`, a `hash`, `search`, or `state` is not flagged.

**Fix**: Read and write the parameters with `useQueryState` (one key) or `useQueryStates` (several) from `nuqs`. Sentry's adapter (`sentry/router/nuqsAdapter`) and the test `render()` already provide the nuqs context. Reuse the parsers in `static/app/utils/url/` (`parseAsSort`, `parseAsStringArray`, `parseAsUtcDateTime`, `parseAsBooleanLiteral`, `pageFilterParsers`) before you write a new one.

```tsx
// Before
const navigate = useNavigate();
const location = useLocation();
const sort = decodeScalar(location.query.sort) ?? 'name';
const onSort = (next: string) =>
  navigate({
    pathname: location.pathname,
    query: {...location.query, sort: next, cursor: undefined},
  });

// After
import {parseAsString, useQueryStates} from 'nuqs';

const [{sort}, setParams] = useQueryStates({
  sort: parseAsString.withDefault('name'),
  cursor: parseAsString,
});
const onSort = (next: string) => setParams({sort: next, cursor: null});
```

**Preserve**:

- History mode. `navigate()` pushes by default; nuqs replaces by default. Pass `{history: 'push'}` to keep a push (on the hook or on the setter call), and drop it where the old call had `replace: true`.
- Other parameters. nuqs leaves keys it doesn't own alone, so drop the `...location.query` spread. Clear a key by setting it to `null`, not `undefined`.
- Scrolling. Map `preventScrollReset: true` to nuqs's `scroll: false` (its default).
- Types. A parser returns typed values, so remove the `decodeScalar`/`decodeList` calls on what it now returns.

**Tests**: assert on the rendered result or on `router.location.query`. To check the history mode, pass `onNuqsUrlUpdate: jest.fn()` to `render()` and assert on its `options`.

### @sentry/scraps/no-dom-coupling

**What the rule flags**: An Emotion selector (template or object syntax, including `css` props) whose subject relies on DOM or component structure:

| Target                 | Example                                        |
| ---------------------- | ---------------------------------------------- |
| A DOM element selector | `& > button`, `svg`, `& span:last-child`       |
| A universal selector   | `& > *`                                        |
| An unscoped selector   | `& :first-child`, `& > :not(.a)`               |
| A component selector   | `${InnerWrap}`, `[InnerWrap]` as an object key |

Only the subject (the last compound) has to be scoped. A class, ID, or attribute in it is enough: `& > [data-slot]`, `& > .slot:first-child`, and `${Parent}:hover &` are valid.

**Fix, in order of preference**:

1. **Pass a prop instead of styling from outside.** Most of these selectors reach into a child to change one style. Use the child's own props (`Text variant`, `Flex gap`, `Button size`, `IconFoo size`), or style the child where it renders.
2. **Lay the content out with primitives.** A `> :first-child { display: contents }` or `> * { grid-column: ... }` override is a layout that belongs in `Grid`/`Container` props (`area`, `column`, `minWidth`).
3. **Target an explicit hook.** Add a `data-*` attribute (or class) where the child renders, and select it. For example, Scraps `Button` and `LinkButton` render `data-button-label` on their label:

   ```tsx
   // Before
   const SeerButton = styled(Button)`
     > span:last-child {
       overflow: visible;
     }
   `;

   // After: the doubled class outranks the button's base label rule
   const SeerButton = styled(Button)`
     && > [data-button-label] {
       overflow: visible;
     }
   `;
   ```

   If the child is a Scraps component with no hook, add one in `static/packages/scraps/src/` and document it there, rather than selecting its markup.

4. **Replace a component selector** (`${Child}`) with a `data-*` attribute on `Child` that the parent targets, or with a prop or state that `Child` reads itself, for example a `:hover` on `Child` driven by the parent's `group` state.

Don't swap `span` for `[class*="..."]` or an Emotion-generated class: those depend on implementation details just the same.

### @sentry/scraps/no-manual-table

**What the rule flags** (the message says which):

| messageId            | Pattern                                                                                                               |
| -------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `tableElement`       | A raw `<table>`, `<tr>`, or `<th>`                                                                                    |
| `panelHeaderColumns` | A `PanelHeader` laid out as columns (a grid template)                                                                 |
| `sharedGridTemplate` | A grid template of 3+ tracks shared by a header and rows rendered with `.map()`/`.flatMap()`: a `Grid` or styled grid |

**Fix**: Rebuild the table with `SimpleTable` from `sentry/components/tables/simpleTable`. The old grid template becomes `columns`, one `TableColumnConfig` per cell, in render order.

```tsx
// Before
const ROW = 'minmax(0, 1fr) 150px 200px';

<Panel>
  <Grid columns={ROW}>
    <Text bold>{t('Project')}</Text>
    <Text bold>{t('Status')}</Text>
    <Text bold>{t('Created')}</Text>
  </Grid>
  {projects.map(project => (
    <Grid key={project.id} columns={ROW}>
      <ProjectBadge project={project} />
      <Text>{project.status}</Text>
      <TimeSince date={project.dateCreated} />
    </Grid>
  ))}
</Panel>;

// After
import type {TableColumnConfig} from '@sentry/scraps/table';

import {SimpleTable} from 'sentry/components/tables/simpleTable';

const COLUMNS: TableColumnConfig[] = [
  {key: 'project', width: 'minmax(0, 1fr)'},
  {key: 'status', width: '150px'},
  {key: 'created', width: '200px'},
];

<SimpleTable
  columns={COLUMNS}
  header={
    <SimpleTable.HeaderRow>
      <SimpleTable.HeaderCell>{t('Project')}</SimpleTable.HeaderCell>
      <SimpleTable.HeaderCell>{t('Status')}</SimpleTable.HeaderCell>
      <SimpleTable.HeaderCell>{t('Created')}</SimpleTable.HeaderCell>
    </SimpleTable.HeaderRow>
  }
>
  {projects.map(project => (
    <SimpleTable.Row key={project.id}>
      <SimpleTable.RowCell>
        <ProjectBadge project={project} />
      </SimpleTable.RowCell>
      <SimpleTable.RowCell>{project.status}</SimpleTable.RowCell>
      <SimpleTable.RowCell>
        <TimeSince date={project.dateCreated} />
      </SimpleTable.RowCell>
    </SimpleTable.Row>
  ))}
</SimpleTable>;
```

**Map the old features**:

- Loading, error, and empty states: `SimpleTable.Loading`, `SimpleTable.Error`, `SimpleTable.Empty` as the body.
- Columns hidden at a width (`@media`/`display: none`): `visible: {md: true}` on the column config. Don't keep a media query; that's a `prefer-container-responsive-props` violation.
- Sortable headers: `sort`, `handleSortClick` or `to`, and `align` on `SimpleTable.HeaderCell`.
- Clickable rows: `SimpleTable.rowLinkStyle`. A cell that spans every column: `SimpleTable.FullWidthRow`.
- Row padding: `density` (`compressed`, `default`, `comfortable`), not overrides on cells.
- Height-limited scrolling: `scrollable` and `maxHeight`.

Read `static/app/components/tables/simpleTable/index.stories.tsx` for the rest. When the layout isn't a table (cards, a form, a list with one column), keep it and suppress the line with a reason. When the grid has no header row, it isn't flagged.

### @sentry/scraps/prefer-primitives

**What the rule flags** (the message says which):

| messageId           | Pattern                                                                                                         | Fix                                                                                                                                      |
| ------------------- | --------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `preferPrimitive`   | A styled element, `css` prop, or `style` prop with `display: flex`/`grid`, or mostly text or container styles   | `Flex` (`Stack` for `flex-direction: column`), `Grid`, `Text`, or `Container`, as the message names                                      |
| `preferButton`      | A native `<button>` or `styled('button')`                                                                       | `Button` from `@sentry/scraps/button`                                                                                                    |
| `preferHeading`     | An `<h1>`–`<h6>` or `styled('h2')`                                                                              | `<Heading as="h2" size="...">` from `@sentry/scraps/text`                                                                                |
| `preferLayoutProps` | `styled(Flex)` (or another component) that only sets spacing, or a styled layout element that only sets margins | Primitive props (`gap`, `padding`, `align`, `justify`) on the component; move margins to the parent's `gap` or the element's own padding |

Translate each declaration to a prop and its theme token. Use the `design-system` skill for the full prop list:

```tsx
// Before
const Header = styled('div')`
  display: flex;
  align-items: center;
  gap: ${p => p.theme.space.md};
  padding: ${p => p.theme.space.lg} ${p => p.theme.space.xl};
`;
const Label = styled('span')`
  font-size: ${p => p.theme.font.size.sm};
  color: ${p => p.theme.tokens.content.secondary};
  font-weight: 500;
`;

// After
<Flex align="center" gap="md" padding="lg xl">
  <Text size="sm" variant="muted" bold>
    {label}
  </Text>
</Flex>;
```

| CSS                                                       | Prop                                                   |
| --------------------------------------------------------- | ------------------------------------------------------ |
| `display: flex; flex-direction: column`                   | `<Stack>` (or `<Flex direction="column">`)             |
| `align-items`, `justify-content`, `flex-wrap`             | `align`, `justify`, `wrap`                             |
| `gap`, `padding`                                          | `gap`, `padding` with space tokens (`"md"`, `"lg xl"`) |
| `grid-template-columns`, `grid-area`                      | `columns`, `area` on `Grid`/`Container`                |
| `background`, `border`, `border-radius`                   | `background`, `border`, `radius` on `Container`        |
| `font-size`, `font-weight: 500`, `font-family: monospace` | `size`, `bold`, `monospace` on `Text`                  |
| `color: theme.tokens.content.secondary`                   | `variant="muted"`                                      |
| `text-overflow: ellipsis`, `white-space`, `text-align`    | `ellipsis`, `wrap`, `align`                            |

**Preserve**:

- The element. Pass `as` (`<Flex as="li">`, `<Text as="p">`) so semantics, CSS selectors, and tests that query by tag keep working.
- Form behavior. `Button` defaults to `type="button"`; a native `<button>` inside a `<form>` submits. Add `type="submit"` where the old button submitted.
- Heading level. Keep `as="hN"` and choose `size` explicitly: `Heading` doesn't size by level.
- Styles with no prop (`transition`, `cursor` on a `Flex`, `&:hover`). Keep a small `styled(Flex)` for those, or a render-prop child: `<Flex>{props => <Foo {...props} />}</Flex>`. The rule only flags styles that are mostly expressible as props.

Turned off in tests and in `static/app/components/core/` and `static/packages/scraps/src/`.

### @sentry/scraps/prefer-container-responsive-props

**What the rule flags**: In Emotion styles, any `@container` query, and any `@media` query on a layout feature (`width`, `height`, `aspect-ratio`, `orientation`); `useMedia()` with a width query; responsive prop keys prefixed with `screen:` outside `static/packages/`. Non-layout media features (`prefers-reduced-motion`, `hover`, `pointer`, `prefers-color-scheme`, `print`) and modal sizing in `modalCss` are allowed.

**Fix**: Move the responsive declarations onto a primitive's responsive props, keyed by container breakpoints (`zero`, `3xs`, `2xs`, `xs`, `sm`, `md`, `lg`, `xl`, then `2xl` to `5xl`; widths in `size.container` in `static/packages/scraps/src/tokens/size.tsx`). Bare keys resolve against the nearest ancestor with `containerType="inline-size"`; the organization layout already sets one around page content.

```tsx
// Before
const Layout = styled('div')`
  display: grid;
  grid-template-columns: 1fr;
  gap: ${p => p.theme.space.md};

  @media (min-width: ${p => p.theme.breakpoints.md}) {
    grid-template-columns: 1fr 300px;
  }
`;

// After
<Grid columns={{zero: '1fr', md: '1fr 300px'}} gap="md">
```

| Before                                             | After                                                                      |
| -------------------------------------------------- | -------------------------------------------------------------------------- |
| `@media (max-width: ...) { display: none; }`       | `display={{zero: 'none', sm: 'block'}}` on the primitive                   |
| Media query on a `SimpleTable` column              | `visible: {md: true}` in its `TableColumnConfig`                           |
| `useMedia(`(min-width: ${theme.breakpoints.md})`)` | `useContainerBreakpoint()` from `@sentry/scraps/layout`, compared to a key |
| `{'screen:md': 'row'}`                             | `{md: 'row'}`                                                              |

**Check the result.** Container and viewport widths differ: a sidebar or drawer is much narrower than the viewport. Look at the page at a few widths, and pick the breakpoint that matches the old layout in its real container, not the same name. A component that needs to reflow by its own width gets a parent `<Container containerType="inline-size">`.

Leave `screen:` keys that already have a suppression alone. When the behavior you're fixing has to follow the viewport (for example, hiding text the whole page layout depends on), use a `screen:` key with a suppression that says why. Don't use one just to avoid choosing a container breakpoint:

```tsx
// Hide by viewport width; a container query would change where first seen appears.
// oxlint-disable-next-line @sentry/scraps/prefer-container-responsive-props
display={{zero: 'none', 'screen:md': 'flex'}}
```

### @sentry/scraps/no-legacy-colors

**What the rule flags**: Any read of the legacy palette, `theme.colors`, on `theme`, `p.theme`, `props.theme`, `useTheme()`, `ThemeFixture()`, or a variable whose name ends in `Theme`. Files in `static/packages/scraps/src/theme/` are exempt.

**Fix**: Replace the palette step with the token for the element's role. These steps have a token with the same value in light and dark mode, so the swap doesn't change rendering. The roles are `accent` (blue), `danger` (red), `warning` (yellow), `success` (green), and `promotion` (pink).

| Before                                     | After                                                                 |
| ------------------------------------------ | --------------------------------------------------------------------- |
| `colors.surface500` / `400` / `300`        | `tokens.background.primary` / `secondary` / `tertiary`                |
| `colors.gray500`                           | `tokens.content.secondary`                                            |
| `colors.blue500`, `red500`, `pink500`      | `tokens.content.accent`, `content.danger`, `content.promotion`        |
| `colors.gray400`                           | `tokens.graphics.neutral.vibrant`                                     |
| `colors.blue400`, `red400`, ...            | `tokens.graphics.accent.vibrant`, `graphics.danger.vibrant`, ...      |
| `colors.gray100`, `red100`, ... (not blue) | `tokens.background.transparent.neutral.muted`, `...danger.muted`, ... |
| `colors.gray600` / `gray700`               | `tokens.interactive.link.neutral.hover` / `active`                    |
| `colors.blue600` / `blue700`               | `tokens.interactive.link.accent.hover` / `active`                     |

Other steps, such as `gray800`, `surface200`, `surface100`, and the `200` and `300` steps, have no token with the same values. Pick the token for what the element is (text, graphic, border, background) and check the result in light and dark mode. Leave a use suppressed when no token fits, such as a chart series palette.

### @sentry/scraps/no-raw-values

**What the rule flags**: A hardcoded value on a theme token scale in Emotion styles: colors (hex, `rgb()`, `hsl()`), spacing, radius, border width, font size, font weight, and line height. Zero, keywords, `em` lengths, `calc()`, and `var()` are allowed. The message names the theme scale to use, such as `theme.space`.

**Fix**: Replace the value with a token from that scale.

- If the value equals a token, use it: `padding: 8px` → `padding: ${p => p.theme.space.md}`.
- If it doesn't, pick the nearest token and check that the layout still looks right. When the exact value matters (for example, to line up with an icon or a third-party element), leave it suppressed.
- Font weights off the scale (`bold`, `600`) are reported on purpose, so code moves to the scale. The nearest weight changes how the text looks, so check it.
- For colors, pick the semantic token for the element's role (`theme.tokens.content.*`, `background.*`, `border.*`), not the token whose light-mode value matches. The color changes in dark mode, so check both schemes.
- In an inline `style` on a Scraps primitive, use the primitive's prop when it has one: `<Stack padding="xl">`.

### @sentry/prefer-fake-timers

**What the rule flags**, in a test body that has not turned on fake timers:

| messageId          | Pattern                                                                         |
| ------------------ | ------------------------------------------------------------------------------- |
| `preferFakeTimers` | `waitFor(..., {timeout: N})`, or `findBy*`/`findAllBy*` with a `timeout` option |
| `sleep`            | `await new Promise(resolve => setTimeout(resolve, N))`                          |

**First, check what the wait is for.**

- **Nothing.** A sleep that waits "to make sure X didn't happen", or a `timeout` raised for a slow CI run, usually tests nothing: delete it, or drop the `timeout` option.

  ```tsx
  // Before
  await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));
  await new Promise(resolve => setTimeout(resolve, 100));
  expect(mutationFn).not.toHaveBeenCalled();

  // After
  await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));
  expect(mutationFn).not.toHaveBeenCalled();
  ```

- **A real delay in the code** (a debounce, poll interval, countdown, or retry): use fake timers and advance the clock by that delay.

  ```tsx
  describe('polling', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(async () => {
      try {
        cleanup();
        await act(() => jest.runOnlyPendingTimersAsync());
      } finally {
        jest.useRealTimers();
      }
    });

    it('refetches after the poll interval', async () => {
      render(<Component />);
      expect(await screen.findByText('Running')).toBeInTheDocument();

      await act(() => jest.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
      expect(await screen.findByText('Done')).toBeInTheDocument();
    });
  });
  ```

Only one test in a file needs fake timers? Wrap it in its own `describe` with the hooks above, so the other tests keep real timers. Calling `jest.useFakeTimers()` adds `require-fake-timer-cleanup` requirements; follow them in the same change.

### @sentry/require-fake-timer-cleanup

**What the rule flags** (the message says which):

| messageId                     | Fix                                                                                                                              |
| ----------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `useFakeTimersNotInHook`      | Move `jest.useFakeTimers()` directly into `beforeEach`, `beforeAll`, `it`, or `test`, not a helper or the `describe` body.       |
| `missingCleanup`              | Add the matching teardown that calls `jest.useRealTimers()`: `afterEach` for a test or `beforeEach`, `afterAll` for `beforeAll`. |
| `missingRunOnlyPendingTimers` | Flush pending timers before restoring real ones.                                                                                 |
| `missingUnmount`              | Call `cleanup()` (imported from `sentry-test/reactTestingLibrary`) before the flush, so polling components stop.                 |
| `missingFinally`              | Put the flush in `try` and `jest.useRealTimers()` first in `finally`, so a failing flush can't leak fake timers.                 |

The teardown that satisfies all of them:

```tsx
import {act, cleanup, render} from 'sentry-test/reactTestingLibrary';

beforeEach(() => {
  jest.useFakeTimers();
});

afterEach(async () => {
  try {
    cleanup(); // only when the file renders components
    await act(() => jest.runOnlyPendingTimersAsync());
  } finally {
    jest.useRealTimers();
  }
});
```

Use the sync form (`act(() => jest.runOnlyPendingTimers())`) when the teardown isn't `async`. Put the teardown in the same `describe` as the setup, or an ancestor. For fake timers turned on inside a single `it`, move the call to a `beforeEach` in a `describe` around that test, as for `prefer-fake-timers`.

## Other Scraps Rules

### no-core-import

**Has autofix**: Yes — use `pnpm run lint:js --fix <paths>`.

**Transformation**: `sentry/components/core/<component>[/subpath]` → `@sentry/scraps/<component>`

| Before                                                               | After                                                    |
| -------------------------------------------------------------------- | -------------------------------------------------------- |
| `import {Button} from 'sentry/components/core/button'`               | `import {Button} from '@sentry/scraps/button'`           |
| `import {Select} from 'sentry/components/core/select/compactSelect'` | `import {Select} from '@sentry/scraps/select'`           |
| `import type {ButtonProps} from 'sentry/components/core/button'`     | `import type {ButtonProps} from '@sentry/scraps/button'` |

**Edge cases handled by autofix**:

- Deep paths collapse to the first component segment
- Type-only imports preserved
- Mixed named imports (value + type) preserved
- Multiple imports from different core paths fixed independently

**Edge cases to verify after autofix**:

- Files with multiple `sentry/components/core/*` imports that resolve to the same `@sentry/scraps/*` path — check for duplicate import statements that need manual merging

### no-token-import

**Has autofix**: No.

**What the rule enforces**: Imports from `@sentry/scraps/tokens` (and its subpaths) are only allowed in the scraps theme and tokens directories.

**Manual fix**: Move the token usage to a component that accesses tokens via `theme.tokens.*` through `useTheme()` or styled-component theme callback, rather than importing raw token values directly.

### use-semantic-token

**Has autofix**: No.

**What the rule enforces**: Theme tokens (`theme.tokens.*`) must only be used with CSS properties that match the token's semantic category.

**Manual fix**: Replace the token with one from the correct category for the CSS property being used. Consult [token-taxonomy.md](token-taxonomy.md) for the full mapping.

**Example fixes**:

| CSS Property   | Wrong Token                         | Correct Token                                              |
| -------------- | ----------------------------------- | ---------------------------------------------------------- |
| `color`        | `theme.tokens.border.primary`       | `theme.tokens.content.primary`                             |
| `background`   | `theme.tokens.content.primary`      | `theme.tokens.background.primary`                          |
| `border-color` | `theme.tokens.background.secondary` | `theme.tokens.border.secondary`                            |
| `box-shadow`   | `theme.tokens.content.primary`      | `theme.tokens.focus.primary` or `theme.tokens.elevation.*` |

**Pattern**: Keep the same specificity level (`.primary`, `.secondary`, etc.) — just change the category prefix.

### restrict-jsx-slot-children

**Has autofix**: No.

**What the rule enforces**: Only specific components (from specific imports) may appear as children in configured JSX slot props.

**Manual fix**: Replace the disallowed JSX element with one from the allowed set. The error message tells you which components are allowed and from which import source:

```
<div> is not allowed in 'menuHeaderTrailingItems'. Use: MenuComponents.HeaderButton, MenuComponents.CTAButton from '@sentry/scraps/compactSelect', or Flex, Stack, Grid, Container from '@sentry/scraps/layout'.
```

Use the suggested components. If you need custom behavior, wrap your content in an allowed layout component.

### prefer-tokens

**What the rule flags**: A hardcoded style value that equals a theme token on its property's scale, such as `padding: 8px` (`theme.space.md`) or `font-weight: 500` (`theme.font.weight.sans.medium`). The message names the matching tokens. In `styled` templates the rule also offers one suggestion per token.

**Fix**: Replace the value with the token it names.

- In a `styled` template, apply the suggestion: `padding: ${p => p.theme.space.md};`.
- In a `css` template or an object style, use the `theme` already in scope (`p.theme`, a `theme => css` callback, or `useTheme()`).
- In an inline `style` on a Scraps primitive, use the primitive's prop instead when it has one: `<Stack padding="xl">`, `<Flex marginBottom="md">`.
- When several tokens match, pick the one that fits the element: `font.weight.mono.*` only for monospace text.

Size, radius, border, and typography tokens have the same value in every theme, so these fixes don't change rendering. Color tokens change in dark mode: replace a raw color only when the token is the color the element should have in both schemes. Leave colors that copy another product's UI, such as notification previews, suppressed.
