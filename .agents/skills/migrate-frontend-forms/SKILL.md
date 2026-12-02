---
name: migrate-frontend-forms
description: Guide for migrating forms from the legacy JsonForm/FormModel system to the new TanStack-based form system.
---

# Form Migration Guide

This skill helps migrate forms from Sentry's legacy form system (JsonForm, FormModel) to the new TanStack-based system.

## Feature Mapping

| Old System           | New System                                | Notes                                                |
| -------------------- | ----------------------------------------- | ---------------------------------------------------- |
| `saveOnBlur: true`   | `AutoSaveForm`                            | Default behavior                                     |
| `confirm`            | `confirm` prop                            | `string \| ((value) => string \| undefined)`         |
| `showHelpInTooltip`  | `variant="compact"`                       | On layout components                                 |
| `disabledReason`     | `disabled="reason"`                       | String shows tooltip                                 |
| `extraHelp`          | JSX in layout                             | Render `<Text>` below field                          |
| `getData`            | `mutationFn`                              | Transform data in mutation function                  |
| `mapFormErrors`      | Request error adapter                     | Explicit for regular forms; provided for auto-save   |
| `saveMessage`        | `onSuccess`                               | Show toast in mutation onSuccess callback            |
| `formatMessageValue` | `onSuccess`                               | Control toast content in onSuccess callback          |
| `resetOnError`       | `onError`                                 | Call form.reset() in mutation onError                |
| `saveOnBlur: false`  | `useScrapsForm`                           | Use regular form with explicit Save button           |
| (automatic)          | `form.reset()`                            | Call after successful mutation if form stays on page |
| `help`               | `hintText`                                | On layout components                                 |
| `label`              | `label`                                   | On layout components                                 |
| `required`           | `required`                                | On layout + Zod schema                               |
| Display-only content | `DisplayField.Row` / `DisplayField.Stack` | No registered input or form state                    |

## Feature Details

### confirm → `confirm` prop

**Old:**

```tsx
{
  name: 'require2FA',
  type: 'boolean',
  confirm: {
    true: 'Enable 2FA for all members?',
    false: 'Allow members without 2FA?',
  },
  isDangerous: true,
}
```

**New:**

```tsx
<AutoSaveForm
  name="require2FA"
  confirm={value =>
    value
      ? 'Enable 2FA for all members?'
      : 'Allow members without 2FA?'
  }
  {...}
>
```

### showHelpInTooltip → `variant="compact"`

**Old:**

```tsx
{
  name: 'field',
  help: 'This is help text',
  showHelpInTooltip: true,
}
```

**New:**

```tsx
<field.Layout.Row
  label="Field"
  hintText="This is help text"
  variant="compact"
>
```

### disabledReason → `disabled="reason"`

**Old:**

```tsx
{
  name: 'field',
  disabled: true,
  disabledReason: 'Requires Business plan',
}
```

**New:**

```tsx
<field.Input
  disabled="Requires Business plan"
  {...}
/>
```

### extraHelp → JSX

**Old:**

```tsx
{
  name: 'sensitiveFields',
  help: 'Main help text',
  extraHelp: 'Note: These fields apply org-wide',
}
```

**New:**

```tsx
<field.Layout.Stack label="Sensitive Fields" hintText="Main help text">
  <field.TextArea {...} />
  <Text size="sm" variant="muted">
    Note: These fields apply org-wide
  </Text>
</field.Layout.Stack>
```

### getData → `mutationFn`

The `getData` function transformed field data before sending to the API. In the new system, handle this in the `mutationFn`.

**Old:**

```tsx
// Wrap field value in 'options' key
{
  name: 'sentry:csp_ignored_sources_defaults',
  type: 'boolean',
  getData: data => ({options: data}),
}

// Or extract/transform specific fields
{
  name: 'slug',
  getData: (data: {slug?: string}) => ({slug: data.slug}),
}
```

**New:**

