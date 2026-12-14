# Options and feature flags

A runtime option has three parts in three repositories. sentry-options serves its values from getsentry's `getsentry` namespace.

| Part         | Where                                                                                |
| ------------ | ------------------------------------------------------------------------------------ |
| Registration | `register(...)` in `src/sentry/options/defaults.py`, or in getsentry                 |
| Schema entry | `sentry-options/schemas/getsentry/schema.json` in getsentry                          |
| Values       | `option-values/getsentry/<target>/values.yaml` in getsentry/sentry-options-automator |

## Add an option

- Register it with `FLAG_AUTOMATOR_MODIFIABLE`. `tests/sentry/options/test_legacy_options.py` rejects new options without it. Deployment configuration, such as credentials, identifiers, and URLs, is a Django setting in `src/sentry/conf/server.py` instead.
- Add a schema entry in getsentry with the same type and default. Without one, sentry-options ignores the option's values and reads return the registered default. Automator CI rejects values for keys without a schema entry.
- Set values in the automator after the schema entry deploys. Until then, running processes ignore them.

## Remove an option

Remove an option in the same change that deletes its last reader. Each step must deploy before the next one merges.

1. Collapse every read in sentry and getsentry to the value in effect, and delete the `register()` call in the same PR. Take the value from the automator's `main` across every target, not from the registered default. If targets disagree, ask the option's owner which value wins. Remove getsentry's reads of an option that sentry registers before the registration.
2. Remove the key from every target in the automator, including `default`.
3. Remove the schema entry from getsentry.

Out of order, each step breaks something else:

- Removing the registration while code still reads the option raises `UnknownOption`.
- Removing values while code still reads the option reverts it to the registered default.
- Removing the schema entry while values remain fails validation on every automator PR.

## Remove a feature flag

Flags are registered with `manager.add(...)` in `src/sentry/features/temporary.py`. Their values are in `option-values/getsentry-features/default/values.yaml` in the automator.

1. If the frontend checks the flag, remove those checks first and wait for the deploy. Frontend and backend deploy separately. Removing the registration of an `api_expose=True` flag drops it from the organization's `features`, so frontend checks that remain evaluate false.
2. Remove the backend checks and the `manager.add(...)` call in the same PR, and keep the branch that won. Delete code, tests, and fixtures that only the losing branch used.
3. Remove the flag's entry from the automator. Nothing reports a leftover entry.

Removing the value first turns the flag off for everyone: sentry falls back to the `default=` of `manager.add`, which is usually `False`. A flag that gates a plan entitlement is permanent. Move it to `src/sentry/features/permanent.py` instead of removing it.
