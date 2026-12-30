---
name: generate-snapshot-tests
description: Generate visual snapshot test files for Sentry frontend React components. Use for testing appearance changes such as colors, spacing, typography, CSS min/max sizing, responsive layout, and visual variants, or when asked to "generate snapshot tests", "create visual snapshots", "add visual regression tests", or "snapshot this component". Accepts an optional component path or name via $ARGUMENTS.
type: workflow-process
---

# Generate Snapshot Tests

Generate a `*.snapshots.tsx` file colocated with a Sentry React component, following the established pattern used by core design system components.

Use the **`react-testing`** skill to decide whether a change needs RTL coverage, a visual snapshot, or both.

## Step 1: Locate the Component

If `$ARGUMENTS` is provided, treat it as a path or component name. Otherwise ask the user which component to snapshot.

Search strategies:

```
static/packages/scraps/src/<name>/<name>.tsx
static/app/components/core/<name>/<name>.tsx
static/app/components/core/<name>/index.tsx
static/app/components/<name>.tsx
static/app/components/<name>/index.tsx
```

Use Glob or Grep to find the file if the exact path is unknown.

Read the component source file to understand:

- The component's name and its exported `Props` / `<ComponentName>Props` type
- Union types and enum-like string literals on props (e.g., `variant`, `priority`, `size`)
- Boolean toggle props (e.g., `disabled`, `checked`, `busy`)
- Whether the component is interactive (needs `onChange={() => {}}` or similar no-op handlers)

## Step 2: Determine the Import Path

| Condition                                                                            | Import style                                                                       |
| ------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------- |
| Component lives under `static/packages/scraps/src/` or `static/app/components/core/` | `import {ComponentName, type ComponentNameProps} from '@sentry/scraps/<name>';`    |
| `AlertBadge`, `DeployBadge`, or `ProjectsBadge`                                      | `import {DeployBadge} from 'sentry/components/core/badge/deployBadge';`            |
| All other components                                                                 | `import {ComponentName, type ComponentNameProps} from 'sentry/components/<path>';` |

`@sentry/scraps/<name>` falls back to `static/app/components/core/<name>` for components that haven't moved into the package.

## Step 3: Identify Props to Snapshot

Read the TypeScript props and classify them:

| Prop type                                                 | Action                                       |
| --------------------------------------------------------- | -------------------------------------------- |
| Union of string literals (`'sm' \| 'md' \| 'lg'`)         | Snapshot each value with `it.snapshot.each`  |
| Boolean toggle with visual impact (`disabled`, `checked`) | Snapshot `true` and `false` states           |
| Boolean flag with no visual test value                    | Skip or add a single named snapshot          |
| `children` / `className` / `style` / event handlers       | Skip — not visually interesting on their own |

Prioritize props that change the component's visual appearance substantially. For interactive components (inputs, toggles), always include disabled/checked states.

## Step 4: Write the Snapshot File

Name the output file `<component-name>.snapshots.tsx` and colocate it with the component source file. For a component in `static/packages/scraps/src/<name>/`, put it in `static/app/components/core/<name>/`, where the other Scraps snapshots are.

The snapshot framework renders every case in light and dark mode. Don't add a `ThemeProvider`, a theme loop, or a `theme` tag: a `theme` tag throws an error.

### `it.snapshot.each` — for union prop variants

Use when iterating over multiple values of a single prop:

```tsx
it.snapshot.each<ComponentProps['variant']>(['info', 'warning', 'success', 'danger'])(
  '%s',
  variant => (
    <div style={{padding: 8}}>
      <Component variant={variant}>Label</Component>
    </div>
  ),
  variant => ({tags: {variant: String(variant), area: 'core'}})
);
```

The third argument to `it.snapshot.each` is the metadata function. Put every prop that varies in `tags`. `tags` requires an `area`; `SnapshotArea` in `tests/js/sentry-test/snapshots/snapshot-image-metadata.ts` lists the values.

### `it.snapshot` — for single named snapshots

Use for one-off states (disabled, checked combinations, etc.). Pass metadata as the third argument when it adds useful context:

```tsx
it.snapshot(
  'disabled-unchecked',
  () => (
    <div style={{padding: 8}}>
      <Component disabled onChange={() => {}} />
    </div>
  ),
  {tags: {disabled: 'true', area: 'core'}}
);
```

### Sizing the container

Match container sizing to what makes the component readable:

| Situation                      | Wrapper                                  |
| ------------------------------ | ---------------------------------------- |
| Default                        | `<div style={{padding: 8}}>`             |
| Width-sensitive (alerts, text) | `<div style={{padding: 8, width: 400}}>` |
| Narrow (icons, small controls) | `<div style={{padding: 8}}>`             |

### Responsive layout

Responsive layout uses container responsive props (bare keys such as `{xs: 'column', md: 'row'}`). The snapshot harness already makes `body` an `inline-size` query container, so do not wrap the component in another one. The snapshot `viewport` option sets that container's width; snapshot one width on each side of the breakpoint:

```tsx
it.snapshot('stacked', () => <Component {...props} />, {viewport: 400});
it.snapshot('side-by-side', () => <Component {...props} />, {viewport: 800});
```

SSR does not measure containers, so props resolved in JavaScript (such as `Stack` `direction` or `useResponsivePropValue`) always see the `zero` breakpoint. Only when the component uses them, wrap it in `ContainerQueryContext` with the breakpoint that matches the width from `theme.container`, as `tagDetailsTable.snapshots.tsx` does.

### Interactive components

For components that require event handlers (inputs, checkboxes, radios, switches), pass no-op handlers to satisfy required props:

```tsx
<Component onChange={() => {}} />
<Component checked onChange={() => {}} />
```

## Step 5: Order the Snapshots

Order cases from most impactful to least:

1. Primary variant/priority prop (the most visible visual differentiator)
2. Secondary variant props
3. Size variants
4. State combinations (disabled+unchecked, disabled+checked)
5. Boolean modifiers (bold, italic, etc.)
6. Edge cases and combined props

## Examples

Follow an existing file:

- Variants and boolean modifiers: `static/app/components/core/alert/alert.snapshots.tsx`
- Interactive states: `static/app/components/core/switch/switch.snapshots.tsx`

## Anti-Patterns

```tsx
// ❌ Don't omit the metadata argument — snapshot names become ambiguous
it.snapshot.each<Props['variant']>(['a', 'b'])('%s', variant => (
  <Component variant={variant} />
));

// ✅ Include metadata that reflects all varying props
it.snapshot.each<Props['variant']>(['a', 'b'])(
  '%s',
  variant => <Component variant={variant} />,
  variant => ({tags: {variant: String(variant), area: 'core'}})
);
```

```tsx
// ❌ Don't snapshot implementation-detail props like className or style
it.snapshot('custom-class', () => <Component className="foo" />);
```

## Checklist

Before finishing:

- [ ] File is named `<component-name>.snapshots.tsx` and is in the location from Step 4
- [ ] No `ThemeProvider`, theme loop, or `theme` tag
- [ ] All primary variant/priority props are snapshotted
- [ ] Interactive components include disabled and checked/unchecked states
- [ ] No lint suppressions were added
- [ ] Metadata argument is provided to `it.snapshot.each` calls
- [ ] No-op handlers (`onChange={() => {}}`) provided for required event props
- [ ] Import path follows the table in Step 2