```tsx
<AutoSaveForm
  name="sentry:csp_ignored_sources_defaults"
  schema={schema}
  initialValue={project.options['sentry:csp_ignored_sources_defaults']}
  mutationOptions={{
    mutationFn: data => {
      // Transform data before API call (equivalent to getData)
      const transformed = {options: data};
      return fetchMutation({
        url: `/projects/${organization.slug}/${project.slug}/`,
        method: 'PUT',
        data: transformed,
      });
    },
  }}
>
  {field => (
    <field.Layout.Row label="Use default ignored sources">
      <field.Switch checked={field.state.value} onChange={field.handleChange} />
    </field.Layout.Row>
  )}
</AutoSaveForm>
```

**Simpler pattern** - If you just need to wrap the value:

```tsx
mutationOptions={{
  mutationFn: fieldData => {
    return fetchMutation({
      url: `/projects/${org}/${project}/`,
      method: 'PUT',
      data: {options: fieldData}, // getData equivalent
    });
  },
}}
```

**Important: Typing mutations correctly**

The `mutationFn` should be typed with the API's data type (e.g., `Partial<Organization>`, `Partial<Project>`), **not** the schema-inferred type. The schema is for client-side field validation only — the mutation receives whatever the API endpoint accepts. Tying the mutation to the schema couples two unrelated concerns and can cause type errors when the schema types don't exactly match the API types.

```tsx
// ❌ Don't use generic types - breaks field type narrowing
mutationOptions={{
  mutationFn: (data: Record<string, unknown>) => {
    return fetchMutation({url: '/user/', method: 'PUT', data: {options: data}});
  },
}}

// ❌ Don't tie mutation type to the zod schema
mutationOptions={{
  mutationFn: (data: Partial<z.infer<typeof preferencesSchema>>) => {
    return fetchMutation({url: '/user/', method: 'PUT', data: {options: data}});
  },
}}

// ✅ Use the API's data type
mutationOptions={{
  mutationFn: (data: Partial<UserDetails>) => {
    return fetchMutation({url: '/user/', method: 'PUT', data: {options: data}});
  },
}}
```

Make sure the zod schema's types are compatible with (i.e., assignable to) the API type. For example, if the API expects a string union like `'off' | 'low' | 'high'`, use `z.enum(['off', 'low', 'high'])` instead of `z.string()`.

**NEVER pass call-site generics to `useMutation`, `mutationOptions`, or any TanStack Query function.** This applies to ALL generics — data, error, variables, AND context. Types must be inferred, not asserted. See the full rules in `static/AGENTS.md` under "TanStack Query Type Inference."

```tsx
// ❌ Generics on useMutation — NEVER do this
const mutation = useMutation<CodeOwner, RequestError, [Payload]>({
  mutationFn: ([payload]) => fetchMutation({url, method: 'POST', data: payload}),
});

// ❌ Generics on mutationOptions — NEVER do this either
mutationOptions<unknown, RequestError, Variables, MyContext>({...})

// ❌ Explicit context type — inferred from onMutate return
type MyContext = {changeId: string};

// ❌ RequestError as error generic — it's a type assertion in disguise
// Other things can go wrong that would NOT yield a RequestError

// ✅ Type the mutationFn payload; fetchMutation<T> carries the return type
const mutation = useMutation({
  mutationFn: (payload: {codeMappingId: string; raw: string}) =>
    fetchMutation<CodeOwner>({
      url: `/projects/${org}/${project}/codeowners/`,
      method: 'POST',
      data: payload,
    }),
});

// ✅ Context is inferred from onMutate, error is Error by default
mutationOptions({
  mutationFn: (variables: MyVars) => fetchMutation<MyResponse>({...}),
  onMutate: async () => {
    return {changeId: uniqueId()};  // context type inferred from this
  },
  onError: (_error, _vars, context) => {
    // context?.changeId is typed automatically
    // _error is Error — use runtime narrowing for RequestError
  },
})
```

### mapFormErrors → `requestErrorToFieldErrors` + `setFieldErrors`

The `mapFormErrors` function transformed API error responses into field-specific
errors. In the new system, convert Sentry API errors with
`requestErrorToFieldErrors`, then pass the Scraps `FieldErrors` result to
`setFieldErrors`.

