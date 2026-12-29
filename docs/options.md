# Options and feature flags

This guide covers automator-managed runtime options in SaaS and temporary FlagPole flags. Deployment settings, application state and self-hosted configuration follow separate workflows.

A runtime option has three parts across three repositories.

| Part         | Where                                                                                |
| ------------ | ------------------------------------------------------------------------------------ |
| Registration | `register(...)` in `src/sentry/options/defaults.py`, or in getsentry                 |
| Schema entry | `sentry-options/schemas/getsentry/schema.json` in getsentry                          |
| Values       | `option-values/getsentry/<target>/values.yaml` in getsentry/sentry-options-automator |

## Add an option

1. Register it with `FLAG_AUTOMATOR_MODIFIABLE`. `tests/sentry/options/test_legacy_options.py` rejects new options without it. Put deployment configuration such as credentials, identifiers and URLs in Django settings in `src/sentry/conf/server.py`.
2. Add a schema entry in getsentry with the same type and default. The [automator schema coverage check](https://github.com/getsentry/sentry-options-automator/pull/11096) checks keys in values files. It cannot catch a missing schema entry for a registration with no values.
3. Wait for the schema to deploy to every region and single-tenant deployment before setting values in the automator. Processes without the schema entry ignore those values.

When the schema entry or value is missing, [Sentry's option manager](../src/sentry/options/manager.py) checks `SENTRY_OPTIONS` on disk, then `SENTRY_DEFAULT_OPTIONS`, then the registered default. Removing a value while readers remain can change their behavior.

## Remove an option

Verify what each target serves before replacing any reads. Compare the automator's `default` and target overrides with the deployed schema, values and fallbacks. If targets disagree or you cannot verify the effective value, stop and ask the option's owner how to proceed.

Wait for each step to deploy to every region and single-tenant deployment before merging the next.

1. If getsentry reads an option registered in sentry, replace those reads with the verified behavior and deploy getsentry first.
2. Replace the remaining reads in the registering repository and delete `register()` in the same PR. A surviving read raises `UnknownOption`.
3. Remove the key from every target in the automator, including `default`.
4. Remove the schema entry from getsentry. Any leftover values would fail the automator schema coverage check on unrelated PRs too.

## Remove a feature flag

Check both sentry and getsentry for consumers. Verify the winning behavior across all segments in `option-values/getsentry-features/default/values.yaml`. If the flag gates a plan entitlement, move its registration from `src/sentry/features/temporary.py` to `src/sentry/features/permanent.py` and keep its value. Stop there.

1. Remove frontend checks first and wait for the frontend deploy. Removing an `api_expose=True` registration drops the flag from the organization's `features`, so remaining frontend checks evaluate false.
2. Deploy changes to any getsentry consumers before removing a sentry registration. In the registering repository, remove the remaining backend checks and the `manager.add(...)` call in the same PR. Keep the winning branch and delete code, tests and fixtures used only by the losing branch.
3. Wait for the backend changes to deploy to every region and single-tenant deployment before removing the flag's automator entry.

Removing the value early can enable or disable the feature for remaining readers. If no handler decides, [Sentry checks](../src/sentry/features/manager.py) `SENTRY_FEATURES`, which `manager.add(...)` initializes from `default=` unless already configured.