Do not pass `RequestError` directly to `setFieldErrors`. Scraps does not depend
on Sentry's API client types.

**Old:**

```tsx
// Form-level error transformer
function mapMonitorFormErrors(responseJson?: any) {
  if (responseJson.config === undefined) {
    return responseJson;
  }
  // Flatten nested config errors to dot notation
  const {config, ...rest} = responseJson;
  const configErrors = Object.fromEntries(
    Object.entries(config).map(([key, value]) => [`config.${key}`, value])
  );
  return {...rest, ...configErrors};
}

<Form mapFormErrors={mapMonitorFormErrors} {...}>
```

Handle errors in the mutation's `onError`, not with `try`/`catch` in `onSubmit`. `onSubmit` returns `mutation.mutateAsync(value).catch(() => {})`: returning the promise keeps the form's submitting state accurate, and the empty `catch` only stops an unhandled rejection because `onError` already handled the error. `setFieldErrors` takes the `form` returned by `useScrapsForm`.

**New:**

```tsx
import {setFieldErrors} from '@sentry/scraps/form';

import {RequestError} from 'sentry/utils/requestError/requestError';

const mutation = useMutation({
  mutationFn: (data: MonitorFormData) => fetchMutation({...}),
  onError: error => {
    if (!(error instanceof RequestError)) {
      return;
    }

    // Keep custom mapping only when the legacy form reshaped the response.
    const responseJson = error.responseJSON;
    if (responseJson?.config) {
      // Flatten nested errors to dot notation
      const {config, ...rest} = responseJson;
      const errors: Record<string, {message: string}> = {};

      for (const [key, value] of Object.entries(rest)) {
        errors[key] = {message: Array.isArray(value) ? value[0] : String(value)};
      }
      for (const [key, value] of Object.entries(config)) {
        errors[`config.${key}`] = {message: Array.isArray(value) ? value[0] : String(value)};
      }

      setFieldErrors(form, errors);
    }
  },
});

const form = useScrapsForm({
  ...defaultFormOptions,
  defaultValues: {...},
  validators: {onDynamic: schema},
  onSubmit: ({value}) => mutation.mutateAsync(value).catch(() => {}),
});
```

**Simpler pattern** - For flat error responses:

```tsx
import {setFieldErrors} from '@sentry/scraps/form';

import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';

const mutation = useMutation({
  mutationFn: (data: SettingsFormData) => fetchMutation({...}),
  onError: error => {
    const handled =
      error instanceof RequestError &&
      setFieldErrors(form, requestErrorToFieldErrors(error, form.state.values));

    if (!handled) {
      toast.error(t('Unable to save changes.'));
    }
  },
});

const form = useScrapsForm({
  ...defaultFormOptions,
  defaultValues: {...},
  validators: {onDynamic: schema},
  onSubmit: ({value}) => mutation.mutateAsync(value).catch(() => {}),
});
```

`requestErrorToFieldErrors` accepts `RequestError`. Narrow unknown errors at the
Sentry call site before conversion. The adapter filters response keys against
`formApi.state.values` and returns the Scraps field-error shape. Use a direct
`FieldErrors` object only when the migration needs custom response reshaping,
such as the nested `config` example above.

For `AutoSaveForm`, standard request error handling is automatic. The Sentry
form error provider uses `requestErrorToFieldErrors` for field errors and
`getRequestErrorUserMessage` for request detail or status messages. Do not add
the regular-form `onError` handling to each auto-save field.

> **Note**: `setFieldErrors` supports nested paths with dot notation: `'config.schedule': {message: 'Invalid schedule'}`

### saveMessage → `onSuccess`

The `saveMessage` showed a custom toast/alert after successful save. In the new system, handle this in the mutation's `onSuccess` callback.

**Old:**

```tsx
{
  name: 'fingerprintingRules',
  saveOnBlur: false,
  saveMessageAlertVariant: 'info',
  saveMessage: t('Changing fingerprint rules will apply to future events only.'),
}
```

**New:**

```tsx
import {toast} from '@sentry/scraps/toast';

<AutoSaveForm
  name="fingerprintingRules"
  schema={schema}
  initialValue={project.fingerprintingRules}
  mutationOptions={{
    mutationFn: data => fetchMutation({...}),
    onSuccess: () => {
      // Custom success message (equivalent to saveMessage)
      toast.success(t('Changing fingerprint rules will apply to future events only.'));
    },
  }}
>
```

### formatMessageValue → `onSuccess`

The `formatMessageValue` controlled how the changed value appeared in success toasts. Setting it to `false` disabled showing the value entirely (useful for large text fields). In the new system, you control this directly in `onSuccess`.

**Old:**

```tsx
{
  name: 'fingerprintingRules',
  saveMessage: t('Rules updated'),
  formatMessageValue: false, // Don't show the (potentially huge) value in toast
}
```

**New:**

```tsx
mutationOptions={{
  mutationFn: data => fetchMutation({...}),
  onSuccess: () => {
    // Just show the message, no value (equivalent to formatMessageValue: false)
    toast.success(t('Rules updated'));
  },
}}

// Or if you want to show a formatted value:
onSuccess: (data) => {
  toast.success(t('Slug changed to %s', data.slug));
},
```

### resetOnError → `onError`

The `resetOnError` option reverted fields to their previous value when a save failed. In the new system, call `form.reset()` in the mutation's `onError` callback.

**Old:**

```tsx
// Form-level reset on error
<Form resetOnError apiEndpoint="/auth/" {...}>

// Or field-level (BooleanField always resets on error)
<FormField resetOnError name="enabled" {...}>
```

**New (with useScrapsForm):**

```tsx
const mutation = useMutation({
  mutationFn: (data: PasswordFormData) => fetchMutation({...}),
  // Reset form to previous values on error (equivalent to resetOnError)
  onError: () => form.reset(),
});

const form = useScrapsForm({
  ...defaultFormOptions,
  defaultValues: {password: ''},
  validators: {onDynamic: schema},
  onSubmit: ({value}) => mutation.mutateAsync(value).catch(() => {}),
});
```

**New (with AutoSaveForm):**

```tsx
<AutoSaveForm
  name="enabled"
  schema={schema}
  initialValue={settings.enabled}
  mutationOptions={{
    mutationFn: data => fetchMutation({...}),
    onError: () => {
      // The field automatically shows error state via TanStack Query
      // If you need to reset the value, you can pass a reset callback
    },
  }}
>
```

> **Note**: AutoSaveForm with TanStack Query already handles error states gracefully - the mutation's `isError` state is reflected in the UI. Manual reset is typically only needed for specific UX requirements like password fields.

### Resetting After Save

When using `useScrapsForm` for a form that stays on the page after save, call `form.reset()` in the mutation's `onSuccess`. This re-syncs the form with updated `defaultValues` so it becomes pristine again — any UI that depends on the form being dirty (like conditionally shown Save/Cancel buttons) will update correctly.

```tsx
const mutation = useMutation({
  mutationFn: (data: SettingsFormData) => fetchMutation({...}),
  onSuccess: () => form.reset(),
});

const form = useScrapsForm({
  ...defaultFormOptions,
  defaultValues,
  validators: {onDynamic: schema},
  onSubmit: ({value}) => mutation.mutateAsync(value).catch(() => {}),
});
```

> **Note**: `AutoSaveForm` handles this automatically. You only need to add this when using `useScrapsForm`.

### saveOnBlur: false → `useScrapsForm`

Fields with `saveOnBlur: false` showed an inline alert with Save/Cancel buttons instead of auto-saving. This was used for dangerous operations (slug changes) or large text edits (fingerprint rules).

In the new system, use a regular form with `useScrapsForm` and an explicit Save button. This preserves the UX of showing warnings **before** committing.

**Old:**

```tsx
{
  name: 'slug',
  type: 'string',
  saveOnBlur: false,
  saveMessageAlertVariant: 'warning',
  saveMessage: t("Changing a project's slug can break your build scripts!"),
}
```

**New:**

```tsx
import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

const slugSchema = z.object({slug: z.string().min(1, 'Slug is required')});

function SlugForm({project}: {project: Project}) {
  const mutation = useMutation({
    mutationFn: (data: {slug: string}) =>
      fetchMutation({url: `/projects/${org}/${project.slug}/`, method: 'PUT', data}),
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: {slug: project.slug},
    validators: {onDynamic: slugSchema},
    onSubmit: ({value}) => mutation.mutateAsync(value).catch(() => {}),
  });

  return (
    <form.AppForm form={form}>
      <form.AppField name="slug">
        {field => (
          <field.Layout.Stack label="Project Slug">
            <field.Input value={field.state.value} onChange={field.handleChange} />
          </field.Layout.Stack>
        )}
      </form.AppField>

      {/* Warning shown before saving (equivalent to saveMessage) */}
      <Alert variant="warning">
        {t("Changing a project's slug can break your build scripts!")}
      </Alert>

      <Flex gap="sm" justify="end">
        <form.ResetButton>Reset</form.ResetButton>
        <form.SubmitButton>Save</form.SubmitButton>
      </Flex>
    </form.AppForm>
  );
}
```

**When to use this pattern:**

- Dangerous operations where users should see a warning before committing (slug changes, security tokens)
- Large multiline text fields where you want to finish editing before saving (fingerprint rules, filters)
- Any field where auto-save doesn't make sense

**Submit through the form, not around it.** Follow the `SlugForm` pattern above — the mutation runs in `onSubmit` and the Save button is `<form.SubmitButton>`. Don't render `<form.AppForm>` without an `onSubmit` and trigger the mutation from a standalone `<Button onClick>`:

```tsx
// ❌ Form is never submitted; mutation fires from a separate button
const form = useScrapsForm({
  ...defaultFormOptions,
  defaultValues,
  validators: {onDynamic: schema},
  // no onSubmit
});

return (
  <form.AppForm form={form}>
    <form.AppField name="codeMappingId">{...}</form.AppField>
    <Button onClick={() => mutation.mutate(...)}>Save</Button>
  </form.AppForm>
);
```

A form that's never actually submitted bypasses validation, submission state, and field-error wiring.

Keep submit buttons enabled. Do not carry over legacy `disabled` conditions or add guards based on `canSubmit`, validity, dirty state, empty values, or pending state. Let submission run Zod validation and show field errors; do not duplicate validation in button state.

## Display-Only Information

For dates, status text, or other content without an input, use `DisplayField.Row` or `DisplayField.Stack` from `@sentry/scraps/form`. Do not create an `AppField` or `AutoSaveForm` just to get a layout:

```tsx
<DisplayField.Row label={t('Created')}>
  <Text>
    <DateTime date={data.dateCreated} />
  </Text>
</DisplayField.Row>
```

Remove schema entries and default values that existed only to display this content. Preserve text styling with `<Text>` where needed. Use an existing `form.Subscribe` to calculate derived display values during render; do not copy them into form state with `form.setFieldValue`.

`Row` matches the responsive field layout; `Stack` always stacks. These components use description-list semantics without a `<label>`, field context, or error-focus registration. Keep actual read-only inputs on `field.Input readOnly` inside `AppField` and `field.Layout.*` so they retain input association. Custom controls that handle form state still need `field.Base`.

See the [form generation guide](../generate-frontend-forms/SKILL.md#display-only-information) for layout props and a subscription example.

## Preserving Form Search Functionality

Sentry's SettingsSearch allows users to search for individual settings fields. When migrating forms, you must preserve this searchability by wrapping migrated forms with `FormSearch`.

### The `FormSearch` Component

`FormSearch` is a **build-time marker component** — it has zero runtime behavior and simply renders its children unchanged. Its `route` prop is read by a static extraction script to associate form fields with their navigation route, enabling them to appear in SettingsSearch results.

```tsx
import {FormSearch} from '@sentry/scraps/form';

<FormSearch route="/settings/account/details/">
  <FieldGroup title={t('Account Details')}>
    <AutoSaveForm name="name" schema={schema} initialValue={user.name} mutationOptions={...}>
      {field => (
        <field.Layout.Row label={t('Name')} hintText={t('Your full name')} required>
          <field.Input />
        </field.Layout.Row>
      )}
    </AutoSaveForm>
  </FieldGroup>
</FormSearch>
```

**Props:**

| Prop       | Type        | Description                                                                                          |
| ---------- | ----------- | ---------------------------------------------------------------------------------------------------- |
| `route`    | `string`    | The settings route for this form (e.g., `'/settings/account/details/'`). Used for search navigation. |
| `children` | `ReactNode` | The form content — rendered unchanged at runtime.                                                    |

**Rules:**

- The `route` must match the settings page URL exactly (including trailing slash).
- Wrap the **entire form section** with a single `FormSearch`, not individual fields.
- Every `<AutoSaveForm>` or `<form.AppField>` inside a `FormSearch` will be indexed. Make sure `label` and `hintText` are plain string literals or `t()` calls — computed/dynamic strings will be skipped by the extractor.

### The Form Field Registry

After adding or updating `FormSearch` wrappers, regenerate the field registry so that search results stay up to date:

```bash
pnpm run extract-form-fields
```

This script (`./scripts/extractFormFields.ts`) scans all TSX files, finds `<FormSearch>` components, extracts field metadata (`name`, `label`, `hintText`, `route`), and writes the generated registry to `static/app/views/settings/fieldRegistry.generated.ts`. **Commit this generated file** alongside your migration PR — it is part of the source tree.

> Run the command after **any** change to forms inside a `FormSearch` wrapper (adds, removals, label changes). The generated file is checked in and should not be edited manually.

### Migration: Old Forms Already Searchable

If the legacy `JsonForm` being migrated was already indexed by SettingsSearch (i.e., it had entries in `sentry/data/forms`), you **must** add a `FormSearch` wrapper to the new form so search functionality is preserved. The old and new sources coexist — new registry entries take precedence over old ones for the same route + field combination — but once you remove the legacy form the old entries will disappear.

## Zod Validation

Prefer built-in Zod validators (`.min()`, `.max()`, `.email()`, `z.enum()`, etc.). Most forms do not need `.refine()` or `.superRefine()`; reserve them for constraints that built-in validators cannot express, such as matching two fields. Do not reimplement required, length, format, or range checks with refinements. For conditionally required fields, use the rendered `AppField` validator described below.

## Handling Nullable Initial Values

Use this exception only for a required field that must start as `null` and whose submitted type must exclude `null`. Do not add `.nullable().refine()` to fields with valid non-null defaults or where `null` is an accepted value. When this exception applies, use `.nullable().refine()` in the schema, type `defaultValues` with `z.input<typeof schema>`, and call `schema.parse(value)` in `onSubmit`.

**Old:**

```tsx
{
  name: 'provider',
  type: 'select',
  required: true,
  choices: [['github', 'GitHub'], ['launchdarkly', 'LaunchDarkly']],
}
```

**New:**

```tsx
const schema = z.object({
  provider: z
    .enum(['github', 'launchdarkly'])
    .nullable()
    .refine(v => v !== null, 'Provider is required'),
});

// z.input accepts null; z.output (after refine) does not
const defaultValues: z.input<typeof schema> = {provider: null};

const form = useScrapsForm({
  ...defaultFormOptions,
  defaultValues,
  validators: {onDynamic: schema},
  onSubmit: ({value}) => {
    // schema.parse narrows null away — mutation receives z.output
    return mutation.mutateAsync(schema.parse(value)).catch(() => {});
  },
});
```

Use this pattern only when the nullable-input/non-null-output distinction is needed. The `z.input` / `z.output` distinction ensures the form accepts `null` as default while the mutation receives the validated, non-null type.

## Conditionally Required Fields

When migrating a legacy field that is required only while another value makes it visible, keep its form-level schema permissive and validate it on the rendered `AppField`. **Do not use form-level `.superRefine()` for this conditional requirement:** form-level validation still runs when the field is hidden, so a required-field error can block submission even though the user cannot see or fix that field.

```tsx
const schema = z.object({
  plan: z.enum(['standard', 'enterprise']),
  billingEmail: z.string(),
});

<form.Subscribe selector={state => state.values.plan === 'enterprise'}>
  {showBilling =>
    showBilling ? (
      <form.AppField
        name="billingEmail"
        validators={{onDynamic: z.string().trim().email('Enter a valid billing email')}}
      >
        {field => (
          <field.Layout.Stack label="Billing Email" required>
            <field.Input value={field.state.value} onChange={field.handleChange} />
          </field.Layout.Stack>
        )}
      </form.AppField>
    ) : null
  }
</form.Subscribe>;
```

For a nullable number field, use `z.number().nullable()` in the form schema and a field validator such as `z.number().positive('Amount must be greater than zero').nullable().refine(value => value !== null, 'Amount is required')`. The field validator rejects the `null` emitted when the visible input is empty.

## Lessons From Past Migrations

### Write every field out

Write each field as its own `AppField` or `AutoSaveForm`, with its label, hint, schema, and default value inline. Do not port a legacy config array into a definitions map with a generic renderer, and do not hand-type a field API to share rendering between `useScrapsForm` and `AutoSaveForm`. When two screens show the same option, repeating its label and hint is better than a shared abstraction.

### Validation messages say what to enter

- A required URL or email field that is empty shows the format message ("Enter a valid email address"), not a generic "Field is required". Required plain text uses `z.string().trim().min(1, t('Enter a value'))`.
- For an optional format field, use `z.email({error}).or(z.literal(''))`. Do not use `z.union([...], {error})`: zod reports the failing branch's own issue, so the custom message never shows.
- When the backend fixes whether a field may be empty (for example, option flags in `src/sentry/options/defaults.py`), hard-code `required` on the layout and in the schema. Do not derive it from response metadata at render time.

### Field names with dots

TanStack treats dots in a field name as nested paths.

- In `useScrapsForm`, nest `defaultValues` by the key's prefix so the field name can equal the key: `{system: {'url-prefix': ...}}` with `name="system.url-prefix"`. Flatten the values back to the keys in `onSubmit`.
- `AutoSaveForm` names must be top-level schema keys. Replace the dots (`system.url-prefix` becomes `system_url-prefix`) and map back to the key in `mutationFn`.

### AutoSaveForm resets to `initialValue`

After a successful save, `AutoSaveForm` calls `formApi.reset()`, which goes back to `initialValue`. If `initialValue` comes from a query, update that query's cache in `onSuccess`, or the field reverts to the old value. The mutation receives the schema's parsed output, so transforms such as `.trim()` apply to the saved value.

When several fields share a mutation, write a `mutationOptions` factory in a module next to the query options it updates, and pass `queryClient` in: `updateOptionMutationOptions(queryClient, key)`. Do not write a hook that returns a function.

### Radio groups

`RadioGroup` passes `Item` and `Card` to its children callback and lays items out in a row. For long labels, wrap the items in `<Stack gap="sm">` and use `field.Layout.Stack` so the options sit below the label.

## Leave Touched Files Better

A migration already puts the form's files in review, so clean up those same files in the same PR. Limit the cleanup to files the migration changes, or their colocated specs. Do not open unrelated files to clean them.

### Move components to Scraps primitives

In touched files, replace hand-rolled layout and typography with Scraps primitives. Use the **`design-system`** skill for the prop and token reference.

- Styled `div`s that only set `display: flex/grid`, `gap`, or padding become `Flex`, `Grid`, `Stack`, or `Container`.
- Raw `<p>`, `<span>`, and `<h1>`–`<h6>`, and styled text components, become `Text` or `Heading`.
- Legacy components with a Scraps equivalent (`Button`, `Alert`, `Tooltip`, `Link`, and others) become the `@sentry/scraps/*` import.
- Delete styled components that the replacement leaves unused.

Keep the rendered result the same: spacing, colors, and responsive behavior. When a primitive can't express a style without a visual change, keep the styled component and move on. If the cleanup grows larger than the migration itself, put it in its own commit so reviewers can read the two separately.

### Replace `data-test-id` with RTL queries

In touched components, remove `data-test-id` attributes, and change the specs that used them (`getByTestId`, `queryByTestId`, `findByTestId`) to the queries users rely on. Use the **`react-testing`** skill for query priority:

1. `getByRole` with a `name`, for example `screen.getByRole('button', {name: 'Save'})`
2. `getByLabelText` for form fields
3. `getByText` for non-interactive content

```tsx
// ❌ Before
<div data-test-id="slug-warning">
  {t('Changing the slug can break your build scripts!')}
</div>;
expect(screen.getByTestId('slug-warning')).toBeInTheDocument();

// ✅ After
<Alert variant="warning">{t('Changing the slug can break your build scripts!')}</Alert>;
expect(
  screen.getByText('Changing the slug can break your build scripts!')
).toBeInTheDocument();
```

Before removing an id, confirm the touched specs are its only users:

```bash
rg -n "slug-warning" static/ tests/
```

Keep the id if anything else depends on it:

- **Python acceptance tests** (`tests/acceptance/`) select elements with `[data-test-id="..."]`.
- **getsentry** is a separate repo and can't be searched from here. Keep ids on shared or exported components, which getsentry may query.
- **Styles or analytics** sometimes select `[data-test-id=...]`.

When no accessible query can find an element (for example, a purely decorative container), keep the id and its `getByTestId` query. That is the documented last resort, not a failure.

## Intentionally Not Migrated

| Feature     | Usage   | Reason                                                                                |
| ----------- | ------- | ------------------------------------------------------------------------------------- |
| `allowUndo` | 3 forms | Undo in toasts adds complexity with minimal benefit. Use simple error toasts instead. |

## Migration Checklist

- [ ] Replace JsonForm/FormModel with useScrapsForm or AutoSaveForm
- [ ] No generics on `useMutation` — type the `mutationFn` payload and use `fetchMutation<T>` for the return type
- [ ] When using `useScrapsForm` with a Save button: mutation runs in `onSubmit`, triggered by `<form.SubmitButton>` (no form that's never submitted)
- [ ] Keep submit buttons enabled; let Zod report invalid submissions instead of disabling the button
- [ ] Prefer built-in Zod validators; justify any `.refine()` or `.superRefine()`
- [ ] Convert input field config objects to JSX AppField components
- [ ] Convert display-only content to `DisplayField.Row` or `DisplayField.Stack`, without schema or form-state entries
- [ ] Validate conditionally required fields on the rendered `AppField`, with a permissive form schema
- [ ] Replace `help` → `hintText` on layouts
- [ ] Replace `showHelpInTooltip` → `variant="compact"`
- [ ] Replace `disabledReason` → `disabled="reason string"`
- [ ] Replace `extraHelp` → additional JSX in layout
- [ ] Convert `confirm` object to function: `(value) => message | undefined`
- [ ] Handle `getData` in mutationFn
- [ ] For regular forms, handle errors in the mutation's `onError` (no `try`/`catch` in `onSubmit`): narrow to `RequestError`, convert with `requestErrorToFieldErrors`, then call `setFieldErrors(form, ...)`
- [ ] For `AutoSaveForm`, use the app-provided request error handling
- [ ] Keep custom error mapping only when `mapFormErrors` reshaped the API response
- [ ] Handle `saveMessage` in onSuccess callback
- [ ] Convert `saveOnBlur: false` fields to regular forms with Save button
- [ ] Call `form.reset()` in the mutation's `onSuccess` (for forms that stay on page)
- [ ] Verify `onSuccess` cache updates merge with existing data (use updater function) — some API endpoints may return partial objects
- [ ] Wrap the migrated form with `<FormSearch route="...">` if the old form was searchable in SettingsSearch
- [ ] Run `pnpm run extract-form-fields` and commit the updated `fieldRegistry.generated.ts`
- [ ] In touched files, replace hand-rolled layout, typography, and legacy components with Scraps primitives, keeping the rendered result the same
- [ ] In touched components, remove `data-test-id` and change specs to role, label, or text queries, unless acceptance tests, getsentry, styles, or analytics still use the id
