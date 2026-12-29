## 4.17.0

### New Features ✨

- (ai-monitoring) Return conversation trees and record their adoption by @obostjancic in [#136017](https://github.com/getsentry/sentry/pull/136017)

## 4.16.0

### Bug Fixes 🐛

- (auth) Don't treat GitHub rate limits as a failed SSO check by @dcramer and @Jeffreyhung with @sentry-junior and @claude in [#135995](https://github.com/getsentry/sentry/pull/135995)

## 4.15.0

### Bug Fixes 🐛

- (sentry-apps) Use the shared organization access check by @dcramer and @Jeffreyhung with @sentry-junior in [#135984](https://github.com/getsentry/sentry/pull/135984)

## 4.14.0

### New Features ✨

- (repos) Add an endpoint to unlink a repository from a project by @BYK with @sentry-junior in [#135945](https://github.com/getsentry/sentry/pull/135945)

## 4.13.0

### Bug Fixes 🐛

- (releases) Make environment filters cover every number on the releases list by @BYK with @sentry-junior in [#135934](https://github.com/getsentry/sentry/pull/135934)

## 4.12.0

### New Features ✨

- (apidocs) Publish the related issues endpoint as experimental by @BYK with @sentry-junior in [#135930](https://github.com/getsentry/sentry/pull/135930)

## 4.11.0

### New Features ✨

- (seer) Send a batch of issues to scheduled agentic triage by @aliu39 with @claude in [#135044](https://github.com/getsentry/sentry/pull/135044)

## 4.10.1

### Internal Changes 🔧

- (@sentry/api) Generate code and type declarations with tsrs by @scttcper with @claude in [#135828](https://github.com/getsentry/sentry/pull/135828)

## 4.10.0

### New Features ✨

- (ai-monitoring) Detect deprecated AI models in agent traces by @jonbesga in [#135476](https://github.com/getsentry/sentry/pull/135476)

## 4.9.0

### New Features ✨

- (api) Describe Sentry's web pages in @sentry/api by @BYK with @sentry-junior in [#135832](https://github.com/getsentry/sentry/pull/135832)

## 4.8.0

### New Features ✨

- (inbox) Include issue status in subject metadata by @malwilley in [#135829](https://github.com/getsentry/sentry/pull/135829)

## 4.7.1

### Internal Changes 🔧

- (deps) Bump tsrs to 7.1.0 and add it to the pnpm catalog by @scttcper with @sentry-junior in [#135811](https://github.com/getsentry/sentry/pull/135811)

## 4.7.0

### Bug Fixes 🐛

- (integrations) Return 429 from stacktrace-link when a provider rate limits us by @giovanni-guidini in [#135783](https://github.com/getsentry/sentry/pull/135783)

## 4.6.0

### New Features ✨

- (attributes) Publish the trace item attribute details endpoint by @BYK with @sentry-junior in [#135641](https://github.com/getsentry/sentry/pull/135641)

## 4.5.0

### New Features ✨

- (releases) Add userAgent and an excludeUserAgentPrefix filter to the org deploys list by @jaydgoss in [#135140](https://github.com/getsentry/sentry/pull/135140)

## 4.4.2

### Internal Changes 🔧

- (integrations) Remove skip_oldest from start_grace_period_for_provider by @giovanni-guidini and @bruno-garcia with @sentry-junior in [#135575](https://github.com/getsentry/sentry/pull/135575)

## 4.4.1

### Bug Fixes 🐛

- (api) Throw a clear error when a page is not a list by @MathurAditya724 with @sentry-junior in [#135637](https://github.com/getsentry/sentry/pull/135637)

## 4.4.0

### New Features ✨

- (workflow_engine) Provision organization activity detectors by @shashjar in [#132443](https://github.com/getsentry/sentry/pull/132443)

## 4.3.1

### New Features ✨

- (slack) Add organization and project default Slack channel options by @leeandher in [#135353](https://github.com/getsentry/sentry/pull/135353)

## 4.3.0

### New Features ✨

- (api) Treat metrics labels as legacy datasets by @mjq with @sentry-junior in [#135499](https://github.com/getsentry/sentry/pull/135499)

## 4.2.0

- No documented changes.

## 4.1.0

### New Features ✨

#### Auth

- Add member_directory:read scope by @DominikB2014 with @sentry-junior in [#135350](https://github.com/getsentry/sentry/pull/135350)
- Add organization_meta:read scope by @DominikB2014 with @sentry-junior in [#135339](https://github.com/getsentry/sentry/pull/135339)
- Add project_meta:read scope by @DominikB2014 with @sentry-junior in [#135323](https://github.com/getsentry/sentry/pull/135323)
- Add release:read and release:write scopes by @DominikB2014 with @sentry-junior in [#135187](https://github.com/getsentry/sentry/pull/135187)

#### Preprod

- Add a public experimental endpoint to list snapshots by @BYK with @sentry-junior in [#135401](https://github.com/getsentry/sentry/pull/135401)
- Decide artifact expiry from the dates on the row by @lcian in [#132003](https://github.com/getsentry/sentry/pull/132003)

#### Other

- (investigations) Add trigger attribution to the investigation list by @trevor-e, @billyvg and @Chelseahua with @sentry-junior in [#133880](https://github.com/getsentry/sentry/pull/133880)
- (onboarding) Add an endpoint for plan-aware SDK setup defaults by @BYK with @sentry-junior and @getsantry in [#135237](https://github.com/getsentry/sentry/pull/135237)
- (settings) Add a user preference for default homepage by @malwilley in [#135343](https://github.com/getsentry/sentry/pull/135343)

### Bug Fixes 🐛

#### Attribute Context

- Report datasets that a delete missed by @nikkikapadia with @sentry-junior in [#135206](https://github.com/getsentry/sentry/pull/135206)
- Return 404 when delete matches no context by @nikkikapadia with @sentry-junior in [#135204](https://github.com/getsentry/sentry/pull/135204)

#### Other

- (workflow-engine) Preserve legacy issue alert frequency triggers by @saponifi3d in [#135411](https://github.com/getsentry/sentry/pull/135411)

### Internal Changes 🔧

#### API

- Release a major when a breaking change is pending by @BYK with @sentry-junior in [#135202](https://github.com/getsentry/sentry/pull/135202)
- Check removed exports against the base commit, not npm by @wedamija in [#135200](https://github.com/getsentry/sentry/pull/135200)

#### Investigations

- Call the notebook details endpoint Retrieve an Investigation by @Dhrumil-Sentry with @sentry-junior in [#135501](https://github.com/getsentry/sentry/pull/135501)
- Stop reading old investigation engine data by @NicoHinderling with @getsantry in [#135409](https://github.com/getsentry/sentry/pull/135409)

#### Other

- (hybridcloud) Remove the project key replica RPC and model by @valencitas with @claude in [#135304](https://github.com/getsentry/sentry/pull/135304)
- (metrics) Remove obsolete on-demand metric spec generation by @jjbayer with @codex in [#135290](https://github.com/getsentry/sentry/pull/135290)
- Bump oxlint to 1.98.0 by @BYK with @sentry-junior in [#135130](https://github.com/getsentry/sentry/pull/135130)

## 4.0.0

### Breaking Changes 🛠

- (inbox) Remove item deletion from the inbox API by @malwilley in [#134764](https://github.com/getsentry/sentry/pull/134764)

### New Features ✨

#### Auth

- Map each trace item type to the scope that reads it by @DominikB2014 with @sentry-junior in [#134778](https://github.com/getsentry/sentry/pull/134778)
- Accept attachment:read on the event attachments list by @DominikB2014 with @sentry-junior in [#134935](https://github.com/getsentry/sentry/pull/134935)
- Add sentry_app:read, write, admin and publish scopes by @DominikB2014 with @sentry-junior in [#134958](https://github.com/getsentry/sentry/pull/134958)
- Add integration:read, integration:write and integration:admin scopes by @DominikB2014 with @sentry-junior in [#134957](https://github.com/getsentry/sentry/pull/134957)
- Add telemetry:read scope by @DominikB2014 with @sentry-junior in [#132021](https://github.com/getsentry/sentry/pull/132021)

#### Inbox

- Rename the completion status setting to investigations by @hobzcalvin with @claude in [#134604](https://github.com/getsentry/sentry/pull/134604)
- Add Team Assignments notification setting, off by default by @hobzcalvin with @claude in [#134592](https://github.com/getsentry/sentry/pull/134592)

#### Service Accounts

- Copy a service account's creation date and public user id to its cell replica by @gricha in [#134930](https://github.com/getsentry/sentry/pull/134930)
- Answer /users/me/ and /users/{id}/ for a service account by @gricha in [#134798](https://github.com/getsentry/sentry/pull/134798)
- Answer whoami for a service account as a user by @gricha in [#134797](https://github.com/getsentry/sentry/pull/134797)

#### Other

- (api) Expose isTest on the organization details response by @Abdkhan14 with @claude in [#134560](https://github.com/getsentry/sentry/pull/134560)
- (attachments) Require attachment scopes on attachment endpoints by @DominikB2014 with @sentry-junior in [#133635](https://github.com/getsentry/sentry/pull/133635)
- (inbound-filters) Add a replay data type to custom filters by @shellmayr in [#134298](https://github.com/getsentry/sentry/pull/134298)
- (logs) Add eps() and epm() rate functions for logs by @JoshuaKGoldberg in [#133595](https://github.com/getsentry/sentry/pull/133595)
- (notebooks) Accept harness conversations as workflow notebook writers by @NicoHinderling in [#135024](https://github.com/getsentry/sentry/pull/135024)
- (repos) Add a cli source for project-repository links by @BYK with @sentry-junior in [#134725](https://github.com/getsentry/sentry/pull/134725)
- (security) Add public self-serve token revocation endpoint by @markatsentry with @getsantry in [#135061](https://github.com/getsentry/sentry/pull/135061)
- (users) Say whether a user object is a person or a service account by @gricha in [#134794](https://github.com/getsentry/sentry/pull/134794)

### Internal Changes 🔧

- (bitbucket) Stop advertising issue linking for Bitbucket Cloud by @giovanni-guidini in [#134472](https://github.com/getsentry/sentry/pull/134472)
- (inbox) Remove the old inboxCompletionStatus setting name by @hobzcalvin with @claude in [#134839](https://github.com/getsentry/sentry/pull/134839)

### Other

- deps(frontend): Bump tsrs to 7.1.0-rc.5 by @scttcper with @codex in [#135137](https://github.com/getsentry/sentry/pull/135137)

## 3.38.0

### Bug Fixes 🐛

- (inbox) Split up 'PR ready' inbox event type into user and team event types by @malwilley in [#134585](https://github.com/getsentry/sentry/pull/134585)

## 3.37.0

### New Features ✨

- (inbox) Add archiving for inbox items by @malwilley in [#134549](https://github.com/getsentry/sentry/pull/134549)

## 3.36.0

### New Features ✨

- (dashboards) Default widget limits instead of requiring them by @DominikB2014 with @sentry-junior in [#134568](https://github.com/getsentry/sentry/pull/134568)

## 3.35.0

### New Features ✨

- (api) Export every token scope from @sentry/api by @BYK with @sentry-junior in [#134632](https://github.com/getsentry/sentry/pull/134632)

## 3.34.0

### New Features ✨

- (attribute-context) Make brief optional by @lzhao-sentry in [#134579](https://github.com/getsentry/sentry/pull/134579)

## 3.33.0

### Bug Fixes 🐛

- (attributes) Add 'is editable' check into context update/delete endpoint by @nikkikapadia in [#134571](https://github.com/getsentry/sentry/pull/134571)

## 3.32.0

### Internal Changes 🔧

- Bump sentry-protos to 0.138.0 by @getsentry-bot with @sentry-release-bot and @sentry-junior in [#134564](https://github.com/getsentry/sentry/pull/134564)

## 3.31.0

### Documentation 📚

- (releases) Document health params on the releases list by @bruno-garcia with @sentry-junior in [#134501](https://github.com/getsentry/sentry/pull/134501)

## 3.30.0

### New Features ✨

- (dashboards) Record dashboard revisions made through the API by @DominikB2014 with @sentry-junior in [#134544](https://github.com/getsentry/sentry/pull/134544)

## 3.29.1

- No documented changes.

## 3.29.0

### New Features ✨

- (dashboards) Record dashboard revisions made through the Sentry MCP by @DominikB2014 with @sentry-junior in [#134515](https://github.com/getsentry/sentry/pull/134515)

## 3.28.0

- No documented changes.

## 3.27.0

- No documented changes.

## 3.26.0

- No documented changes.

## 3.25.0

- No documented changes.

## 3.24.0

- No documented changes.

## 3.23.0

- No documented changes.

## 3.22.0

- No documented changes.

## 3.21.0

- No documented changes.

## 3.20.0

- No documented changes.

## 3.19.0

- No documented changes.

## 3.18.0

- No documented changes.

## 3.17.0

- deps(ui): Upgrade tsrs to 7.1.0-beta.tsrs9 by @scttcper and @claude in [#132606](https://github.com/getsentry/sentry/pull/132606)

## 3.16.0

- No documented changes.

## 3.15.0

- deps(ui): Upgrade Oxlint and Oxfmt by @scttcper and @codex in [#132976](https://github.com/getsentry/sentry/pull/132976)

## 3.14.1

- No documented changes.

## 3.14.0

- No documented changes.

## 3.13.0

- No documented changes.

## 3.12.0

- No documented changes.

## 3.11.0

- No documented changes.

## 3.10.0

- No documented changes.

## 3.9.0

- No documented changes.

## 3.8.0

- No documented changes.

## 3.7.0

- No documented changes.

## 3.6.0

- No documented changes.

## 3.5.0

- No documented changes.

## 3.4.1

### Bug Fixes 🐛

- (api) Add `errors` data source; document `discover` deprecation by @mjq in [#132793](https://github.com/getsentry/sentry/pull/132793)

## 3.4.0

- No documented changes.

## 3.3.0

### New Features ✨

- (api) Carry x-sentry-project-scope as ApiOperation.projectScope by @BYK with @sentry-junior in [#132723](https://github.com/getsentry/sentry/pull/132723)

## 3.2.0

- No documented changes.

## 3.1.0

- No documented changes.

## 3.0.0

### Breaking Changes 🛠

- (api) Move the response cache and retry policy out of @sentry/api/client by @BYK with @sentry-junior in [#132687](https://github.com/getsentry/sentry/pull/132687)

### Internal Changes 🔧

- (api) Read and write Objectstore batches with FormData by @BYK with @sentry-junior in [#131779](https://github.com/getsentry/sentry/pull/131779)
- (frontend) Use tsrs for standalone type checks by @TkDodo in [#131670](https://github.com/getsentry/sentry/pull/131670)

## 2.16.0

- No documented changes.

## 2.15.0

- No documented changes.

## 2.14.2

### Internal Changes 🔧

- (api) Typecheck @sentry/api with TypeScript 7 by @kedarv and @claude in [#131625](https://github.com/getsentry/sentry/pull/131625)

## 2.14.1

### Internal Changes 🔧

- (frontend) Upgrade Oxlint to 1.94.0 by @TkDodo in [#131639](https://github.com/getsentry/sentry/pull/131639)

## 2.14.0

- No documented changes.

## 2.13.0

- No documented changes.

## 2.12.0

- No documented changes.

## 2.11.0

- No documented changes.

## 2.10.1

### Internal Changes 🔧

- (api) Note that matchOperation doesn't support path prefixes by @BYK with @sentry-junior in [#131275](https://github.com/getsentry/sentry/pull/131275)

## 2.10.0

- No documented changes.

## 2.9.0

- No documented changes.

## 2.8.0

### New Features ✨

#### Api

- Make the query-string@7 serializer the default by @BYK with @sentry-junior in [#131247](https://github.com/getsentry/sentry/pull/131247)
- Report renamed projects with getSentryProjectRename by @BYK with @sentry-junior in [#131258](https://github.com/getsentry/sentry/pull/131258)
- Know per-operation error codes and read top-level codes by @BYK with @sentry-junior in [#131362](https://github.com/getsentry/sentry/pull/131362)
- Generate error codes and challenge fields from the spec by @BYK with @sentry-junior in [#131287](https://github.com/getsentry/sentry/pull/131287)
- Let routeCellOperations look up raw requests that name an organization by @BYK with @sentry-junior in [#131245](https://github.com/getsentry/sentry/pull/131245)
- Add getSentryApiErrorDetails for mapping SDK errors by @BYK with @sentry-junior in [#131249](https://github.com/getsentry/sentry/pull/131249)
- Read Sentry's list headers and keep Link targets by @BYK with @sentry-junior in [#131242](https://github.com/getsentry/sentry/pull/131242)

### Bug Fixes 🐛

#### Api

- Send the browser CSRF token only over https from https pages by @BYK with @sentry-junior in [#131274](https://github.com/getsentry/sentry/pull/131274)
- Send the browser CSRF token only to similar origins by @BYK with @sentry-junior in [#131230](https://github.com/getsentry/sentry/pull/131230)

### Documentation 📚

- (api) Say which entries import p-limit and http-cache-semantics by @BYK with @sentry-junior in [#131250](https://github.com/getsentry/sentry/pull/131250)

### Internal Changes 🔧

#### Api

- Build the API spec in the api client job by @BYK with @sentry-junior in [#131270](https://github.com/getsentry/sentry/pull/131270)
- Drop the isRecord guard from SentryApiError body reads by @BYK with @sentry-junior in [#131394](https://github.com/getsentry/sentry/pull/131394)
- Fail when a change drops an export of the latest release by @BYK with @sentry-junior in [#131210](https://github.com/getsentry/sentry/pull/131210)
- Check the packed package on Node.js 22 and Bun by @BYK with @sentry-junior in [#131208](https://github.com/getsentry/sentry/pull/131208)

## 2.7.0

### New Features ✨

- (api) Match a method and concrete path to a catalog operation by @BYK with @sentry-junior in [#131235](https://github.com/getsentry/sentry/pull/131235)

## 2.6.1

### Internal Changes 🔧

- (api) Share trailing-slash trimming between base URL helpers by @BYK with @sentry-junior in [#131206](https://github.com/getsentry/sentry/pull/131206)

## 2.6.0

### New Features ✨

#### Api

- Pass each operation's routing declaration to resolveBaseUrl by @BYK with @sentry-junior in [#131228](https://github.com/getsentry/sentry/pull/131228)
- Add a type-only ApiRoutes map by path and method by @BYK with @sentry-junior in [#131221](https://github.com/getsentry/sentry/pull/131221)
- Add Sentry's routing declarations to the operations catalog by @BYK with @sentry-junior in [#131222](https://github.com/getsentry/sentry/pull/131222)

### Documentation 📚

- (api) Document versioning, upgrades, deprecations and release candidates by @BYK with @sentry-junior in [#131218](https://github.com/getsentry/sentry/pull/131218)

### Internal Changes 🔧

- (api) Typecheck the README examples against the packed package by @BYK with @sentry-junior in [#131217](https://github.com/getsentry/sentry/pull/131217)

## 2.5.3

### Documentation 📚

- (api) Link to Sentry with the URLs the API returns by @BYK with @sentry-junior in [#131219](https://github.com/getsentry/sentry/pull/131219)

## 2.5.2

### Bug Fixes 🐛

- (api) Resolve the root entry's types under NodeNext by @BYK with @sentry-junior in [#131216](https://github.com/getsentry/sentry/pull/131216)

## 2.5.1

### Documentation 📚

- (api) Document the package's Node.js support floor by @BYK with @sentry-junior in [#131205](https://github.com/getsentry/sentry/pull/131205)

## 2.5.0

### New Features ✨

- (api) Move the @sentry/api package into static/packages/api by @BYK with @sentry-junior and @getsantry in [#130472](https://github.com/getsentry/sentry/pull/130472)

## 2.3.1

### Internal Changes

- Remove the Cascade to sentry-docs workflow by @sentry-junior in [#154](https://github.com/getsentry/sentry-api-schema/pull/154)

## 2.3.0

### Schema Updates

- Generated by @leeandher in [99650c98](https://github.com/getsentry/sentry-api-schema/commit/99650c980d8e4ac7a639756a325358257f2ddea2)

## 2.2.0

### Schema Updates

- Generated by @BYK in [5710a54d](https://github.com/getsentry/sentry-api-schema/commit/5710a54d2560cf682f650fd93497ae5300362541)
- Generated by @skaasten in [a2c2741c](https://github.com/getsentry/sentry-api-schema/commit/a2c2741c1598b513c3757e76f6cbb512aa61025b)

## 2.1.0

### New Features

- (api) Export API reference data as @sentry/api/docs by @BYK with @sentry-junior in [#150](https://github.com/getsentry/sentry-api-schema/pull/150)

### Schema Updates

- Generated by @skaasten in [2c01f623](https://github.com/getsentry/sentry-api-schema/commit/2c01f62369fa57abcd08fb95c9c0959d6ac9f814)
- Generated by @BYK in [153706be](https://github.com/getsentry/sentry-api-schema/commit/153706be2e16174c7e6bfce382b0f20feb3bddcf)
- Generated by @BYK in [36d0d115](https://github.com/getsentry/sentry-api-schema/commit/36d0d1159d8b494f5cfbbd56bc18855fd683e9c9)

### Other

- test: Read relative spec paths now that the spec ships them by @BYK with @sentry-junior in [#153](https://github.com/getsentry/sentry-api-schema/pull/153)

## 2.0.1

### Bug Fixes

- (api) Keep per_page stable when listPage walks offset cursors by @BYK with @sentry-junior in [#149](https://github.com/getsentry/sentry-api-schema/pull/149)

## 2.0.0

### Breaking Changes

- (api-client) Read the API base path from the spec's server URL by @BYK with @sentry-junior in [#148](https://github.com/getsentry/sentry-api-schema/pull/148)

## 1.83.0

### New Features

- (api-client) Carry the scopes a 403 insufficient_scope challenge accepts by @BYK with @sentry-junior in [#146](https://github.com/getsentry/sentry-api-schema/pull/146)

## 1.82.0

### Schema Updates

- Generated by @Christinarlong in [95b38cf1](https://github.com/getsentry/sentry-api-schema/commit/95b38cf190bfca73c77a09b2156567ac64daf6a9)

## 1.81.0

### Schema Updates

- Generated by @shayna-ch in [36853aa5](https://github.com/getsentry/sentry-api-schema/commit/36853aa5797564435e9980030d84689df3bb04f5)

## 1.80.0

### Schema Updates

- Generated by @gricha in [9b2c7225](https://github.com/getsentry/sentry-api-schema/commit/9b2c7225088e026a7ff8489cd40fffa8865af3ff)

## 1.79.0

### Schema Updates

- Generated by @NicoHinderling in [ffef2e1c](https://github.com/getsentry/sentry-api-schema/commit/ffef2e1c0fa38b88f06159659f3bac78c0e8586c)

## 1.78.0

### Schema Updates

- Generated by @scttcper in [e9eff808](https://github.com/getsentry/sentry-api-schema/commit/e9eff8081f513db8fe60eeda095d8d7e2c65f1f1)

## 1.77.0

### Schema Updates

- Generated by @scttcper in [6b734c5b](https://github.com/getsentry/sentry-api-schema/commit/6b734c5b1506ae0e9f1d329040811895b9f11421)

## 1.76.0

### Schema Updates

- Generated by @leeandher in [40e0d71b](https://github.com/getsentry/sentry-api-schema/commit/40e0d71b6670004bd966cccbd82a695f03573b4f)

## 1.75.0

### Schema Updates

- Generated by @ericapisani in [c23c1fc5](https://github.com/getsentry/sentry-api-schema/commit/c23c1fc534f6fe779eb5255f26effefc23e442dd)

## 1.74.0

### Schema Updates

- Generated by @nsdeschenes in [d0a2e344](https://github.com/getsentry/sentry-api-schema/commit/d0a2e344495068fe5ea70a1b0d686e42c6631aac)

## 1.73.0

### Schema Updates

- Generated by @shashjar in [cf430bfd](https://github.com/getsentry/sentry-api-schema/commit/cf430bfdb0604804f85785eb827de7e02f1ff70f)

## 1.72.0

### Schema Updates

- Generated by @lobsterkatie in [52de466e](https://github.com/getsentry/sentry-api-schema/commit/52de466ec9c5ec625baf6a4f9ecafa9176071d8f)

## 1.71.0

### Schema Updates

- Generated by @roggenkemper in [51beb3e8](https://github.com/getsentry/sentry-api-schema/commit/51beb3e8a9f7c9eeb6d926dc14695838a30986db)

## 1.70.0

### Schema Updates

- Generated by @JoshuaKGoldberg in [4c9379a2](https://github.com/getsentry/sentry-api-schema/commit/4c9379a29259510debf73d4df341b85455039bbf)

## 1.69.0

### Schema Updates

- Generated by @wedamija in [4431bbf1](https://github.com/getsentry/sentry-api-schema/commit/4431bbf11e84f2f75a0f6b26f7a67c99672220e4)

## 1.68.0

### Schema Updates

- Generated by @wedamija in [b6988bd7](https://github.com/getsentry/sentry-api-schema/commit/b6988bd7e592a8ffe3e512530f7766d47383a250)

## 1.67.0

### Schema Updates

- Generated by @scttcper in [71714be6](https://github.com/getsentry/sentry-api-schema/commit/71714be6d6a5a24de63ebfba1183473a0afd0695)

## 1.66.0

### Schema Updates

- Generated by @joseph-sentry in [821639eb](https://github.com/getsentry/sentry-api-schema/commit/821639ebcc9405f6015476d01e9fbd1aa71fba49)

## 1.65.0

### Schema Updates

- Generated by @JoshuaKGoldberg in [a6c23b39](https://github.com/getsentry/sentry-api-schema/commit/a6c23b3976889b799580081fe0c4540dd1780548)

## 1.64.0

### Schema Updates

- Generated by @shellmayr in [35520634](https://github.com/getsentry/sentry-api-schema/commit/35520634a4ae044bcf4760c003403eccbfd22da0)

## 1.63.0

### Schema Updates

- Generated by @skaasten in [e58a5c0e](https://github.com/getsentry/sentry-api-schema/commit/e58a5c0e99c51b6c68645dd504cec2f14c3a1b5c)

## 1.62.0

### Schema Updates

- Generated by @Zylphrex in [a484918a](https://github.com/getsentry/sentry-api-schema/commit/a484918a719b688e52840d5a6caf80a9c51f892c)

## 1.61.0

### Schema Updates

- Generated by @roggenkemper in [7caf510a](https://github.com/getsentry/sentry-api-schema/commit/7caf510a28998beb9a2ff86bdb0d001bea5d7560)

## 1.60.0

### Schema Updates

- Generated by @evanpurkhiser in [b8560cd4](https://github.com/getsentry/sentry-api-schema/commit/b8560cd45fecb3aa1bdfab28b5d6f5d85db52e2c)

## 1.59.0

### Schema Updates

- Generated by @roggenkemper in [a7c10d43](https://github.com/getsentry/sentry-api-schema/commit/a7c10d43b96ab376e4acfdecf3722dc180044052)

### Internal Changes

- (release) Release only green builds, release stranded commits, and drop failed releases by @BYK with @sentry-junior in [#137](https://github.com/getsentry/sentry-api-schema/pull/137)
- Make the release scripts executable and check script modes in Build by @sentry-junior in [#145](https://github.com/getsentry/sentry-api-schema/pull/145)

## 1.58.0

### Bug Fixes

- (validators) Keep the field description of single-member allOf fields by @BYK with @sentry-junior in [#142](https://github.com/getsentry/sentry-api-schema/pull/142)

## 1.57.0

### Bug Fixes

- (validators) Keep the description of anyOf union fields by @BYK with @sentry-junior in [#141](https://github.com/getsentry/sentry-api-schema/pull/141)

### Schema Updates

- Generated by @cmanallen in [adca1d34](https://github.com/getsentry/sentry-api-schema/commit/adca1d3427256d6657a744f34deb7f8cc0a25ce1)
- Generated by @BYK in [8c3174ab](https://github.com/getsentry/sentry-api-schema/commit/8c3174abf0387702ebdea81aae729823a9906053)
- Generated by @evanpurkhiser in [3272258f](https://github.com/getsentry/sentry-api-schema/commit/3272258f800b322bf6ea3f5291e74286aa47c43c)
- Generated by @BYK in [d600b531](https://github.com/getsentry/sentry-api-schema/commit/d600b531dc786ab01954faf7de740d75a6b7ec08)
- Generated by @DominikB2014 in [f5490709](https://github.com/getsentry/sentry-api-schema/commit/f5490709a746dc74db433909cf0712e43e5f7cb4)
- Generated by @BYK in [1b4894e6](https://github.com/getsentry/sentry-api-schema/commit/1b4894e682385d764b9a7cba954f143848d3e882)
- Generated by @RudraPatel2003 in [47b8f8ca](https://github.com/getsentry/sentry-api-schema/commit/47b8f8ca176d27aa9e3339756c9a788e0afd4406)
- Generated by @cmanallen in [90bb2978](https://github.com/getsentry/sentry-api-schema/commit/90bb2978d5c757916b32fd31d6d66b427bf208e7)

## 1.56.0

### Schema Updates

- Generated by @BYK in [5f3097ea](https://github.com/getsentry/sentry-api-schema/commit/5f3097ea07d429dc38c4bd730749f129fd07a552)

## 1.55.0

### Schema Updates

- Generated by @BYK in [9774a3d7](https://github.com/getsentry/sentry-api-schema/commit/9774a3d7e1bef22bd2ce6e3155af6aee4ec38bd9)

## 1.54.0

### Schema Updates

- Generated by @BYK in [0a3af8d0](https://github.com/getsentry/sentry-api-schema/commit/0a3af8d0583eb3f047fab673974973d9f900a6ac)

## 1.53.1

### Internal Changes

- Track release pipeline failures and stuck releases in an issue by @BYK with @sentry-junior in [#138](https://github.com/getsentry/sentry-api-schema/pull/138)

## 1.53.0

### Schema Updates

- Generated by @obostjancic in [83a2b744](https://github.com/getsentry/sentry-api-schema/commit/83a2b7448d641fecb689131736e218d950220f28)

## 1.52.0

### Bug Fixes

- (build) Unbreak the build for uint64 fields and the bound client type by @BYK with @sentry-junior in [#136](https://github.com/getsentry/sentry-api-schema/pull/136)

### Schema Updates

- Generated by @obostjancic in [82345864](https://github.com/getsentry/sentry-api-schema/commit/82345864eb2b2c7822259cb5eed96a2f9701cb89)
- Generated by @skaasten in [300ddcf4](https://github.com/getsentry/sentry-api-schema/commit/300ddcf44c1cdcabf66d22347c71303fd9ce6d32)
- Generated by @shellmayr in [89d031f4](https://github.com/getsentry/sentry-api-schema/commit/89d031f40cbaa6985e95fc341dee46acc9c2410e)
- Generated by @shellmayr in [ade1fbaf](https://github.com/getsentry/sentry-api-schema/commit/ade1fbafcb7cd8221f062506f1e36b7b21665964)
- Generated by @BYK in [4260bab8](https://github.com/getsentry/sentry-api-schema/commit/4260bab8caf8b9a6c4a66fced029bba158d1f8c8)
- Generated by @BYK in [dc25434f](https://github.com/getsentry/sentry-api-schema/commit/dc25434f3025833ded6f4b848eb6ffb83b0df76c)

## 1.51.0

### Schema Updates

- Generated by @BYK in [4d64abe0](https://github.com/getsentry/sentry-api-schema/commit/4d64abe020d3a366ba7ccd5e884243a6ffc206f2)

## 1.50.0

### Schema Updates

- Generated by @BYK in [7c5afe1c](https://github.com/getsentry/sentry-api-schema/commit/7c5afe1c87ec50a2dc65162caca3f0c80572aae6)

## 1.49.0

### Schema Updates

- Generated by @BYK in [8a11c735](https://github.com/getsentry/sentry-api-schema/commit/8a11c7355615c7e0d1a415a83304e0fd4ce21557)

## 1.48.0

### New Features

- (operations) Expose experimental flag in operation catalog by @BYK with @sentry-junior in [#135](https://github.com/getsentry/sentry-api-schema/pull/135)

## 1.47.0

### Schema Updates

- Generated by @BYK in [855723c9](https://github.com/getsentry/sentry-api-schema/commit/855723c9492b2d9d31e45b0c3e049210ab823430)

## 1.46.0

### Schema Updates

- Generated by @BYK in [87427c81](https://github.com/getsentry/sentry-api-schema/commit/87427c815ff133ae016bac553ac7af8da15ed5f7)
- Generated by @BYK in [9d6b0952](https://github.com/getsentry/sentry-api-schema/commit/9d6b0952ad9fd3e864b48c85f480e5d1caacc898)

## 1.45.0

### Schema Updates

- Generated by @BYK in [26075898](https://github.com/getsentry/sentry-api-schema/commit/26075898f82283703f1c5601a789509f36b938aa)

## 1.44.0

### New Features

- (client) Add an Objectstore client for batched uploads by @sentry-junior in [#133](https://github.com/getsentry/sentry-api-schema/pull/133)

### Bug Fixes

- (test) Add feature_id to autofix response fixtures by @BYK with @sentry-junior in [#134](https://github.com/getsentry/sentry-api-schema/pull/134)

### Schema Updates

- Generated by @azulus in [2f5d19a9](https://github.com/getsentry/sentry-api-schema/commit/2f5d19a9a36e249eded87a9dbb8f80351c77864c)
- Generated by @NicoHinderling in [a47f626d](https://github.com/getsentry/sentry-api-schema/commit/a47f626dabc62850cf6b576a06d382037d6f62b2)

## 1.43.0

### Schema Updates

- Generated by @scttcper in [dba3ee91](https://github.com/getsentry/sentry-api-schema/commit/dba3ee91e61dde4d15d173635f8f49aefd3f3071)

## 1.42.0

### Schema Updates

- Generated by @roggenkemper in [ded50c75](https://github.com/getsentry/sentry-api-schema/commit/ded50c75ef9b2f10bf09cf9b380777f18827404f)

## 1.41.0

### Schema Updates

- Generated by @leeandher in [3350d57f](https://github.com/getsentry/sentry-api-schema/commit/3350d57f677832141106a2f3503c3934b5d468f1)

## 1.40.0

### Schema Updates

- Generated by @obostjancic in [b1a8dc02](https://github.com/getsentry/sentry-api-schema/commit/b1a8dc0246038ac21e0f1b5375d34a02d25b61ac)

## 1.39.0

### Schema Updates

- Generated by @gricha in [901d23e7](https://github.com/getsentry/sentry-api-schema/commit/901d23e73ffc13c066179278f03a1dbd470b2b60)

## 1.38.0

### Schema Updates

- Generated by @cvxluo in [0ed6824f](https://github.com/getsentry/sentry-api-schema/commit/0ed6824fdf806c4a6560d42930d8241145d561c2)

## 1.37.0

### Schema Updates

- Generated by @sentry-fast-revert-bot in [15039dfb](https://github.com/getsentry/sentry-api-schema/commit/15039dfb1b658e7959899ea3e136040acec995a4)

## 1.36.0

### Schema Updates

- Generated by @trevor-e in [948c618e](https://github.com/getsentry/sentry-api-schema/commit/948c618e356376b2adb0a7bee3e55ed2aa3d41bf)

## 1.35.0

### Schema Updates

- Generated by @michelletran-sentry in [d657cb19](https://github.com/getsentry/sentry-api-schema/commit/d657cb19c2703cb9cede4dbffc0f29be574922f8)

## 1.34.0

### Schema Updates

- Generated by @michelletran-sentry in [ff178152](https://github.com/getsentry/sentry-api-schema/commit/ff178152e4445d981f556997249b3118427299b6)

## 1.33.0

### Schema Updates

- Generated by @lobsterkatie in [fc687389](https://github.com/getsentry/sentry-api-schema/commit/fc68738946831bf8dcabfc4b2be5feb7b9e9ffdb)
- Generated by @ArthurKnaus in [b2e215f0](https://github.com/getsentry/sentry-api-schema/commit/b2e215f0c8fa5a240356bd938b75f0dc51cf3f3a)

## 1.32.0

### Schema Updates

- Generated by @BYK in [c865f58c](https://github.com/getsentry/sentry-api-schema/commit/c865f58c5a162865cead0fecb68849a4614df887)
- Generated by @billyvg in [be64d2e7](https://github.com/getsentry/sentry-api-schema/commit/be64d2e7648f183ce6fdb299a3625f4264680a2d)

## 1.31.0

### Schema Updates

- Generated by @BYK in [e2bc506c](https://github.com/getsentry/sentry-api-schema/commit/e2bc506c5231cbce87c0d65a298c75c0e6e0f88e)
- Generated by @roggenkemper in [eac5c638](https://github.com/getsentry/sentry-api-schema/commit/eac5c638a19b08bbc477576f4d95e4ed8ea6fd37)
- Generated by @roggenkemper in [2804f108](https://github.com/getsentry/sentry-api-schema/commit/2804f1088e7c18a6a9b0e0d5d38898616fdc7117)

## 1.30.0

### Schema Updates

- Generated by @roggenkemper in [e4339dac](https://github.com/getsentry/sentry-api-schema/commit/e4339dac1ebe92ebeac47f362485431be8cfb202)

## 1.29.2

### Internal Changes

- Parallelize Hey API and declaration emit, make edit linear by @BYK with @sentry-junior in [#132](https://github.com/getsentry/sentry-api-schema/pull/132)

## 1.29.1

### Internal Changes

- Run the build steps in one process by @BYK with @sentry-junior in [#131](https://github.com/getsentry/sentry-api-schema/pull/131)

## 1.29.0

### New Features

- (client) Pick each request's base URL from its path with resolveBaseUrl by @BYK with @sentry-junior in [#130](https://github.com/getsentry/sentry-api-schema/pull/130)

## 1.28.0

### Schema Updates

- Generated by @BYK in [c5c6806d](https://github.com/getsentry/sentry-api-schema/commit/c5c6806dd61078747f3bc2c5d57a47dc66386f38)

## 1.27.0

### Schema Updates

- Generated by @ArthurKnaus in [e57534be](https://github.com/getsentry/sentry-api-schema/commit/e57534bebf09f97c24aef656c9e54a3fb053fbd0)

## 1.26.0

### New Features

- (client) Pass the request's org scope to CredentialProvider.current by @BYK with @sentry-junior in [#129](https://github.com/getsentry/sentry-api-schema/pull/129)

## 1.25.0

### Schema Updates

- Generated by @evanpurkhiser in [6da3fa04](https://github.com/getsentry/sentry-api-schema/commit/6da3fa04deae9a20d8dd77847ac31e797c631fa0)

## 1.24.0

### Schema Updates

- Generated by @mrduncan in [319eac2f](https://github.com/getsentry/sentry-api-schema/commit/319eac2f4a74e16ae24c8b7d03186747840102cd)
- Generated by @BYK in [2fab5e12](https://github.com/getsentry/sentry-api-schema/commit/2fab5e1215255cdcccda529cfa9c28ff16a5873e)

## 1.23.0

### Schema Updates

- Generated by @BYK in [c14995c8](https://github.com/getsentry/sentry-api-schema/commit/c14995c8872ff052bfe7b1ac8322b93f429cf3fa)
- Generated by @NicoHinderling in [389a2e88](https://github.com/getsentry/sentry-api-schema/commit/389a2e883e38febd991d62df789b1dcf239ae7bf)
- Generated by @trevor-e in [d122d93d](https://github.com/getsentry/sentry-api-schema/commit/d122d93d8ed3efcdcb90ac951a941025a4ce69bb)

## 1.22.0

### Schema Updates

- Generated by @kcons in [6758ec14](https://github.com/getsentry/sentry-api-schema/commit/6758ec1461316419469aa47156e64d1aa1ec6989)
- Generated by @NicoHinderling in [4a0244a7](https://github.com/getsentry/sentry-api-schema/commit/4a0244a7c0ff3d33e0571e7f62bc5b549c6f2d42)

## 1.21.0

### Schema Updates

- Generated by @BYK in [ef037dd4](https://github.com/getsentry/sentry-api-schema/commit/ef037dd4149e8fd0671d3e5c83aed26326173bc5)

## 1.20.0

### Schema Updates

- Generated by @saponifi3d in [b41af6fa](https://github.com/getsentry/sentry-api-schema/commit/b41af6fad9b0121f48d329d0e107409272326ae8)

## 1.19.0

### New Features

- (validators) Attach OpenAPI descriptions to Valibot and Zod schemas by @BYK with @sentry-junior in [#128](https://github.com/getsentry/sentry-api-schema/pull/128)

## 1.18.0

### Schema Updates

- Generated by @BYK in [6a40d9ee](https://github.com/getsentry/sentry-api-schema/commit/6a40d9ee96640a5aa86fb6f0360f53e3df49919a)

## 1.17.0

### Schema Updates

- Generated by @gricha in [2bb64705](https://github.com/getsentry/sentry-api-schema/commit/2bb6470575d3ae5587f4f5686077bb16a0fa33df)
- Generated by @NicoHinderling in [af48366f](https://github.com/getsentry/sentry-api-schema/commit/af48366f3daf8c361ecc5863e22d6ca955c7dc3d)

## 1.16.0

### Schema Updates

- Generated by @shashjar in [9f1510c2](https://github.com/getsentry/sentry-api-schema/commit/9f1510c20155e866cf9f7bbd746711c6e6f972dc)
- Generated by @skaasten in [931d09ab](https://github.com/getsentry/sentry-api-schema/commit/931d09ab35638e8089970d4a89bc3f134aadc3bc)

## 1.15.0

### Schema Updates

- Generated by @alexsohn1126 in [46027c00](https://github.com/getsentry/sentry-api-schema/commit/46027c006b5d5d235b5e8999b06b459bd5706f7e)

## 1.14.0

### Schema Updates

- Generated by @strongs in [21229096](https://github.com/getsentry/sentry-api-schema/commit/21229096a407018442afa18758b6ce87b60e4288)
- Generated by @DominikB2014 in [321d0651](https://github.com/getsentry/sentry-api-schema/commit/321d06519aa3ba57cdeda5bf0ac36b42bd835e73)

## 1.13.0

### Schema Updates

- Generated by @geoffg-sentry in [ce7473db](https://github.com/getsentry/sentry-api-schema/commit/ce7473dbefa52655222c833f7aeec03b90044f5e)
- Generated by @cvxluo in [f515e04a](https://github.com/getsentry/sentry-api-schema/commit/f515e04aeaea554a759ce97a0e39b585fd33ff01)

## 1.12.0

### Schema Updates

- Generated by @giovanni-guidini in [bfc632ce](https://github.com/getsentry/sentry-api-schema/commit/bfc632ce393e0eaf2c7a01c8dc9378e1b916e04f)

## 1.11.0

### Schema Updates

- Generated by @TkDodo in [4cdc41f5](https://github.com/getsentry/sentry-api-schema/commit/4cdc41f5ca905559ef83e16418b1d515ed04c709)

## 1.10.0

### Schema Updates

- Generated by @wedamija in [2282d26e](https://github.com/getsentry/sentry-api-schema/commit/2282d26edf55ba953da04c306e5a23a10b5bee0e)

## 1.9.0

### Schema Updates

- Generated by @wedamija in [47cdb3db](https://github.com/getsentry/sentry-api-schema/commit/47cdb3db7367c43798e924f88bdc05805726ad2c)

## 1.8.0

### Schema Updates

- Generated by @wmak in [332aad15](https://github.com/getsentry/sentry-api-schema/commit/332aad153763e521722dda9db1132d88c7352aac)

## 1.7.0

### Schema Updates

- Generated by @wedamija in [707ffc9c](https://github.com/getsentry/sentry-api-schema/commit/707ffc9ceee6aee24ac28097c3539a6e55c0b597)

## 1.6.0

### Schema Updates

- Generated by @NicoHinderling in [7cc7407a](https://github.com/getsentry/sentry-api-schema/commit/7cc7407ab015c311c17564f31d9800234a99a715)

## 1.5.0

### Schema Updates

- Generated by @NicoHinderling in [cc8657df](https://github.com/getsentry/sentry-api-schema/commit/cc8657df634148c3cbbc3a9dddbfe8f306def467)
- Generated by @gricha in [e34bd0b4](https://github.com/getsentry/sentry-api-schema/commit/e34bd0b45f93be12900aea3511d1a44c6d191c47)

## 1.4.0

### Schema Updates

- Generated by @leeandher in [39b27582](https://github.com/getsentry/sentry-api-schema/commit/39b27582017e8c92a50333c11fa0bcdbde7a2f3f)
- Generated by @adrianviquez in [854f0473](https://github.com/getsentry/sentry-api-schema/commit/854f04735d8ad7ed46711956d6951341aa5af6d1)

## 1.3.0

### Schema Updates

- Generated by @gricha in [9a960a5a](https://github.com/getsentry/sentry-api-schema/commit/9a960a5ace6d877e0d0490c4d654902a94940b79)

## 1.2.0

### Schema Updates

- Generated by @cvxluo in [f0f2e3ba](https://github.com/getsentry/sentry-api-schema/commit/f0f2e3ba6d013c6ba72c634b4fe09a17dca40e62)

## 1.1.0

### Schema Updates

- Generated by @chromy in [4df5ccb2](https://github.com/getsentry/sentry-api-schema/commit/4df5ccb2bd540eb2d5223a5b2574188322736f05)

## 1.0.1

### Internal Changes

- Move the build and tests from Bun to pnpm and Node.js by @BYK, @MathurAditya724 and @codex with @sentry-junior in [#126](https://github.com/getsentry/sentry-api-schema/pull/126)

## 1.0.0

### Breaking Changes

- (zod) Generate Zod 4 schemas by @BYK with @sentry-junior in [#127](https://github.com/getsentry/sentry-api-schema/pull/127)

## 0.446.0

### New Features

- (client) Move the shared API client from toolkit into @sentry/api by @BYK with @sentry-junior in [#122](https://github.com/getsentry/sentry-api-schema/pull/122)

## 0.445.0

### Bug Fixes

- (build) Keep bounded int64 integers as numbers by @BYK with @sentry-junior in [#123](https://github.com/getsentry/sentry-api-schema/pull/123)
- (deps) Patch OpenAPI generator and YAML vulnerabilities by @MathurAditya724 and @codex in [#124](https://github.com/getsentry/sentry-api-schema/pull/124)

### Schema Updates

- Generated by @trevor-e in [5c9cdf40](https://github.com/getsentry/sentry-api-schema/commit/5c9cdf40f229a0705804f5631adc18fc74e9b16d)
- Generated by @NicoHinderling in [e748eed2](https://github.com/getsentry/sentry-api-schema/commit/e748eed226396a76541a08efe8d22cfea58bed65)
- Generated by @azulus in [79cd50b3](https://github.com/getsentry/sentry-api-schema/commit/79cd50b3705243942985f5c2879893e0a8ca4dba)
- Generated by @azulus in [2cf7aec3](https://github.com/getsentry/sentry-api-schema/commit/2cf7aec3e9187d39bf1b51b7b7e7c7a2ed4fc891)
- Generated by @azulus in [df30eafa](https://github.com/getsentry/sentry-api-schema/commit/df30eafa7847eb086a59e79e4c49bdcad745303f)

### Internal Changes

- (release) Bump craft to 3.9.0 and update config by @BYK with @sentry-junior in [#121](https://github.com/getsentry/sentry-api-schema/pull/121)

## 0.444.0

### Schema Updates

- Generated by @edwardgou-sentry in [bc1391cf](https://github.com/getsentry/sentry-api-schema/commit/bc1391cf2cbd84f1971166ae42cb7aa148176a7e)

## 0.443.0

### Schema Updates

- Generated by @cvxluo in [b8cee4a2](https://github.com/getsentry/sentry-api-schema/commit/b8cee4a2531b6a1316b247145f78d613a3730da3)

## 0.442.0

### Schema Updates

- Generated by @vaind in [a66bc538](https://github.com/getsentry/sentry-api-schema/commit/a66bc538dd9a8a3a118ff8cee8442f3d7a094eaa)

## 0.441.0

### Schema Updates

- Generated by @joseph-sentry in [b4a0e7b3](https://github.com/getsentry/sentry-api-schema/commit/b4a0e7b3444962882029b0ef8d05c6e1946ce90e)

## 0.440.0

### Schema Updates

- Generated by @joshuarli in [d4c11a55](https://github.com/getsentry/sentry-api-schema/commit/d4c11a55da428927f4b0eecd34353afd1a821766)

## 0.439.0

### Schema Updates

- Generated by @elramen in [83e689cf](https://github.com/getsentry/sentry-api-schema/commit/83e689cf8bd3af96f1d8dd222cae4f8cd929c15e)
- Generated by @obostjancic in [b783f73d](https://github.com/getsentry/sentry-api-schema/commit/b783f73dbc061b60060afaa0903f15c8d3c85dc4)

## 0.438.0

### Schema Updates

- Generated by @giovanni-guidini in [fce6b923](https://github.com/getsentry/sentry-api-schema/commit/fce6b923baeb6624244c7d8c75bdf10644867603)

## 0.437.0

### Schema Updates

- Generated by @cvxluo in [9ac6ef1b](https://github.com/getsentry/sentry-api-schema/commit/9ac6ef1bb190b159a549c8d27e13331e86475158)
- Generated by @BYK in [86c291bd](https://github.com/getsentry/sentry-api-schema/commit/86c291bdcfab04cab64a303899d7a39e6ff1831c)

## 0.436.0

### Schema Updates

- Generated by @BYK in [fee6e6f5](https://github.com/getsentry/sentry-api-schema/commit/fee6e6f53952c2c43da789d865d2eee5dd46d4d6)

## 0.435.0

### New Features

- (build) Make validator schemas and the default client tree-shakeable by @BYK with @sentry-junior in [#120](https://github.com/getsentry/sentry-api-schema/pull/120)

## 0.434.0

### Schema Updates

- Generated by @srest2021 in [0274919a](https://github.com/getsentry/sentry-api-schema/commit/0274919ac0b60dcf03af48b6aa758b587b7ba42e)

## 0.433.0

### Schema Updates

- Generated by @akhilp117 in [465bfa03](https://github.com/getsentry/sentry-api-schema/commit/465bfa03f4317738efb6ec058c9dca55fe9cef9e)

## 0.432.0

### Schema Updates

- Generated by @shashjar in [761f1e25](https://github.com/getsentry/sentry-api-schema/commit/761f1e258faf7a156744efe9a68715f94290d679)

## 0.431.0

### Schema Updates

- Generated by @gricha in [91736c49](https://github.com/getsentry/sentry-api-schema/commit/91736c498baad3c472a13ad8d72433d2b8a88997)

## 0.430.0

### Schema Updates

- Generated by @aliu39 in [5aa2eeb6](https://github.com/getsentry/sentry-api-schema/commit/5aa2eeb682cc052a4407a0ca8d48de9c1c00e847)

## 0.429.0

### Schema Updates

- Generated by @skaasten in [66a476a7](https://github.com/getsentry/sentry-api-schema/commit/66a476a79bc706c2af39b9509af888bda42eb1d9)

### Other

- test(pagination): cover offsets across short pages by @betegon in [#118](https://github.com/getsentry/sentry-api-schema/pull/118)

## 0.428.0

### New Features

- (client) Expose shared request preparation by @betegon in [#117](https://github.com/getsentry/sentry-api-schema/pull/117)

## 0.427.0

### Schema Updates

- Generated by @cmanallen in [b26b2fcc](https://github.com/getsentry/sentry-api-schema/commit/b26b2fcc6aeaa7c15ddd9fa9a54d089f3ab86e52)

## 0.426.0

### Schema Updates

- Generated by @vaind in [20b46329](https://github.com/getsentry/sentry-api-schema/commit/20b463298ddd57987326af16f52efcb97971a564)

## 0.425.0

### New Features

- (pagination) Resume partially consumed pages by @betegon in [#116](https://github.com/getsentry/sentry-api-schema/pull/116)

## 0.424.0

### New Features

- Export build-time API source analysis by @betegon in [#115](https://github.com/getsentry/sentry-api-schema/pull/115)

## 0.423.0

### New Features

- (sdk) Default collapse=adjacentEvents on getProjectEvent by @BYK with @sentry-junior in [#113](https://github.com/getsentry/sentry-api-schema/pull/113)

## 0.422.0

### Schema Updates

- Generated by @BYK in [0e210e04](https://github.com/getsentry/sentry-api-schema/commit/0e210e047d50b9019ef904aefaa6d8af65d81230)

## 0.421.0

### Schema Updates

- Generated by @wedamija in [c660f5a9](https://github.com/getsentry/sentry-api-schema/commit/c660f5a94612cac5f8b4c6402b20c2b320913982)

## 0.420.0

### New Features

- (client) Skip adjacent-event lookups by default in getOrganizationIssueEvent by @BYK with @sentry-junior in [#112](https://github.com/getsentry/sentry-api-schema/pull/112)

## 0.419.0

### Schema Updates

- Generated by @BYK in [706e9c62](https://github.com/getsentry/sentry-api-schema/commit/706e9c6272b1b68a35d0c4ca86cf0b33e81582b5)

## 0.418.0

### Schema Updates

- Generated by @BYK in [64186e7d](https://github.com/getsentry/sentry-api-schema/commit/64186e7d7496254a73e247e38a59969962f92768)

## 0.417.0

### Schema Updates

- Generated by @trevor-e in [27c9db10](https://github.com/getsentry/sentry-api-schema/commit/27c9db10d51ce98c2e8fc8a4f765a485264e6926)

## 0.416.0

### Schema Updates

- Generated by @nsdeschenes in [c97b5635](https://github.com/getsentry/sentry-api-schema/commit/c97b5635f2ce85e04ad086ffe663aa11863413a8)

## 0.415.0

### Schema Updates

- Generated by @mujacica in [2af850c3](https://github.com/getsentry/sentry-api-schema/commit/2af850c334a6d82597c3423e3f7d65ca483ea4b0)

## 0.414.0

### New Features

- (operations) Expose idempotent flag in the operation catalog by @BYK with @sentry-junior in [#111](https://github.com/getsentry/sentry-api-schema/pull/111)

## 0.413.0

### Schema Updates

- Generated by @adrianviquez in [9f048abe](https://github.com/getsentry/sentry-api-schema/commit/9f048abeb531ed4bfa183fca51d9357f5854e035)

## 0.412.0

### New Features

- Export a generated operation catalog by @betegon in [#110](https://github.com/getsentry/sentry-api-schema/pull/110)

## 0.411.0

### Schema Updates

- Generated by @wedamija in [541e7d20](https://github.com/getsentry/sentry-api-schema/commit/541e7d20352a9504ccb77bd0c3b67d752d54c65d)

## 0.410.0

### Schema Updates

- Generated by @wedamija in [fe8bd6fa](https://github.com/getsentry/sentry-api-schema/commit/fe8bd6fa8b6c90500c7c05645712ed8ac8147764)

## 0.409.0

### Schema Updates

- Generated by @aliu39 in [5bd01cda](https://github.com/getsentry/sentry-api-schema/commit/5bd01cda8803f0e52c485a9701df3d3911ae3f06)

## 0.408.0

### Schema Updates

- Generated by @Starrao123 in [d12e7e78](https://github.com/getsentry/sentry-api-schema/commit/d12e7e7887237731bfe71ad984d78a8f2f3a999f)

## 0.407.0

### Schema Updates

- Generated by @jaydgoss in [5c02c32a](https://github.com/getsentry/sentry-api-schema/commit/5c02c32afe2dc2ebeba78fa35757c407e50cc8d9)

## 0.406.0

### Schema Updates

- Generated by @scttcper in [28cded78](https://github.com/getsentry/sentry-api-schema/commit/28cded7840695945b618cb101ed66b045794fd58)

## 0.405.0

### Schema Updates

- Generated by @DominikB2014 in [0c5dd3da](https://github.com/getsentry/sentry-api-schema/commit/0c5dd3da44961b0883238bff4f7e0b677456d4e3)

## 0.404.0

### Schema Updates

- Generated by @wedamija in [46e6baad](https://github.com/getsentry/sentry-api-schema/commit/46e6baadd8772585cfb46fb768411f22a48e1f8d)

## 0.403.0

### Schema Updates

- Generated by @manessaraj in [1aaa7af8](https://github.com/getsentry/sentry-api-schema/commit/1aaa7af8f05419397cc1b2a41c107d07be51635e)

## 0.402.0

### Schema Updates

- Generated by @scttcper in [45d2f893](https://github.com/getsentry/sentry-api-schema/commit/45d2f893373ec2a3e9827ffe1c3999b1504dd343)

## 0.401.0

### Schema Updates

- Generated by @gricha in [7b9f8d9b](https://github.com/getsentry/sentry-api-schema/commit/7b9f8d9b1afe3ea6fbf4f5a5634025bdc53af239)

## 0.400.0

### Schema Updates

- Generated by @BYK in [0430d19e](https://github.com/getsentry/sentry-api-schema/commit/0430d19ec98616044d45ed5cb7edec2ae5f87d70)

## 0.399.0

### New Features

- Name enum query parameter types by @sentry-junior in [#108](https://github.com/getsentry/sentry-api-schema/pull/108)

## 0.398.0

### Schema Updates

- Generated by @coolguyzone in [285756dc](https://github.com/getsentry/sentry-api-schema/commit/285756dcddebca520037d72e1db9754c8c2e3c75)

## 0.397.0

### Schema Updates

- Generated by @DominikB2014 in [d0e86507](https://github.com/getsentry/sentry-api-schema/commit/d0e865074472ed1f8bc29196ae9914d26fa6014a)

## 0.396.0

### Schema Updates

- Generated by @DominikB2014 in [b2442fb4](https://github.com/getsentry/sentry-api-schema/commit/b2442fb4dafa39342989e82d2eee9c0074c26c1b)

## 0.395.0

### Schema Updates

- Generated by @skaasten in [9bffb4bf](https://github.com/getsentry/sentry-api-schema/commit/9bffb4bffac6fc57af176321a55c71d0841306c0)

## 0.394.0

### Schema Updates

- Generated by @DominikB2014 in [2def58c9](https://github.com/getsentry/sentry-api-schema/commit/2def58c910e17025f211de5ff377254ba285fecc)

## 0.393.0

### Schema Updates

- Generated by @nsdeschenes in [3675f898](https://github.com/getsentry/sentry-api-schema/commit/3675f898b11e56904bdc4138574fc36e5c13537b)

## 0.392.0

### Schema Updates

- Generated by @shellmayr in [c94cc7c6](https://github.com/getsentry/sentry-api-schema/commit/c94cc7c6117fd8567d68b00c3a17dc1563eeafd6)

## 0.391.0

### Schema Updates

- Generated by @cmanallen in [789d8d03](https://github.com/getsentry/sentry-api-schema/commit/789d8d0317a6464d6ba840e3b8c37c8fb0a05fbb)

## 0.390.0

### Schema Updates

- Generated by @mjq in [c2a832ce](https://github.com/getsentry/sentry-api-schema/commit/c2a832ced5c983eacd0ff409a6a462a69e206c0d)

## 0.389.0

### Schema Updates

- Generated by @DominikB2014 in [67fda936](https://github.com/getsentry/sentry-api-schema/commit/67fda9365b468c07ce43735ceae230dd99d59d78)

## 0.388.0

### Schema Updates

- Generated by @wedamija in [1f67a23b](https://github.com/getsentry/sentry-api-schema/commit/1f67a23bb90f0e17e8146b81fbf52c154a7dacfd)

## 0.387.0

### Schema Updates

- Generated by @oioki in [e07d44d7](https://github.com/getsentry/sentry-api-schema/commit/e07d44d785fdcc66eb325b422a9d55025cd654da)

## 0.386.0

### Schema Updates

- Generated by @k-fish in [f8158928](https://github.com/getsentry/sentry-api-schema/commit/f8158928da3b15d878440bf46a2bb62ee34c5b06)

## 0.385.0

### Schema Updates

- Generated by @gggritso in [969e159e](https://github.com/getsentry/sentry-api-schema/commit/969e159ee8ff0111f82d155cbd60aa2f4b1d6d99)
- Generated by @cmanallen in [3a22f564](https://github.com/getsentry/sentry-api-schema/commit/3a22f5643a3675f0911f4abc3187ce861c8e598f)

## 0.384.0

### Schema Updates

- Generated by @shellmayr in [969b8a53](https://github.com/getsentry/sentry-api-schema/commit/969b8a538f1d457e0b3fc5bf38e9dbecbcabb34f)

## 0.383.0

### Schema Updates

- Generated by @vaind in [4973d6c8](https://github.com/getsentry/sentry-api-schema/commit/4973d6c8945e0c382fe29c7bfde66a86612880b5)

## 0.382.0

### Schema Updates

- Generated by @betegon in [42234aff](https://github.com/getsentry/sentry-api-schema/commit/42234affe676ae4062f14373b1bae37efc0742ca)

## 0.381.0

### Schema Updates

- Generated by @giovanni-guidini in [2da92393](https://github.com/getsentry/sentry-api-schema/commit/2da92393a8df8d787586395181346cd56b59a84b)

## 0.380.0

### Schema Updates

- Generated by @shellmayr in [8f61c4a4](https://github.com/getsentry/sentry-api-schema/commit/8f61c4a4135238b9bb1eba94780f7c8beeb8e6e9)

## 0.379.0

### Schema Updates

- Generated by @giovanni-guidini in [f45d69fe](https://github.com/getsentry/sentry-api-schema/commit/f45d69fef3d4e16a9fcd9b53385629596425ce63)

## 0.378.0

### Schema Updates

- Generated by @cmanallen in [51baedb1](https://github.com/getsentry/sentry-api-schema/commit/51baedb1eb329f5dcac74e8d6bd8e81283788b99)

## 0.377.0

### Schema Updates

- Generated by @cmanallen in [c7d6eef6](https://github.com/getsentry/sentry-api-schema/commit/c7d6eef63fc8e86a4b0d5d89c70936b8ace49501)

## 0.376.0

### Schema Updates

- Generated by @cmanallen in [277e2b11](https://github.com/getsentry/sentry-api-schema/commit/277e2b1129ac7b38d92c94c030adb42680ea1f1a)

## 0.375.0

### Schema Updates

- Generated by @JoshuaKGoldberg in [82d40817](https://github.com/getsentry/sentry-api-schema/commit/82d40817d1b7cf04851dc7bdc6d26cca862503fe)

## 0.374.0

### Schema Updates

- Generated by @cmanallen in [9697fe8e](https://github.com/getsentry/sentry-api-schema/commit/9697fe8e47db0be556069ad3c6dd9a8195d1db4a)

## 0.373.0

### Schema Updates

- Generated by @skaasten in [e8dba7a5](https://github.com/getsentry/sentry-api-schema/commit/e8dba7a51eb02705ffc062baf3f581856f6c684e)

## 0.372.0

### Schema Updates

- Generated by @joshuarli in [e2dc40b3](https://github.com/getsentry/sentry-api-schema/commit/e2dc40b3e8e5eaee4f9e078cc22370ffb01440d7)

## 0.371.0

### Schema Updates

- Generated by @DominikB2014 in [8de28f6d](https://github.com/getsentry/sentry-api-schema/commit/8de28f6d9e7b4b3817a6a40dd8f8a8ade069985e)

## 0.370.0

### Schema Updates

- Generated by @gggritso in [2c407fef](https://github.com/getsentry/sentry-api-schema/commit/2c407fefa6705280708b43fb97295bd40d707683)

## 0.369.0

### Schema Updates

- Generated by @sebastianv1 in [dc40ad2b](https://github.com/getsentry/sentry-api-schema/commit/dc40ad2bc9614559b8fb78005c89ffe333a36e79)

## 0.368.0

### Schema Updates

- Generated by @trevor-e in [f56baf12](https://github.com/getsentry/sentry-api-schema/commit/f56baf126283e34ad030980cdfe86b4872667459)

## 0.367.0

### Schema Updates

- Generated by @cmanallen in [3cdad034](https://github.com/getsentry/sentry-api-schema/commit/3cdad0342a56d71baff4742c39b83a22c76f9fbd)

## 0.366.0

### Schema Updates

- Generated by @obostjancic in [1ef2ab27](https://github.com/getsentry/sentry-api-schema/commit/1ef2ab2770f6c455aec8462cf284008426679e42)

## 0.365.0

### Schema Updates

- Generated by @obostjancic in [c8e163b2](https://github.com/getsentry/sentry-api-schema/commit/c8e163b204d82a42cb46e9f1c989e39608727b55)
- Generated by @wedamija in [527d8368](https://github.com/getsentry/sentry-api-schema/commit/527d83685db0907ac445b7d897428fb0727f55ab)

## 0.364.0

### Schema Updates

- Generated by @evanpurkhiser in [0dbafd12](https://github.com/getsentry/sentry-api-schema/commit/0dbafd121ac45ce83e29d94f555c078d99d06d20)

## 0.363.0

### Schema Updates

- Generated by @adrianviquez in [2adfc005](https://github.com/getsentry/sentry-api-schema/commit/2adfc005422a24d0feffa6afb1e03f691489f07f)

## 0.362.0

### Schema Updates

- Generated by @gricha in [7c51e556](https://github.com/getsentry/sentry-api-schema/commit/7c51e556571ea1034763ddaa89b982af3365cb71)

## 0.361.0

### Schema Updates

- Generated by @gricha in [1f096498](https://github.com/getsentry/sentry-api-schema/commit/1f0964985355bf5340a2a4d6c795b4584a1509ed)

## 0.360.3

### Internal Changes

- (release) Skip release bot merge commits by @MathurAditya724 in [#107](https://github.com/getsentry/sentry-api-schema/pull/107)

## 0.360.2

### Bug Fixes

- (release) Default merge target to main by @MathurAditya724 in [#106](https://github.com/getsentry/sentry-api-schema/pull/106)

## 0.360.1

### Internal Changes

- Add CODEOWNERS for repo ownership by @sentry-junior in [#88](https://github.com/getsentry/sentry-api-schema/pull/88)

## 0.360.0

### Schema Updates

- Generated by @kcons in [7e86985c](https://github.com/getsentry/sentry-api-schema/commit/7e86985c1c8a57d0df5133411160e145eabf16b5)

## 0.359.0

### Schema Updates

- Generated by @giovanni-guidini in [c1046d1c](https://github.com/getsentry/sentry-api-schema/commit/c1046d1c5329681c7c5edffb45ce4d950f0637c6)

## 0.358.0

### Schema Updates

- Generated by @Christinarlong in [74806daa](https://github.com/getsentry/sentry-api-schema/commit/74806daa80c3e058955026e5429f852f3ec75a11)

## 0.357.0

### Schema Updates

- Generated by @leeandher in [b03c02fb](https://github.com/getsentry/sentry-api-schema/commit/b03c02fb88d72c28e3b0a35fa8c08831a17588bf)

## 0.356.0

### New Features

- Report pagination limits and resize safe requests by @betegon in [#101](https://github.com/getsentry/sentry-api-schema/pull/101)

### Bug Fixes

- Preserve cancellation before SDK fetch dispatch by @betegon in [#105](https://github.com/getsentry/sentry-api-schema/pull/105)
- Stabilize SDK response and error contracts by @betegon in [#104](https://github.com/getsentry/sentry-api-schema/pull/104)

### Schema Updates

- Generated by @leeandher in [8da67f72](https://github.com/getsentry/sentry-api-schema/commit/8da67f72d9feb559cbc1265f2ee30cbdadc651f0)
- Generated by @lzhao-sentry in [1ef7f21a](https://github.com/getsentry/sentry-api-schema/commit/1ef7f21a0501fae9490d69e3ae29f0d5acbfb61c)
- Generated by @wedamija in [b342621e](https://github.com/getsentry/sentry-api-schema/commit/b342621e5125399429df4b22093675fd3259add9)
- Generated by @DominikB2014 in [bce6c855](https://github.com/getsentry/sentry-api-schema/commit/bce6c855e6d13723eb72a8f036fc5734cd7ceaa6)
- Generated by @vgrozdanic in [e8ec23b4](https://github.com/getsentry/sentry-api-schema/commit/e8ec23b4c9601dea2d51205983ec1d7b89550b85)
- Generated by @Starrao123 in [5bda6efe](https://github.com/getsentry/sentry-api-schema/commit/5bda6efe4604a24652d8358e2c8c646c00e208a3)
- Generated by @cmanallen in [bef19464](https://github.com/getsentry/sentry-api-schema/commit/bef19464ae751043146e6641757ed90b26201802)
- Generated by @manessaraj in [772198ae](https://github.com/getsentry/sentry-api-schema/commit/772198ae3c4aff362bdab0e0c209683b9f830c92)
- Generated by @manessaraj in [99caeab3](https://github.com/getsentry/sentry-api-schema/commit/99caeab3605e5bb91ff19dfea89e6bb5bf0033c2)
- Generated by @srest2021 in [be372128](https://github.com/getsentry/sentry-api-schema/commit/be372128abf013698a64d97a88c78f0eb4f4e4cf)
- Generated by @DominikB2014 in [6cddbd97](https://github.com/getsentry/sentry-api-schema/commit/6cddbd9721600d181331c7ed718b93d39f81e732)
- Generated by @vgrozdanic in [ac530307](https://github.com/getsentry/sentry-api-schema/commit/ac530307a8c059cb6b9cc5d94d366d71fd9f6641)
- Generated by @DominikB2014 in [377fc3e1](https://github.com/getsentry/sentry-api-schema/commit/377fc3e171804d7c7e1991c4342bdb4eb7f8a2ba)
- Generated by @Abdkhan14 in [8753a857](https://github.com/getsentry/sentry-api-schema/commit/8753a8579dfb60bbe00e1a9d9082ea34df7bd0c9)
- Generated by @kcons in [f73faaac](https://github.com/getsentry/sentry-api-schema/commit/f73faaacbc503c932c477dcf74e78c5e12ec5836)
- Generated by @JoshuaKGoldberg in [c86df12d](https://github.com/getsentry/sentry-api-schema/commit/c86df12da834aa23aadf1b17a4833ab309bf4200)
- Generated by @vgrozdanic in [db7a2583](https://github.com/getsentry/sentry-api-schema/commit/db7a25833324c7a3639fe04b4063a7703ab3ee50)
- Generated by @aliu39 in [7644b769](https://github.com/getsentry/sentry-api-schema/commit/7644b769d158f83bc0079e77566bf6247f1c6c0c)
- Generated by @scttcper in [80b62b7f](https://github.com/getsentry/sentry-api-schema/commit/80b62b7f8dd02da4347f716580659b329ced23ab)
- Generated by @DominikB2014 in [4bc5d301](https://github.com/getsentry/sentry-api-schema/commit/4bc5d301f33d3cbe64abf4fc0d72f3ff4435bb4a)
- Generated by @edwardgou-sentry in [3099d249](https://github.com/getsentry/sentry-api-schema/commit/3099d249c6ecfe7d51d3308d78902de00e84247b)
- Generated by @gggritso in [d12bf35d](https://github.com/getsentry/sentry-api-schema/commit/d12bf35d26e7e3fe9eacf3a04a034ee1535d693c)
- Generated by @manessaraj in [3f13c2e8](https://github.com/getsentry/sentry-api-schema/commit/3f13c2e80be994064f35460a424ecf01e44dd202)
- Generated by @lzhao-sentry in [2cb441c4](https://github.com/getsentry/sentry-api-schema/commit/2cb441c4511d32661687b8a566da647a3c1c0deb)
- Generated by @vgrozdanic in [81eaffc5](https://github.com/getsentry/sentry-api-schema/commit/81eaffc54caf1bdf1990b72d013c97c1e8058988)
- Generated by @obostjancic in [8302a930](https://github.com/getsentry/sentry-api-schema/commit/8302a93056158643f01755e60dda6638905483d3)
- Generated by @shellmayr in [35974eba](https://github.com/getsentry/sentry-api-schema/commit/35974ebad9d43eaed78cebda0db11545ca4992c6)
- Generated by @manessaraj in [a1824c25](https://github.com/getsentry/sentry-api-schema/commit/a1824c257dc164ac2d830e6fcef5410e34a1b8d2)
- Generated by @JoshuaKGoldberg in [096cbc78](https://github.com/getsentry/sentry-api-schema/commit/096cbc7896b72cc523fb422f327aae973ab0b5c4)
- Generated by @kcons in [315d75c2](https://github.com/getsentry/sentry-api-schema/commit/315d75c2793e9aacf34d6685cd6dac8e083d83b5)
- Generated by @elramen in [039965a8](https://github.com/getsentry/sentry-api-schema/commit/039965a844f9bbd7f90bca18fbd4f1e7ca8c64ea)
- Generated by @wedamija in [658c82e5](https://github.com/getsentry/sentry-api-schema/commit/658c82e501665b9a1977a0136ece4040d73efcd9)
- Generated by @chromy in [0a3f51ed](https://github.com/getsentry/sentry-api-schema/commit/0a3f51ed3397530cdbb2de8d03f15625d0748bde)
- Generated by @michelletran-sentry in [226d4470](https://github.com/getsentry/sentry-api-schema/commit/226d4470bf70f5617eb1b4f8f4852a98e2dba97b)
- Generated by @shayna-ch in [42a3fbd5](https://github.com/getsentry/sentry-api-schema/commit/42a3fbd5b586bb5e7ebf44fad72b54b9bea0241f)
- Generated by @vgrozdanic in [93f6e8a0](https://github.com/getsentry/sentry-api-schema/commit/93f6e8a0bf70a8832f87cdc50ab8148713b739a5)
- Generated by @shellmayr in [04a8a210](https://github.com/getsentry/sentry-api-schema/commit/04a8a21082ecbb1aa332004cbf524b5bd8aa9783)
- Generated by @wedamija in [5872d636](https://github.com/getsentry/sentry-api-schema/commit/5872d636010f585d69bc984430ab251b53169f7f)

## 0.354.0

### Schema Updates

- Generated by @wedamija in [9a694814](https://github.com/getsentry/sentry-api-schema/commit/9a6948146a4f87cb5992f93f6923e0f0ede1081d)

## 0.353.0

### Schema Updates

- Generated by @wedamija in [085226e4](https://github.com/getsentry/sentry-api-schema/commit/085226e4d95c1254c8fc9b97cab3a84409783450)

## 0.352.0

### Schema Updates

- Generated by @wedamija in [e9ca0c8b](https://github.com/getsentry/sentry-api-schema/commit/e9ca0c8b1960f3d393bd3cac5315dbe37493a98d)

## 0.351.0

### Schema Updates

- Generated by @wedamija in [a706585e](https://github.com/getsentry/sentry-api-schema/commit/a706585eabc373f938982e850b1dcfa564fa4510)

## 0.350.0

### Schema Updates

- Generated by @wedamija in [f5bea8a4](https://github.com/getsentry/sentry-api-schema/commit/f5bea8a447f661b3a6a739dab32059978b0fddd1)

## 0.349.0

### Schema Updates

- Generated by @evanpurkhiser in [d3f58b86](https://github.com/getsentry/sentry-api-schema/commit/d3f58b86c8046a62a30a86d5c2312e32f586f00e)

## 0.348.0

### Schema Updates

- Generated by @kcons in [53a732a0](https://github.com/getsentry/sentry-api-schema/commit/53a732a0bebdc7eb55c449c96514dff647ca4b90)

## 0.347.0

### Schema Updates

- Generated by @natemoo-re in [1491adb5](https://github.com/getsentry/sentry-api-schema/commit/1491adb5c6884b194604fce7ae2ab84edf86d795)

## 0.346.0

### Schema Updates

- Generated by @Abdkhan14 in [668b272e](https://github.com/getsentry/sentry-api-schema/commit/668b272ecbd251cfa8e18672b8f415051982e75a)

## 0.345.0

### Schema Updates

- Generated by @vgrozdanic in [6bc278f0](https://github.com/getsentry/sentry-api-schema/commit/6bc278f086f760ca9e4609486f8c63a504e3f4bf)

## 0.344.0

### Schema Updates

- Generated by @cvxluo in [2be24da3](https://github.com/getsentry/sentry-api-schema/commit/2be24da38cb4d74f6f08cb994c8316fcb272b721)

## 0.343.0

### Schema Updates

- Generated by @manessaraj in [e745d94b](https://github.com/getsentry/sentry-api-schema/commit/e745d94b4582798aa6a5ff499ae1cc9b7e71fa1d)

## 0.342.0

### Schema Updates

- Generated by @wmak in [5843a5d9](https://github.com/getsentry/sentry-api-schema/commit/5843a5d9d6e7e11dfd5152842cc959ff44f7fb76)

## 0.341.0

### Schema Updates

- Generated by @scttcper in [8b988d67](https://github.com/getsentry/sentry-api-schema/commit/8b988d67f5626eeef3b23697404f0f28a9d10cae)

## 0.340.0

### Schema Updates

- Generated by @wmak in [1cdff362](https://github.com/getsentry/sentry-api-schema/commit/1cdff36261d6fe284bd9c13bc0d45d55980847f6)

## 0.339.0

### New Features

- Bind pagination helpers to configured clients by @betegon in [#100](https://github.com/getsentry/sentry-api-schema/pull/100)

## 0.338.0

### Schema Updates

- Generated by @edwardgou-sentry in [b0ddb09a](https://github.com/getsentry/sentry-api-schema/commit/b0ddb09ae5f762096465f60753c3f3a1462e7008)

## 0.337.0

### Schema Updates

- Generated by @mujacica in [1bbff839](https://github.com/getsentry/sentry-api-schema/commit/1bbff8391755c0a4ca9847a013b6075d35ed4126)

## 0.336.0

### Schema Updates

- Generated by @vgrozdanic in [cf18b18e](https://github.com/getsentry/sentry-api-schema/commit/cf18b18efab902fe571cfbde41aff4c6ee2d1671)

## 0.335.0

### New Features

- Add configured clients with bound API methods by @betegon in [#98](https://github.com/getsentry/sentry-api-schema/pull/98)

### Schema Updates

- Generated by @trevor-e in [e11453b7](https://github.com/getsentry/sentry-api-schema/commit/e11453b7c6467e79f2f4177970fde1e4705fe507)
- Generated by @itsdangold in [f9ba1e4f](https://github.com/getsentry/sentry-api-schema/commit/f9ba1e4f146af9e88963569ca0e6d9c0e0e821cc)
- Generated by @alexsohn1126 in [84e16e57](https://github.com/getsentry/sentry-api-schema/commit/84e16e577f09b19f09c95276600987a920894f58)
- Generated by @geoffg-sentry in [a81fddf6](https://github.com/getsentry/sentry-api-schema/commit/a81fddf6ca5bc8dd444b51d1a5ab0d943d2c60f3)
- Generated by @Abdkhan14 in [a11887c6](https://github.com/getsentry/sentry-api-schema/commit/a11887c6976f51fd1f590325d48e16cc6a850634)
- Generated by @shellmayr in [9f520b8b](https://github.com/getsentry/sentry-api-schema/commit/9f520b8b5d1e73d9bb7cc3ba5bf721a4db157719)
- Generated by @evanpurkhiser in [719970af](https://github.com/getsentry/sentry-api-schema/commit/719970afe8f87e3ea295ba886e48893ed015463a)
- Generated by @kcons in [06cb13ab](https://github.com/getsentry/sentry-api-schema/commit/06cb13ab7b291b29688efae51b01b29a790c4bf9)
- Generated by @edwardgou-sentry in [8e9ce9d4](https://github.com/getsentry/sentry-api-schema/commit/8e9ce9d42fbb0c21ab7367e08521d2072d96ebac)

## 0.334.0

### Schema Updates

- Generated by @joseph-sentry in [2727fc4f](https://github.com/getsentry/sentry-api-schema/commit/2727fc4f2c424566e33878e1373f91b050098b05)

## 0.333.0

### Schema Updates

- Generated by @vaind in [a6d3ba39](https://github.com/getsentry/sentry-api-schema/commit/a6d3ba39678845244a2186a3ceafd05def605bbe)

## 0.332.0

### Schema Updates

- Generated by @vaind in [134f28db](https://github.com/getsentry/sentry-api-schema/commit/134f28dbf58771ed0f21d4a16bed0159411d1e06)

## 0.331.0

### Schema Updates

- Generated by @wedamija in [11258589](https://github.com/getsentry/sentry-api-schema/commit/11258589eba6efae0e93e0edcd0bbad4b822c867)

## 0.330.0

### Schema Updates

- Generated by @joseph-sentry in [50de81d4](https://github.com/getsentry/sentry-api-schema/commit/50de81d49cec2ddf096828781ad23858f91757b0)

## 0.329.0

### Schema Updates

- Generated by @TooGood007 in [f9401202](https://github.com/getsentry/sentry-api-schema/commit/f940120244850f0d116bef0966d53066bf2e536c)

## 0.328.0

### Schema Updates

- Generated by @cvxluo in [7148ca11](https://github.com/getsentry/sentry-api-schema/commit/7148ca117a2e2ed0f6e368e5742a94968803b60c)

## 0.327.0

### Schema Updates

- Generated by @skaasten in [3584ce76](https://github.com/getsentry/sentry-api-schema/commit/3584ce7643421883b8ed11f6daf555ea3590e455)

## 0.326.0

### Schema Updates

- Generated by @chromy in [34e8b351](https://github.com/getsentry/sentry-api-schema/commit/34e8b35182bd581e130fc6cba0debad506e6ed5c)

## 0.325.0

### Schema Updates

- Generated by @michelletran-sentry in [73f38fe7](https://github.com/getsentry/sentry-api-schema/commit/73f38fe74ab9d89cc347ca7e4771dc7465dcc2a0)

## 0.324.0

### Schema Updates

- Generated by @adrianviquez in [ea6ffa7e](https://github.com/getsentry/sentry-api-schema/commit/ea6ffa7ea4ed5ab5351ad3860e3e21ab4d67bfda)

## 0.323.0

### Schema Updates

- Generated by @wedamija in [9d4313d2](https://github.com/getsentry/sentry-api-schema/commit/9d4313d29157574efcf600d50ad0f5efbb6d53f6)

## 0.322.0

### Schema Updates

- Generated by @shashjar in [9bfb23c1](https://github.com/getsentry/sentry-api-schema/commit/9bfb23c12ec7d58b3d74d582b307c181b6565b45)

## 0.321.0

### Schema Updates

- Generated by @DominikB2014 in [524a9e76](https://github.com/getsentry/sentry-api-schema/commit/524a9e763fc05ffa7d483bac6a230be2be1c2461)

## 0.320.0

### Schema Updates

- Generated by @nsdeschenes in [240743b6](https://github.com/getsentry/sentry-api-schema/commit/240743b629fdc854c97cd4cbf80c7506329c7311)

## 0.319.0

### Schema Updates

- Generated by @evanpurkhiser in [65c00a2f](https://github.com/getsentry/sentry-api-schema/commit/65c00a2f9e67e967d2dc4c40e75c3f3d686637da)

## 0.318.0

### Schema Updates

- Generated by @joseph-sentry in [18ab08d7](https://github.com/getsentry/sentry-api-schema/commit/18ab08d74449e1147747b7dbc28e85426d414a25)

## 0.317.0

### Schema Updates

- Generated by @joseph-sentry in [85a04afd](https://github.com/getsentry/sentry-api-schema/commit/85a04afd323e13fa975043044fe4c3d31142dab6)
- Generated by @billyvg in [b7e74aa5](https://github.com/getsentry/sentry-api-schema/commit/b7e74aa55d2a94cc82411e1dc7f59e97860e29ac)

## 0.316.0

### Schema Updates

- Generated by @lzhao-sentry in [18b669c2](https://github.com/getsentry/sentry-api-schema/commit/18b669c22ecf487bcdfb83f81f7221d9301e5a75)

## 0.315.0

### Schema Updates

- Generated by @edwardgou-sentry in [5ddb878b](https://github.com/getsentry/sentry-api-schema/commit/5ddb878bd25c06677f0639efa3e30985ad367e4b)

## 0.314.0

### Schema Updates

- Generated by @azulus in [59ed6e4b](https://github.com/getsentry/sentry-api-schema/commit/59ed6e4bf6a05501545335ef3da0a4756c30b683)

## 0.313.0

### Schema Updates

- Generated by @trevor-e in [5ecd0653](https://github.com/getsentry/sentry-api-schema/commit/5ecd06538b64395862a6a482492a57744a92e62a)

## 0.312.0

### Schema Updates

- Generated by @azulus in [854ac4a3](https://github.com/getsentry/sentry-api-schema/commit/854ac4a3b401aede0e04a9812db5a7e643c2bd0b)

## 0.311.0

### Schema Updates

- Generated by @betegon in [3cd00065](https://github.com/getsentry/sentry-api-schema/commit/3cd0006590a57b797906bdedece6e4183f2f1540)

## 0.310.0

### Schema Updates

- Generated by @DominikB2014 in [c6c7b3b8](https://github.com/getsentry/sentry-api-schema/commit/c6c7b3b8743b08a624a819e74ae1784ec4c3b601)

## 0.309.0

### Schema Updates

- Generated by @hobzcalvin in [c73e649f](https://github.com/getsentry/sentry-api-schema/commit/c73e649f8cb483a39f405300d4463db88dbfd069)

## 0.308.0

### Schema Updates

- Generated by @betegon in [db227f52](https://github.com/getsentry/sentry-api-schema/commit/db227f52068dbcdb05dbf7ff5b7da895d29e5c56)
- Generated by @kcons in [9124c9d8](https://github.com/getsentry/sentry-api-schema/commit/9124c9d85b3e3f55ebbeaf780e94700b1c5b96eb)

## 0.307.0

### Schema Updates

- Generated by @edwardgou-sentry in [5a214fcb](https://github.com/getsentry/sentry-api-schema/commit/5a214fcb5ff9fa4a0a1ce70ccc571eb9490cecf3)

## 0.306.0

### Schema Updates

- Generated by @shellmayr in [f3ad8f52](https://github.com/getsentry/sentry-api-schema/commit/f3ad8f5259c607b380ee62206a02662970f51630)

## 0.305.0

### Schema Updates

- Generated by @DominikB2014 in [fc1c684b](https://github.com/getsentry/sentry-api-schema/commit/fc1c684bd703bf8ec1468306aa8dffc168f016bd)

## 0.304.0

### Schema Updates

- Generated by @malwilley in [44a4a59b](https://github.com/getsentry/sentry-api-schema/commit/44a4a59baebac6be758145b67fdb1727c1f1a2eb)

## 0.303.0

### Schema Updates

- Generated by @DominikB2014 in [0a084d14](https://github.com/getsentry/sentry-api-schema/commit/0a084d1474820a1aea39afd48975df34dcf4f3f9)

## 0.302.0

### Schema Updates

- Generated by @lzhao-sentry in [f8fc4216](https://github.com/getsentry/sentry-api-schema/commit/f8fc4216b7117b6676d1b62831506c569f156003)

## 0.301.0

### Schema Updates

- Generated by @gricha in [cef0a0d3](https://github.com/getsentry/sentry-api-schema/commit/cef0a0d3160122685f79ca5dc5f171b35f96aeab)

## 0.300.0

### Schema Updates

- Generated by @betegon in [9ca8818f](https://github.com/getsentry/sentry-api-schema/commit/9ca8818fc7e7d0b51c05eb87679f641ba715fdab)

## 0.299.0

### Schema Updates

- Generated by @shashjar in [4bcff779](https://github.com/getsentry/sentry-api-schema/commit/4bcff7797e0f3874fcbd8ac6bc6e3fc8dd8dea8a)

## 0.298.0

### Schema Updates

- Generated by @betegon in [1447b94b](https://github.com/getsentry/sentry-api-schema/commit/1447b94b668c765fbc40bbf4acf44d068b3cecbe)

## 0.297.0

### Schema Updates

- Generated by @vgrozdanic in [90bd9333](https://github.com/getsentry/sentry-api-schema/commit/90bd9333ad099b8bfd061c58870fcde4868fd9ee)

## 0.296.0

### Schema Updates

- Generated by @manessaraj in [c848a1ea](https://github.com/getsentry/sentry-api-schema/commit/c848a1ea7ea6ffc642ea1dfe882e3c594272e837)

## 0.295.0

### Schema Updates

- Generated by @cvxluo in [dc3ce9c7](https://github.com/getsentry/sentry-api-schema/commit/dc3ce9c716ce5526c23413b4a66b45be9f1f4b32)

## 0.294.0

### Schema Updates

- Generated by @jaydgoss in [366d72bb](https://github.com/getsentry/sentry-api-schema/commit/366d72bbcea71beeacfb3b1fde7b6f28822dcaab)

## 0.293.0

### Schema Updates

- Generated by @oioki in [d0a88f9a](https://github.com/getsentry/sentry-api-schema/commit/d0a88f9a34d8583e6dc287570a12bdf684277d11)

## 0.292.0

### Schema Updates

- Generated by @vgrozdanic in [c492fad1](https://github.com/getsentry/sentry-api-schema/commit/c492fad1cd1d72f98b2763e396a6bae9453fe060)
- Generated by @gricha in [983eca93](https://github.com/getsentry/sentry-api-schema/commit/983eca9306b303535076f48e6f3bd8af8e283840)

## 0.291.0

### Schema Updates

- Generated by @shayna-ch in [2e34a96c](https://github.com/getsentry/sentry-api-schema/commit/2e34a96ce198d4bde70df871f8e76cee14cfd25f)
- Generated by @vgrozdanic in [34fec1f9](https://github.com/getsentry/sentry-api-schema/commit/34fec1f96673543eae21cba0a0857c452148c775)
- Generated by @azulus in [0b5ed45a](https://github.com/getsentry/sentry-api-schema/commit/0b5ed45ad9a5f42e04a87bee193d017d3aeef724)
- Generated by @azulus in [46ad4625](https://github.com/getsentry/sentry-api-schema/commit/46ad462564bf149a0eb681fb3708f4df1fbf53b2)
- Generated by @azulus in [08f2ce15](https://github.com/getsentry/sentry-api-schema/commit/08f2ce15e5c116e529d5983af9ca14c504789de1)
- Generated by @azulus in [d72af0a7](https://github.com/getsentry/sentry-api-schema/commit/d72af0a7124d599bd74fe6b6b1ad31f5a0052eb6)
- Generated by @malwilley in [163dc8e1](https://github.com/getsentry/sentry-api-schema/commit/163dc8e11ed1f0a92153190086438a5856ad1065)
- Generated by @wedamija in [420a3c1c](https://github.com/getsentry/sentry-api-schema/commit/420a3c1ccd6dc0c7747e892e53bca513427175da)
- Generated by @azulus in [69fc9944](https://github.com/getsentry/sentry-api-schema/commit/69fc99449b4bf1cc79c59cb263e466aa7cda7615)
- Generated by @azulus in [918d5899](https://github.com/getsentry/sentry-api-schema/commit/918d58995b11bfd87f35fc4c3cee4053631b3883)
- Generated by @wedamija in [1648d68b](https://github.com/getsentry/sentry-api-schema/commit/1648d68b48e6b693f24df1fb119cb11f5cdf4f00)
- Generated by @wedamija in [bde86afe](https://github.com/getsentry/sentry-api-schema/commit/bde86afec3cc9fb82402b9e7a92190fb57cc6d53)
- Generated by @malwilley in [48029718](https://github.com/getsentry/sentry-api-schema/commit/48029718fe786adb9470749b55f75301d6b6782e)
- Generated by @malwilley in [36de377c](https://github.com/getsentry/sentry-api-schema/commit/36de377c0d3edbf85977766f206a6eb9bc39b934)
- Generated by @vgrozdanic in [28d5c609](https://github.com/getsentry/sentry-api-schema/commit/28d5c609bddaef9876c63766984e89ef5076bcd2)
- Generated by @sentaur-athena in [83241eb9](https://github.com/getsentry/sentry-api-schema/commit/83241eb908b6cb90965879c2df72ee2e37e55a6b)
- Generated by @lynnagara in [27051eba](https://github.com/getsentry/sentry-api-schema/commit/27051eba0269d0d48085e9399d9533389d851562)
- Generated by @lynnagara in [61b08f2b](https://github.com/getsentry/sentry-api-schema/commit/61b08f2b037979c68b4f2ac01f9ada8a34ef3754)
- Generated by @lzhao-sentry in [72322d34](https://github.com/getsentry/sentry-api-schema/commit/72322d34a677a84c1b5fca93e8132694ce87ccc6)
- Generated by @Christinarlong in [9efb8d21](https://github.com/getsentry/sentry-api-schema/commit/9efb8d21798705e6792b6b102452c345e88e7630)
- Generated by @cvxluo in [727c6695](https://github.com/getsentry/sentry-api-schema/commit/727c6695cb0851694f1548dd95fa26f107712010)
- Generated by @leeandher in [6bc17447](https://github.com/getsentry/sentry-api-schema/commit/6bc174475b86bd91912a461ee039364aef12a075)
- Generated by @chromy in [8670517a](https://github.com/getsentry/sentry-api-schema/commit/8670517a95f587c8c12da4b7c8e1ec31229ccdc0)
- Generated by @evanpurkhiser in [3059c950](https://github.com/getsentry/sentry-api-schema/commit/3059c95094d2d258f592b229d503f863f28c24d7)
- Generated by @getsentry-bot in [5d059189](https://github.com/getsentry/sentry-api-schema/commit/5d059189d388df5b0b3142813eff2323a04fc46b)

## 0.290.0

### Schema Updates

- Generated by @getsentry-bot in [41399a83](https://github.com/getsentry/sentry-api-schema/commit/41399a837e298882253fa8b69056d4c52f56d7ef)

## 0.289.0

### Schema Updates

- Generated by @getsentry-bot in [570fbebd](https://github.com/getsentry/sentry-api-schema/commit/570fbebd8bf57c00eb70ca918e3161ef2c0c5008)

## 0.288.0

### Schema Updates

- Generated by @leeandher in [9cd4acc3](https://github.com/getsentry/sentry-api-schema/commit/9cd4acc3c0e53e7826489a63643221867890f1bc)
- Generated by @cvxluo in [c1998edc](https://github.com/getsentry/sentry-api-schema/commit/c1998edc5fadd7f9336d3aae2e08e2f13359a1e4)

## 0.287.0

### Schema Updates

- Generated by @cvxluo in [6f546772](https://github.com/getsentry/sentry-api-schema/commit/6f5467721b1e1079c7cebea96576e8444f31f640)

## 0.286.0

### Schema Updates

- Generated by @evanpurkhiser in [d0553b6f](https://github.com/getsentry/sentry-api-schema/commit/d0553b6f730b20b5cc39432876097af8fe855a7b)

## 0.285.0

### Schema Updates

- Generated by @Zylphrex in [ebc836fe](https://github.com/getsentry/sentry-api-schema/commit/ebc836fef077a7877afbb6239ff4858d282ef43b)
- Generated by @untitaker in [b9b30c9d](https://github.com/getsentry/sentry-api-schema/commit/b9b30c9d24b729896134d786c1a2cb3d94d454c0)

## 0.284.0

### Schema Updates

- Generated by @billyvg in [5dfd40ff](https://github.com/getsentry/sentry-api-schema/commit/5dfd40ff76948f636ba224d325c84bc297030a3b)

## 0.283.0

### Schema Updates

- Generated by @skaasten in [f8da1d6c](https://github.com/getsentry/sentry-api-schema/commit/f8da1d6ccf0387e3d7d1f4c1adc3e1d4882ade2a)

## 0.282.0

### Schema Updates

- Generated by @markstory in [8b3c72b3](https://github.com/getsentry/sentry-api-schema/commit/8b3c72b354019bd6ec51aef8645b4c36d145da19)
- Generated by @mchen-sentry in [a5bc4cfe](https://github.com/getsentry/sentry-api-schema/commit/a5bc4cfe96741a3360c4030b445c0b382243cfb4)
- Generated by @alexsohn1126 in [4b9b7fd7](https://github.com/getsentry/sentry-api-schema/commit/4b9b7fd7f5268a14443f24a5da767b8d65e52024)

## 0.281.0

### Schema Updates

- Generated by @NicoHinderling in [ede20afa](https://github.com/getsentry/sentry-api-schema/commit/ede20afa3e908fb29dde17548df0c1cd010da3a6)

## 0.280.0

### Schema Updates

- Generated by @shashjar in [f64f2f51](https://github.com/getsentry/sentry-api-schema/commit/f64f2f5152611cb9ffdcbea5e8d7b8e812533f24)

## 0.279.0

### Schema Updates

- Generated by @evanpurkhiser in [eee904ba](https://github.com/getsentry/sentry-api-schema/commit/eee904ba4512816da901e56caebf82a97e9db79a)

## 0.278.0

### Schema Updates

- Generated by @trevor-e in [d3053660](https://github.com/getsentry/sentry-api-schema/commit/d3053660a3d4f88225a9f27bbc1e3a5c1d163331)

## 0.277.0

### Schema Updates

- Generated by @arslnb in [3c51e248](https://github.com/getsentry/sentry-api-schema/commit/3c51e248820559fbd363b1e058478d2159195748)

## 0.276.0

### Schema Updates

- Generated by @cvxluo in [0137f561](https://github.com/getsentry/sentry-api-schema/commit/0137f56103d4dbee4ccd03a48a20b2d7ad12618e)

## 0.275.0

### Schema Updates

- Generated by @cvxluo in [93d5a744](https://github.com/getsentry/sentry-api-schema/commit/93d5a74496421d2203d45cc886cdc85050f6c1b4)

## 0.274.0

### Schema Updates

- Generated by @cvxluo in [1d7d49c7](https://github.com/getsentry/sentry-api-schema/commit/1d7d49c7133f5ea1a872853e2d5c17f4e83ffb29)

## 0.273.0

### Schema Updates

- Generated by @vgrozdanic in [44be28c1](https://github.com/getsentry/sentry-api-schema/commit/44be28c1219c9e1c6b40538fa2a5fa5fb65ed891)

## 0.272.0

### Schema Updates

- Generated by @NicoHinderling in [160e33fe](https://github.com/getsentry/sentry-api-schema/commit/160e33fe9196369b31ec59e75ddc44fd15e0393d)

## 0.271.0

### Schema Updates

- Generated by @wedamija in [541d37ed](https://github.com/getsentry/sentry-api-schema/commit/541d37edf72958cfd8203242466f67ba17cd0f92)

## 0.270.0

### Schema Updates

- Generated by @wedamija in [91581e75](https://github.com/getsentry/sentry-api-schema/commit/91581e758eddc8cb153dac0cde5bc14cfef5d297)

## 0.269.0

### Schema Updates

- Generated by @shashjar in [832445f9](https://github.com/getsentry/sentry-api-schema/commit/832445f9f84f0f46b7f0d942c39ca55cac1042b8)

## 0.268.0

### Schema Updates

- Generated by @hobzcalvin in [79207276](https://github.com/getsentry/sentry-api-schema/commit/79207276bee96c42348ebc245c91a98a0b056839)

## 0.267.0

### Schema Updates

- Generated by @evanpurkhiser in [919bab45](https://github.com/getsentry/sentry-api-schema/commit/919bab4543314f3495f0c8c18b4fd830ba1559ba)

## 0.266.0

### Schema Updates

- Generated by @trevor-e in [ec52ec01](https://github.com/getsentry/sentry-api-schema/commit/ec52ec012dc033a6adf325ba3bf4362b9d691a96)

## 0.265.0

### Schema Updates

- Generated by @shayna-ch in [b875d0c2](https://github.com/getsentry/sentry-api-schema/commit/b875d0c25ba3e42f2ac688616146a65de55c6a9a)

## 0.264.0

### Schema Updates

- Generated by @arslnb in [6996a9ef](https://github.com/getsentry/sentry-api-schema/commit/6996a9eff04ce85910a557e7e308120965fc6885)

## 0.263.0

### Schema Updates

- Generated by @wedamija in [5a3a5c15](https://github.com/getsentry/sentry-api-schema/commit/5a3a5c152779254cac0e68ced8cee09c893b0574)

## 0.262.0

### Schema Updates

- Generated by @wedamija in [c3394cb9](https://github.com/getsentry/sentry-api-schema/commit/c3394cb9febace567e483937dac5660a174ad5b1)

## 0.261.0

### Schema Updates

- Generated by @wedamija in [37a6d4bf](https://github.com/getsentry/sentry-api-schema/commit/37a6d4bf804849929c4f00852486206d49ce6157)

## 0.260.0

### Schema Updates

- Generated by @NicoHinderling in [f55a5ddc](https://github.com/getsentry/sentry-api-schema/commit/f55a5ddc7b74636caff37308263211e3755675ea)

## 0.259.0

### Schema Updates

- Generated by @skaasten in [b6abd518](https://github.com/getsentry/sentry-api-schema/commit/b6abd5185547a77c6f16746e32ff895e032d5946)

## 0.258.0

### Schema Updates

- Generated by @jan-auer in [63308dab](https://github.com/getsentry/sentry-api-schema/commit/63308dab7375c79c93bafd8db07dc7f303176931)

## 0.257.0

### Schema Updates

- Generated by @leeandher in [a69136fa](https://github.com/getsentry/sentry-api-schema/commit/a69136fa2d8d3d86f82bf154aaa1583586314aaf)

## 0.256.0

### New Features

- Add Valibot validation schemas by @BYK in [#90](https://github.com/getsentry/sentry-api-schema/pull/90)

## 0.255.0

### New Features

- Expose typed, status-discriminated API errors by @jared-outpost in [#84](https://github.com/getsentry/sentry-api-schema/pull/84)

## 0.254.1

### Bug Fixes

- Serialize release workflows by @BYK in [#89](https://github.com/getsentry/sentry-api-schema/pull/89)

## 0.254.0

### Schema Updates

- Generated by @manessaraj in [5f2791a0](https://github.com/getsentry/sentry-api-schema/commit/5f2791a085c5d9eb8a36da76275818251252b92f)
- Generated by @trevor-e in [cae3ca82](https://github.com/getsentry/sentry-api-schema/commit/cae3ca822a257c9de5ab26b96622eb8b5c8163ff)
- Generated by @DominikB2014 in [8bec519c](https://github.com/getsentry/sentry-api-schema/commit/8bec519c5678a5abda03989bbb1dd02817618626)
- Generated by @vaind in [02ed99c9](https://github.com/getsentry/sentry-api-schema/commit/02ed99c976bc153254ce8774d18264c25efda79c)
- Generated by @jamieQ in [18b3c5f4](https://github.com/getsentry/sentry-api-schema/commit/18b3c5f46495e59a660409cbece38612eb11ae7d)
- Generated by @mjq in [9cba943e](https://github.com/getsentry/sentry-api-schema/commit/9cba943e3649482d82b594792335f1d34046f999)
- Generated by @gricha in [227802b6](https://github.com/getsentry/sentry-api-schema/commit/227802b60fbfb7c0189e5f0a40883707432739cf)
- Generated by @malwilley in [94de4415](https://github.com/getsentry/sentry-api-schema/commit/94de4415d6acc83073b7e4f762b6c08cb319e32b)
- Generated by @leeandher in [6fed1a9a](https://github.com/getsentry/sentry-api-schema/commit/6fed1a9aa70d34f8a5781e72d7e9adb26a8659af)
- Generated by @jamieQ in [7250c210](https://github.com/getsentry/sentry-api-schema/commit/7250c210226c5e9c2ae7ac0af585b0624868fed2)
- Generated by @getsentry-bot in [8bedb103](https://github.com/getsentry/sentry-api-schema/commit/8bedb10339a034a0c832cdb03ac6a52563f162f5)
- Generated by @leeandher in [2a0fe7f6](https://github.com/getsentry/sentry-api-schema/commit/2a0fe7f63c235c15281d67c103bb5f9d6b8099fb)
- Generated by @Zylphrex in [8d72319b](https://github.com/getsentry/sentry-api-schema/commit/8d72319ba0bdc05f5b9103abc2d260629b0dad8d)
- Generated by @ceorourke in [ed4b9162](https://github.com/getsentry/sentry-api-schema/commit/ed4b916246b9d7798e0445fddf4685954c7b7b81)
- Generated by @kcons in [a3e720a3](https://github.com/getsentry/sentry-api-schema/commit/a3e720a382c43b932d007f277818811348e043e4)
- Generated by @strongs in [756835da](https://github.com/getsentry/sentry-api-schema/commit/756835daa6540961e3d649750f7ba4e7d853f8d8)
- Generated by @scttcper in [d7f80047](https://github.com/getsentry/sentry-api-schema/commit/d7f800479dbe9fa77dbc426be705114974adc7e6)
- Generated by @cvxluo in [4a5dcc2f](https://github.com/getsentry/sentry-api-schema/commit/4a5dcc2f65c2b2d379a429f6582fa6c4b7431e10)
- Generated by @mtopo27 in [0aaa6305](https://github.com/getsentry/sentry-api-schema/commit/0aaa6305cead18ef2ec6283220fbeb385e6bb8d0)
- Generated by @malwilley in [72828ef4](https://github.com/getsentry/sentry-api-schema/commit/72828ef4357d1b8fb8503d59f2f571f75008c6f9)
- Generated by @shellmayr in [1f0777df](https://github.com/getsentry/sentry-api-schema/commit/1f0777dfc7ed9d98d475e13a1970ce8229395329)
- Generated by @chromy in [87ee7a4f](https://github.com/getsentry/sentry-api-schema/commit/87ee7a4f4b22d87b562f6345e8948120d38ea5ea)
- Generated by @giovanni-guidini in [7f478560](https://github.com/getsentry/sentry-api-schema/commit/7f4785608de8b2cb15e9a5d0c9355e0b6e95c725)
- Generated by @cvxluo in [4c93b65e](https://github.com/getsentry/sentry-api-schema/commit/4c93b65e9639e1ad501112346904a41e546ba299)
- Generated by @DominikB2014 in [6241af29](https://github.com/getsentry/sentry-api-schema/commit/6241af2965c531c3dfd01befc147d99d9f835531)
- Generated by @adrianviquez in [7ba6ca85](https://github.com/getsentry/sentry-api-schema/commit/7ba6ca856527de3ec25999d0c6a1662a3fd98847)
- Generated by @trevor-e in [4eb0df78](https://github.com/getsentry/sentry-api-schema/commit/4eb0df78e7fbfb6a139d4a6713fc527c2f27bcec)
- Generated by @cvxluo in [a1fea711](https://github.com/getsentry/sentry-api-schema/commit/a1fea7114b32b91d8488b84a71845372d51d5bc4)
- Generated by @thetruecpaul in [66bb90af](https://github.com/getsentry/sentry-api-schema/commit/66bb90afc6298e6e992379298b2647c9f1ffa9cc)
- Generated by @cvxluo in [4105c980](https://github.com/getsentry/sentry-api-schema/commit/4105c980463f26705be9b8334868198254f8c9ee)
- Generated by @DominikB2014 in [b9c67df9](https://github.com/getsentry/sentry-api-schema/commit/b9c67df9093b245b25749cab3c745d757e329e0a)
- Generated by @strongs in [ceedaeba](https://github.com/getsentry/sentry-api-schema/commit/ceedaeba261163ad07134f57743bc122df654fc6)
- Generated by @mjq in [59ee4171](https://github.com/getsentry/sentry-api-schema/commit/59ee4171a9a92f92b51387fb0cc96c68d2a1296e)
- Generated by @Abdkhan14 in [d2b01e92](https://github.com/getsentry/sentry-api-schema/commit/d2b01e92af0b3eabad6bba5310770551172ecafe)
- Generated by @strongs in [a59c2957](https://github.com/getsentry/sentry-api-schema/commit/a59c2957f5b07b53e66c7a5801616f0f85dc9506)
- Generated by @cvxluo in [2f22baf0](https://github.com/getsentry/sentry-api-schema/commit/2f22baf043afadbbbad11f6e1c35c81f459ec9e1)
- Generated by @sehr-m in [31ec0685](https://github.com/getsentry/sentry-api-schema/commit/31ec0685b93d5f3ed18f04bd27b56e9357ed1f47)
- Generated by @cvxluo in [1e75d6dd](https://github.com/getsentry/sentry-api-schema/commit/1e75d6dd77b72be6883ad4c1e6d45c3c16116b39)
- Generated by @cvxluo in [77e306d5](https://github.com/getsentry/sentry-api-schema/commit/77e306d529818da92c24f136b3156c35ce8a60be)
- Generated by @chromy in [e4b5e10e](https://github.com/getsentry/sentry-api-schema/commit/e4b5e10ebfcd7aea2d8beaaa0d4575f76456048e)
- Generated by @cvxluo in [c35d9f89](https://github.com/getsentry/sentry-api-schema/commit/c35d9f89140beb059ab0499a767bf767ce23a1ac)
- Generated by @getsentry-bot in [e892b7bc](https://github.com/getsentry/sentry-api-schema/commit/e892b7bcbb9f2f6c8130afa42c399fcd89f0d20b)
- Generated by @mjq in [107d2b3c](https://github.com/getsentry/sentry-api-schema/commit/107d2b3c3fb7aef341459239a697fbd4793fe5e3)
- Generated by @DominikB2014 in [59919193](https://github.com/getsentry/sentry-api-schema/commit/599191933708d06df5496b64eb13f983d70cda30)
- Generated by @ceorourke in [cabb8bf4](https://github.com/getsentry/sentry-api-schema/commit/cabb8bf4d88bf880c366306fa5682e1b93613821)
- Generated by @leeandher in [75a95e1c](https://github.com/getsentry/sentry-api-schema/commit/75a95e1ce7c5cb1bf19835a06587c181a3242a09)
- Generated by @joseph-sentry in [59c3f8eb](https://github.com/getsentry/sentry-api-schema/commit/59c3f8eb9215c1078284a219592a687595627ff0)
- Generated by @jan-auer in [88b25eb5](https://github.com/getsentry/sentry-api-schema/commit/88b25eb52e2092272d58a767c7ad1e0d32387603)
- Generated by @leeandher in [c8c12fce](https://github.com/getsentry/sentry-api-schema/commit/c8c12fcec8d5adbb582fa2d9a045dd552f54034f)
- Generated by @chromy in [41a6e96d](https://github.com/getsentry/sentry-api-schema/commit/41a6e96d56392c3f086ce2a45565be85ee84b9ea)
- Generated by @cvxluo in [04811e10](https://github.com/getsentry/sentry-api-schema/commit/04811e10fd9614ae9a122f1e8fded89bf40a375d)
- Generated by @cvxluo in [cb60ba5d](https://github.com/getsentry/sentry-api-schema/commit/cb60ba5d644b63eeb94b546de28cf4ea28e5d4cc)
- Generated by @amy-chen23 in [4a180088](https://github.com/getsentry/sentry-api-schema/commit/4a1800884eec06255645e6013d40ad8ffb310e39)
- Generated by @jamieQ in [9e606014](https://github.com/getsentry/sentry-api-schema/commit/9e606014a1f4fb1b5c7ce922a8262a37890737a8)
- Generated by @chromy in [4719f9c5](https://github.com/getsentry/sentry-api-schema/commit/4719f9c536f93ae1b64b2aa3534254d06214e6e1)
- Generated by @cvxluo in [5c4bbe78](https://github.com/getsentry/sentry-api-schema/commit/5c4bbe789c417ab90cafb52360a2818dcb7e7acd)
- Generated by @cvxluo in [5d3dc955](https://github.com/getsentry/sentry-api-schema/commit/5d3dc955533a1e3a7004f871c15a75a35f87d7ae)
- Generated by @leeandher in [7cc90205](https://github.com/getsentry/sentry-api-schema/commit/7cc90205911c83b9dddbdbb313a2ccbf3e457938)
- Generated by @cvxluo in [01eb1d48](https://github.com/getsentry/sentry-api-schema/commit/01eb1d48b3098c303024e0ace87c93d8ff7a42c5)
- Generated by @shellmayr in [25097f3a](https://github.com/getsentry/sentry-api-schema/commit/25097f3a33e1fa1c98e42c9e41a91824e2074c24)

### Internal Changes

- Re-sync rpc_method_schema for required user by @geoffg-sentry in [#86](https://github.com/getsentry/sentry-api-schema/pull/86)
- Sync rpc_method_schema for required user by @geoffg-sentry in [#85](https://github.com/getsentry/sentry-api-schema/pull/85)

## 0.253.0

### Schema Updates

- Generated by @ArthurKnaus in [d8ce370a](https://github.com/getsentry/sentry-api-schema/commit/d8ce370ae7203a4bdbc39ea0dd4690e055577444)

## 0.252.0

### Schema Updates

- Generated by @shellmayr in [e9e5b5bb](https://github.com/getsentry/sentry-api-schema/commit/e9e5b5bb0914d217af99fac7f3477bdfb13ee5e0)

## 0.251.0

### Schema Updates

- Generated by @buenaflor in [044e0c01](https://github.com/getsentry/sentry-api-schema/commit/044e0c01e8ac996ed31db4fef0a30999c496ece3)
- Generated by @Christinarlong in [e472f9d9](https://github.com/getsentry/sentry-api-schema/commit/e472f9d94cee7000b3d8cef3aefecf985e9e54cf)

## 0.250.0

### Schema Updates

- Generated by @jamieQ in [731b8b84](https://github.com/getsentry/sentry-api-schema/commit/731b8b84dc5f26bbbf1f183cf025195606da3f2c)

## 0.249.0

### Schema Updates

- Generated by @betegon in [332657f2](https://github.com/getsentry/sentry-api-schema/commit/332657f278291f948f9c20aca7b053e6e7509800)

## 0.248.0

### Schema Updates

- Generated by @srest2021 in [fdd171e7](https://github.com/getsentry/sentry-api-schema/commit/fdd171e710678bcdbc1b3071f642391ed1546bb4)

## 0.247.0

### Schema Updates

- Generated by @DominikB2014 in [f9f7ef6b](https://github.com/getsentry/sentry-api-schema/commit/f9f7ef6b8c7cf8bf672bc50d9b42eac016d398c7)

## 0.246.0

### Schema Updates

- Generated by @billyvg in [ef3131a6](https://github.com/getsentry/sentry-api-schema/commit/ef3131a65f2b0592612914f6fe2b1f5103bd51fd)

## 0.245.0

### Schema Updates

- Generated by @billyvg in [2e0b566c](https://github.com/getsentry/sentry-api-schema/commit/2e0b566c2033081effae710f994231cc08bf9d84)

## 0.244.0

### Schema Updates

- Generated by @romtsn in [8789eb2d](https://github.com/getsentry/sentry-api-schema/commit/8789eb2d6cac3fa5fba5bcdaffb26caaa36b8e36)

## 0.243.0

### Schema Updates

- Generated by @vgrozdanic in [45e296a8](https://github.com/getsentry/sentry-api-schema/commit/45e296a832dc4960d4bdeab8918d150fcbb0eccd)

## 0.242.0

### Schema Updates

- Generated by @shashjar in [97da120f](https://github.com/getsentry/sentry-api-schema/commit/97da120f8b16bb40ec9d01914322df47d435e5d9)

## 0.241.0

### Schema Updates

- Generated by @Christinarlong in [18190b7d](https://github.com/getsentry/sentry-api-schema/commit/18190b7d0f2be9ae1dda6ac97105d96febbe27f2)

## 0.240.0

### Schema Updates

- Generated by @DominikB2014 in [51fa7a23](https://github.com/getsentry/sentry-api-schema/commit/51fa7a23296150f95e3e8b7430ce1409affc0791)

## 0.239.0

### Schema Updates

- Generated by @vgrozdanic in [d9b87443](https://github.com/getsentry/sentry-api-schema/commit/d9b8744322cf5c79b975fdf934f3184739b11820)

## 0.238.0

### Schema Updates

- Generated by @Christinarlong in [9f4427a6](https://github.com/getsentry/sentry-api-schema/commit/9f4427a676371807dbf39ef45dc4ef31fda015af)

## 0.237.0

### Schema Updates

- Generated by @nsdeschenes in [c987dea9](https://github.com/getsentry/sentry-api-schema/commit/c987dea9b87208b64b2653e70bba1e0a7de83401)

## 0.236.0

### Schema Updates

- Generated by @mjq in [8d5779d6](https://github.com/getsentry/sentry-api-schema/commit/8d5779d65cbd86609b492e9589f8356f182a1b15)

## 0.235.0

### Schema Updates

- Generated by @NicoHinderling in [e4298c3b](https://github.com/getsentry/sentry-api-schema/commit/e4298c3b3994b0e46fcf2e2090d909c4c0d282d2)

## 0.234.0

### Schema Updates

- Generated by @Christinarlong in [6fc9b757](https://github.com/getsentry/sentry-api-schema/commit/6fc9b757dc555491dccc44464ba6dd501188d116)

## 0.233.0

### Schema Updates

- Generated by @DominikB2014 in [91c9e5e1](https://github.com/getsentry/sentry-api-schema/commit/91c9e5e1a5e22bba69b5f5e8ae13cff7fa5d3f4e)

## 0.232.0

### Schema Updates

- Generated by @betegon in [71b84ab6](https://github.com/getsentry/sentry-api-schema/commit/71b84ab6610998b63285aad41fbfbe7725480718)

## 0.231.0

### Schema Updates

- Generated by @cvxluo in [9ae2da20](https://github.com/getsentry/sentry-api-schema/commit/9ae2da20fe800aeca316c5453d982cb479af86ce)

## 0.230.0

### Schema Updates

- Generated by @DominikB2014 in [92812feb](https://github.com/getsentry/sentry-api-schema/commit/92812feb935417c575a5b87f73f53c6345b27a4b)

## 0.229.0

### Schema Updates

- Generated by @nsdeschenes in [e8f57be0](https://github.com/getsentry/sentry-api-schema/commit/e8f57be0e2fe215c83f127d0802d6b0b4cc98d2a)

## 0.228.0

### Schema Updates

- Generated by @betegon in [2db83823](https://github.com/getsentry/sentry-api-schema/commit/2db83823110482948d875701f5605422652a331b)

## 0.227.0

### Schema Updates

- Generated by @betegon in [1162b5b8](https://github.com/getsentry/sentry-api-schema/commit/1162b5b889632ca8ba68a17241eed9bb35df636d)

## 0.226.0

### Schema Updates

- Generated by @betegon in [0c8fb006](https://github.com/getsentry/sentry-api-schema/commit/0c8fb00603d59e7a4317e79e600b0f3495771767)

## 0.225.0

### Schema Updates

- Generated by @kcons in [d06a16a7](https://github.com/getsentry/sentry-api-schema/commit/d06a16a72b04c195112e8c262cdc368ca210ec8e)

## 0.224.0

### Schema Updates

- Generated by @gricha in [0571c376](https://github.com/getsentry/sentry-api-schema/commit/0571c3769ef3f987256934d29f532add7dc09d9f)

## 0.223.0

### Schema Updates

- Generated by @shashjar in [1c40fe8a](https://github.com/getsentry/sentry-api-schema/commit/1c40fe8a0f5e633cb9a9107b689a70f878ef88a6)
- Generated by @gricha in [0de4b9c8](https://github.com/getsentry/sentry-api-schema/commit/0de4b9c83f048ac0b3de25a8ac3551d6d2ebcf94)

## 0.222.0

### Schema Updates

- Generated by @Zylphrex in [c9fa1fb4](https://github.com/getsentry/sentry-api-schema/commit/c9fa1fb42090a9c4e999f5102b31e2d7888ba87b)

## 0.221.0

### Schema Updates

- Generated by @vgrozdanic in [6bfeb23f](https://github.com/getsentry/sentry-api-schema/commit/6bfeb23f6477b767c94164894c603e2b71b2881f)

## 0.220.0

### Schema Updates

- Generated by @getsentry-bot in [5de0e7c6](https://github.com/getsentry/sentry-api-schema/commit/5de0e7c6516dd20d52b01484ac76e1655d91dae6)
- Generated by @yuvmen in [dc52c363](https://github.com/getsentry/sentry-api-schema/commit/dc52c36379fa0293a49add90fb298d3697570496)

## 0.219.0

### Schema Updates

- Generated by @getsentry-bot in [b5eb3f02](https://github.com/getsentry/sentry-api-schema/commit/b5eb3f02a6fc1ba649c2106d3f9e45ab68bf1ed6)

## 0.218.0

### Schema Updates

- Generated by @jamieQ in [dd0a134c](https://github.com/getsentry/sentry-api-schema/commit/dd0a134c96f1148a35b924a833810a5a178a3e52)
- Generated by @Zylphrex in [1a8ec4e6](https://github.com/getsentry/sentry-api-schema/commit/1a8ec4e6c2ab85892a50fcf50cb40ee9184ad71c)

## 0.217.0

### Schema Updates

- Generated by @shashjar in [ca11a208](https://github.com/getsentry/sentry-api-schema/commit/ca11a2085d6e926112a397122eee845ffd9d3014)

## 0.216.0

### Schema Updates

- Generated by @joseph-sentry in [51b02a0d](https://github.com/getsentry/sentry-api-schema/commit/51b02a0d551bf26d1aca43def1bf2d5ba400c896)

## 0.215.0

### Schema Updates

- Generated by @gricha in [20f4989b](https://github.com/getsentry/sentry-api-schema/commit/20f4989baa27888453ea24b2588d9a2f02212b46)

## 0.214.0

### Schema Updates

- Generated by @bcoe in [52b472ba](https://github.com/getsentry/sentry-api-schema/commit/52b472bafee3380c506746f2b53b97f606872023)

## 0.213.0

### Schema Updates

- Generated by @gricha in [5b471531](https://github.com/getsentry/sentry-api-schema/commit/5b471531435157d8989ade233b4c95e333c0c180)

## 0.212.0

### Schema Updates

- Generated by @gggritso in [678631a8](https://github.com/getsentry/sentry-api-schema/commit/678631a8bf4271a3a28fa15e59f4c4c4429a4978)

## 0.211.0

### Schema Updates

- Generated by @gricha in [f265fa84](https://github.com/getsentry/sentry-api-schema/commit/f265fa84a13ce7828037ed91461a6acff3b92a9a)

## 0.210.0

### Schema Updates

- Generated by @wmak in [0b42ddde](https://github.com/getsentry/sentry-api-schema/commit/0b42dddede54f1d3feae7fa22423c7e68a4b4f8b)

## 0.209.0

### Schema Updates

- Generated by @gricha in [2832141e](https://github.com/getsentry/sentry-api-schema/commit/2832141ebe6aa9596da1ae30733c4fcb631bf87b)

## 0.208.0

### Schema Updates

- Generated by @trevor-e in [39c7b82a](https://github.com/getsentry/sentry-api-schema/commit/39c7b82ad0420c91cf3160de21e83bd0c476af29)

## 0.207.0

### Schema Updates

- Generated by @NicoHinderling in [a2bc33fe](https://github.com/getsentry/sentry-api-schema/commit/a2bc33fe21206060f5a803a5875a3f7cd99120b7)

## 0.206.0

### Schema Updates

- Generated by @malwilley in [4a7e0b91](https://github.com/getsentry/sentry-api-schema/commit/4a7e0b91df6aea7953574e293401ac95f71e37f6)

## 0.205.0

### Schema Updates

- Generated by @evanpurkhiser in [18a741c5](https://github.com/getsentry/sentry-api-schema/commit/18a741c5a06b0e2c6c43c2a7a13e89b5d7654211)
- Generated by @wmak in [c75bc551](https://github.com/getsentry/sentry-api-schema/commit/c75bc5516225f919291bad4d4458a37f58f064cb)
- Generated by @azulus in [777e3664](https://github.com/getsentry/sentry-api-schema/commit/777e36641599cf795d45ed30c96536204e830b1d)

## 0.204.0

### Schema Updates

- Generated by @betegon in [234dc9d2](https://github.com/getsentry/sentry-api-schema/commit/234dc9d21538a467c23d9ed44e3bb69261e31970)

## 0.203.0

### Schema Updates

- Generated by @betegon in [7cd546a5](https://github.com/getsentry/sentry-api-schema/commit/7cd546a5a571955895dee15770bf3881b182ac12)

## 0.202.0

### Schema Updates

- Generated by @azulus in [44d190c7](https://github.com/getsentry/sentry-api-schema/commit/44d190c7a06899c0379400841d4c231d9e73b70a)

## 0.201.0

### Schema Updates

- Generated by @azulus in [119b9b80](https://github.com/getsentry/sentry-api-schema/commit/119b9b807c53e2c425c822b2fd4d9a216a4164b4)

## 0.200.0

### Schema Updates

- Generated by @azulus in [be1eb2f2](https://github.com/getsentry/sentry-api-schema/commit/be1eb2f2ec5bad3fd5d63c69f89d0c0a4e461c94)

## 0.199.0

### Schema Updates

- Generated by @shashjar in [262922be](https://github.com/getsentry/sentry-api-schema/commit/262922be6cdc32dd188e657cd44054d3d8d1d17d)

## 0.198.0

### Schema Updates

- Generated by @Abdkhan14 in [23c87181](https://github.com/getsentry/sentry-api-schema/commit/23c87181e4453fa5fa49746d3a93efbe9f0e1ebb)

## 0.197.0

### Schema Updates

- Generated by @azulus in [10fc1ff6](https://github.com/getsentry/sentry-api-schema/commit/10fc1ff6d60066ce5ca43fb330f77ccbb69efee7)

## 0.196.0

### Schema Updates

- Generated by @amy-chen23 in [3b890659](https://github.com/getsentry/sentry-api-schema/commit/3b890659237fec6348f7604de890793ac15a4292)

## 0.195.0

### Schema Updates

- Generated by @Zylphrex in [486e5203](https://github.com/getsentry/sentry-api-schema/commit/486e520354762f599bd0798a5fb9b572b680a4d4)

## 0.194.0

### Schema Updates

- Generated by @scttcper in [bf1a8e33](https://github.com/getsentry/sentry-api-schema/commit/bf1a8e333733fa3bdc1de2b93b74be2f5df02c56)

## 0.193.0

### New Features

- Normalize operationIds to short REST-conventional names by @betegon in [#75](https://github.com/getsentry/sentry-api-schema/pull/75)

## 0.192.0

### Schema Updates

- Generated by @azulus in [c4febf37](https://github.com/getsentry/sentry-api-schema/commit/c4febf37045004cfed14f83dcd19559a10f28a6c)

## 0.191.0

### Schema Updates

- Generated by @azulus in [f17aad80](https://github.com/getsentry/sentry-api-schema/commit/f17aad80aa2ef4e13f7a71d922172808d517f472)

## 0.190.0

### Schema Updates

- Generated by @Zylphrex in [c4d8139a](https://github.com/getsentry/sentry-api-schema/commit/c4d8139a4c37d76efb45458b2145be395e46fe78)

## 0.189.0

### Schema Updates

- Generated by @hobzcalvin in [f54f9118](https://github.com/getsentry/sentry-api-schema/commit/f54f91185950032b674f8c92594d25ec6020c4ac)

## 0.188.0

### Schema Updates

- Generated by @markstory in [25d28f97](https://github.com/getsentry/sentry-api-schema/commit/25d28f974ef0388e37fc2da39c07b4d98438b95c)

## 0.187.0

### Schema Updates

- Generated by @BYK in [eb16a505](https://github.com/getsentry/sentry-api-schema/commit/eb16a5054c40e7cdd17617134b12766fc0e33a9a)

## 0.186.0

### Schema Updates

- Generated by @JoshFerge in [98dc03bf](https://github.com/getsentry/sentry-api-schema/commit/98dc03bfd3340bd9ecd42555f33ac351484faa49)

## 0.185.0

### Schema Updates

- Generated by @NicoHinderling in [ac20a21b](https://github.com/getsentry/sentry-api-schema/commit/ac20a21bc371872777b07fab311afd74433ac8dc)

## 0.184.0

### Schema Updates

- Generated by @JoshFerge in [879d1391](https://github.com/getsentry/sentry-api-schema/commit/879d1391faf6d902710a0e7b5c3c5d3c0ed43806)

## 0.183.0

### Schema Updates

- Generated by @JoshFerge in [31f6dc68](https://github.com/getsentry/sentry-api-schema/commit/31f6dc680f73124130816625bae2bafcf83df009)

## 0.182.0

### Schema Updates

- Generated by @JoshFerge in [adcf15d7](https://github.com/getsentry/sentry-api-schema/commit/adcf15d7d60591d6f3e1deb2f1c3bcaba2960c09)

## 0.181.0

### Schema Updates

- Generated by @Christinarlong in [5f706b23](https://github.com/getsentry/sentry-api-schema/commit/5f706b2353f46a1bfb19348aedadd241a9f38ec8)

## 0.180.0

### Schema Updates

- Generated by @betegon in [3aeddbd4](https://github.com/getsentry/sentry-api-schema/commit/3aeddbd4dd8bb09e42979f3d21e2414f500aba69)

## 0.179.0

### Schema Updates

- Generated by @giovanni-guidini in [3f32c2d3](https://github.com/getsentry/sentry-api-schema/commit/3f32c2d30dbad26f9364e7382f5f23f3ec85328d)

## 0.178.0

### Schema Updates

- Generated by @NicoHinderling in [705e3a25](https://github.com/getsentry/sentry-api-schema/commit/705e3a25267bd514a5fe359b05fb0ee840dd6802)

## 0.177.0

### Schema Updates

- Generated by @saponifi3d in [217784cf](https://github.com/getsentry/sentry-api-schema/commit/217784cfc02423a9f5a22e5830327615a5c86cbc)

## 0.176.0

### Schema Updates

- Generated by @gricha in [b2f38563](https://github.com/getsentry/sentry-api-schema/commit/b2f385631e7dda12836332e89557fd84cbe7b368)

## 0.175.0

### Schema Updates

- Generated by @MathurAditya724 in [24594c7c](https://github.com/getsentry/sentry-api-schema/commit/24594c7cae71fd4d484976459fea2a4a71704347)

## 0.174.0

### Schema Updates

- Generated by @betegon in [b3b8e9e4](https://github.com/getsentry/sentry-api-schema/commit/b3b8e9e4194a39a37748d9f1723975ba8fd05036)

## 0.173.0

### Schema Updates

- Generated by @gricha in [554fda38](https://github.com/getsentry/sentry-api-schema/commit/554fda38787ada26828064347988b1c4e7780533)

## 0.172.0

### New Features

- (pagination) Export SdkResult type for consumer use by @sentry-junior in [#74](https://github.com/getsentry/sentry-api-schema/pull/74)

## 0.171.0

### New Features

- Add @sentry/api/browser entry point for cookie+CSRF auth by @betegon in [#73](https://github.com/getsentry/sentry-api-schema/pull/73)

## 0.170.0

### Schema Updates

- Generated by @gricha in [30ce22ed](https://github.com/getsentry/sentry-api-schema/commit/30ce22ed0cfd8a79768f8b0d260db30a0c535be8)

## 0.169.0

### Schema Updates

- Generated by @wedamija in [5819355c](https://github.com/getsentry/sentry-api-schema/commit/5819355cd1330a6ccdf741478615d63c125d621e)

## 0.168.0

### Schema Updates

- Generated by @cvxluo in [f0c18016](https://github.com/getsentry/sentry-api-schema/commit/f0c180169c12cf136a78ad11612d2470797fa69a)
- Generated by @cvxluo in [fe44d8ae](https://github.com/getsentry/sentry-api-schema/commit/fe44d8aeebeff67b78d166b39a54ef07c6f36581)

## 0.167.0

### Schema Updates

- Generated by @cvxluo in [c8065893](https://github.com/getsentry/sentry-api-schema/commit/c80658939a21207a84890c8226b45a46402ca4ec)

## 0.166.0

### Schema Updates

- Generated by @cvxluo in [e31a1858](https://github.com/getsentry/sentry-api-schema/commit/e31a18588746d15e5335e0f2c3182cf38ada8074)

## 0.165.0

### Schema Updates

- Generated by @cvxluo in [d7f3994c](https://github.com/getsentry/sentry-api-schema/commit/d7f3994c6a198feb545701fd8aa91e075dbe2382)

## 0.164.0

### Schema Updates

- Generated by @wedamija in [cdf4f7b5](https://github.com/getsentry/sentry-api-schema/commit/cdf4f7b5774b11cd65a8fa28898995237a128b99)

## 0.163.0

### Schema Updates

- Generated by @cvxluo in [728fefe7](https://github.com/getsentry/sentry-api-schema/commit/728fefe72478bb44d231fc20dd5117f8a1f9220e)

## 0.162.0

### Schema Updates

- Generated by @cvxluo in [10e73e4f](https://github.com/getsentry/sentry-api-schema/commit/10e73e4f48fc7fa9598302474868075e99b495be)

## 0.161.0

### Schema Updates

- Generated by @gricha in [2620a590](https://github.com/getsentry/sentry-api-schema/commit/2620a590a2f0ec08c159bc347d91b9095235b163)
- Generated by @cvxluo in [6f46eb74](https://github.com/getsentry/sentry-api-schema/commit/6f46eb742ff301bb35f1079d78a2c18f61b5a2b5)

## 0.160.0

### Schema Updates

- Generated by @cvxluo in [b3048dbe](https://github.com/getsentry/sentry-api-schema/commit/b3048dbe5fb4a809c5af8eb7cc6959c11230b6f3)

## 0.159.0

### Schema Updates

- Generated by @shruthilayaj in [b885c7ec](https://github.com/getsentry/sentry-api-schema/commit/b885c7ecce09e75b88e6d71c48f47c2daa20c290)

## 0.158.0

### Schema Updates

- Generated by @cvxluo in [1a3eebde](https://github.com/getsentry/sentry-api-schema/commit/1a3eebdea1cb54cc106b42f59fdfef811cad595f)
- Generated by @cvxluo in [14168745](https://github.com/getsentry/sentry-api-schema/commit/1416874550c98d2d35f2fc8300d3e85803a0e94b)
- Generated by @Christinarlong in [c257812f](https://github.com/getsentry/sentry-api-schema/commit/c257812f81154b34a2f92b08481679681563d2b2)

## 0.157.0

### Schema Updates

- Generated by @cvxluo in [50478be9](https://github.com/getsentry/sentry-api-schema/commit/50478be9ad1aad9f00d33c24cba18d4f12030f50)
- Generated by @cvxluo in [f230b5b3](https://github.com/getsentry/sentry-api-schema/commit/f230b5b301721903da9efc5dbce160c9c0f8d39e)

## 0.156.0

### Schema Updates

- Generated by @cvxluo in [c6044634](https://github.com/getsentry/sentry-api-schema/commit/c6044634adc23e497495b0e60be374be102f84eb)

## 0.155.0

### Schema Updates

- Generated by @giovanni-guidini in [30e3d113](https://github.com/getsentry/sentry-api-schema/commit/30e3d113214c33342a3855f7653a67de85673188)

## 0.154.0

### Schema Updates

- Generated by @cvxluo in [00ff1ca6](https://github.com/getsentry/sentry-api-schema/commit/00ff1ca6533b233980b8048c48aa7370a1caa086)

## 0.153.0

### Schema Updates

- Generated by @betegon in [33f43e54](https://github.com/getsentry/sentry-api-schema/commit/33f43e548c2670e9631f7d81a304565ec808cd31)

## 0.152.0

### Schema Updates

- Generated by @giovanni-guidini in [0608e1e8](https://github.com/getsentry/sentry-api-schema/commit/0608e1e84904504ec5bcb5aaf32a8720bd95d28b)

## 0.151.0

### Schema Updates

- Generated by @cvxluo in [1e2d8eb8](https://github.com/getsentry/sentry-api-schema/commit/1e2d8eb8165e6f38657d13b95acd74b687e04901)

## 0.150.0

### Schema Updates

- Generated by @cvxluo in [8ef8d769](https://github.com/getsentry/sentry-api-schema/commit/8ef8d769786034780cf9bdfd6af6926711e9d505)

## 0.149.0

### Schema Updates

- Generated by @cvxluo in [2e4e8f93](https://github.com/getsentry/sentry-api-schema/commit/2e4e8f93ce6ff45c441804617f1d5a85c5a35aea)

## 0.148.0

### Bug Fixes

- Remove dead alert-rules references after endpoint removal from spec by @MathurAditya724 in [#72](https://github.com/getsentry/sentry-api-schema/pull/72)

### Schema Updates

- Generated by @wedamija in [3864b92c](https://github.com/getsentry/sentry-api-schema/commit/3864b92c9eaf4e64ea0cd664f16ee7620e02b2d4)
- Generated by @ceorourke in [2abf56ce](https://github.com/getsentry/sentry-api-schema/commit/2abf56ceaaa4a215856adab447c216868f039a7b)
- Generated by @cvxluo in [cc045dac](https://github.com/getsentry/sentry-api-schema/commit/cc045dac899022ad99cd82cd6bc02dd7929f06f1)
- Generated by @betegon in [26fea313](https://github.com/getsentry/sentry-api-schema/commit/26fea31360987d6ba48b99555aa65499c433e5f6)
- Generated by @DominikB2014 in [66ef08bd](https://github.com/getsentry/sentry-api-schema/commit/66ef08bdeec92106e0b41bb6345b937de2595f06)
- Generated by @NicoHinderling in [ac5cdeb1](https://github.com/getsentry/sentry-api-schema/commit/ac5cdeb1bc4f72d627e6b510332da3baab8c41e2)
- Generated by @cvxluo in [45ea7ea0](https://github.com/getsentry/sentry-api-schema/commit/45ea7ea0c86be9cdc4adcd097c5ab5ad335d8dcb)
- Generated by @cvxluo in [914dd758](https://github.com/getsentry/sentry-api-schema/commit/914dd758157fe8c2bae99bffc4c60e991693d8b6)
- Generated by @chromy in [18c47391](https://github.com/getsentry/sentry-api-schema/commit/18c47391d28b9102b0d15223885c4f7b2a09a048)
- Generated by @markstory in [b44a28cc](https://github.com/getsentry/sentry-api-schema/commit/b44a28cc18f1f216c7d9ae65965981401a71ec8f)
- Generated by @cvxluo in [b947a460](https://github.com/getsentry/sentry-api-schema/commit/b947a460c44c21a6acdbf09a04b2d22a7815342c)
- Generated by @srest2021 in [4f15329a](https://github.com/getsentry/sentry-api-schema/commit/4f15329a45adf696b5b7df3bfb33dfce8c8dbefe)
- Generated by @srest2021 in [bce5d92a](https://github.com/getsentry/sentry-api-schema/commit/bce5d92a81c5c63bea311d695e4ee2e755df53c1)
- Generated by @markstory in [3234b7b0](https://github.com/getsentry/sentry-api-schema/commit/3234b7b07f00d7dcd18c1224185e09824b4795ef)
- Generated by @markstory in [d6bc0f58](https://github.com/getsentry/sentry-api-schema/commit/d6bc0f580ab6103e74e1d24a4c8fc476926c5575)
- Generated by @nsdeschenes in [8fb3d10f](https://github.com/getsentry/sentry-api-schema/commit/8fb3d10f77e5c41aa8738721722ddfb5b247760e)
- Generated by @runningcode in [8d801212](https://github.com/getsentry/sentry-api-schema/commit/8d801212ada12c7a99d0abb8331a5089b1d7ff58)
- Generated by @cmanallen in [29963830](https://github.com/getsentry/sentry-api-schema/commit/29963830b890bea3919b2b045495a3be0ec57715)
- Generated by @constantinius in [aedcfc1b](https://github.com/getsentry/sentry-api-schema/commit/aedcfc1b9eff8d7e61262a6ac2971f2b0f13d1e5)
- Generated by @gi0baro in [b7140b56](https://github.com/getsentry/sentry-api-schema/commit/b7140b56828d9f683ec5fe33fca3f50eadbe0063)
- Generated by @shellmayr in [cf0ef23b](https://github.com/getsentry/sentry-api-schema/commit/cf0ef23b24cd048010799fbd6a0ac5e142089ae0)
- Generated by @oioki in [9d439b85](https://github.com/getsentry/sentry-api-schema/commit/9d439b853085bb254bbfc6d846eb85bc63b6bc26)
- Generated by @gi0baro in [15de01cf](https://github.com/getsentry/sentry-api-schema/commit/15de01cf2bc71d906c08b97d7b878febd61b3f93)
- Generated by @vgrozdanic in [77930d26](https://github.com/getsentry/sentry-api-schema/commit/77930d26a2be7407dc80b7fea85bc333b7cd9263)
- Generated by @brendanhsentry in [284f0465](https://github.com/getsentry/sentry-api-schema/commit/284f0465a67bc8c36a3d3880e46199f65c17e698)
- Generated by @joshuarli in [7fd59372](https://github.com/getsentry/sentry-api-schema/commit/7fd593728976fce1faf7c415c043e4399db7ef59)
- Generated by @wedamija in [1b49e54d](https://github.com/getsentry/sentry-api-schema/commit/1b49e54da7bd104dbf4fef0415fb52b3b75f2873)
- Generated by @evanpurkhiser in [d2ab02f3](https://github.com/getsentry/sentry-api-schema/commit/d2ab02f38705417f0d290f9bc95a92ae148d1927)
- Generated by @evanpurkhiser in [6aaca1e2](https://github.com/getsentry/sentry-api-schema/commit/6aaca1e2d1833acb92ad977ce5306db2af77c06b)
- Generated by @ceorourke in [1a4d8677](https://github.com/getsentry/sentry-api-schema/commit/1a4d8677deb5ce07ed532346205934059a6a8959)
- Generated by @wedamija in [1ec649e2](https://github.com/getsentry/sentry-api-schema/commit/1ec649e212e6e13c17f978dc3f8056eee4ac4235)
- Generated by @wedamija in [bfd8da77](https://github.com/getsentry/sentry-api-schema/commit/bfd8da7743247df55670415d706c5344287b4c3f)
- Generated by @srest2021 in [518f8278](https://github.com/getsentry/sentry-api-schema/commit/518f82780188c943350f48f65093bf0d4818c873)
- Generated by @wedamija in [ec104b9e](https://github.com/getsentry/sentry-api-schema/commit/ec104b9e4aa4ba668e9076d0cf3b537ee978d0c8)
- Generated by @wedamija in [60cc06b8](https://github.com/getsentry/sentry-api-schema/commit/60cc06b8e77f6f22f459071585b1056e050f83ae)
- Generated by @JoshFerge in [d7ef67a2](https://github.com/getsentry/sentry-api-schema/commit/d7ef67a2eaca50d58797e8287e3c029b0e5a6c33)
- Generated by @wedamija in [b41d210a](https://github.com/getsentry/sentry-api-schema/commit/b41d210aa0dbb745f2e51cb530e2d8c73ba00cd0)
- Generated by @srest2021 in [314f9afe](https://github.com/getsentry/sentry-api-schema/commit/314f9afe62bcc90ac6b7901c2c961bb953c45b72)
- Generated by @tnt-sentry in [c41d0911](https://github.com/getsentry/sentry-api-schema/commit/c41d0911d2048feee4979263236143fefa832d2d)
- Generated by @cameroncooke in [1910b918](https://github.com/getsentry/sentry-api-schema/commit/1910b9181893770ca181b3f4c64087ef585bcc17)
- Generated by @ceorourke in [201de813](https://github.com/getsentry/sentry-api-schema/commit/201de81388ffb94ac555c6efb9229f84b93e89ad)
- Generated by @sentaur-athena in [926dffc6](https://github.com/getsentry/sentry-api-schema/commit/926dffc6a49048d1432f38f7b0dddc478d959977)
- Generated by @chromy in [2bbfa337](https://github.com/getsentry/sentry-api-schema/commit/2bbfa337f34595c8ce6ef9ec09f94bb1f99e89eb)
- Generated by @chromy in [956607cd](https://github.com/getsentry/sentry-api-schema/commit/956607cdd625b8cfdb8e1e85d82c0bae0ced7665)
- Generated by @ceorourke in [101264e7](https://github.com/getsentry/sentry-api-schema/commit/101264e72843a955bcdff23bad8820a77bdeebe7)
- Generated by @ceorourke in [1c897141](https://github.com/getsentry/sentry-api-schema/commit/1c8971412a8e6b68cac8d1035c5a6a584a2f5a88)
- Generated by @wmak in [b5522509](https://github.com/getsentry/sentry-api-schema/commit/b5522509aa1083a1c4879967215ff9f97b7b1e26)
- Generated by @NicoHinderling in [4d727be1](https://github.com/getsentry/sentry-api-schema/commit/4d727be1ea79676354f4242387b3645ac0e0dcf9)
- Generated by @NicoHinderling in [cf56ba8d](https://github.com/getsentry/sentry-api-schema/commit/cf56ba8dc0f77e4510679c7d7d21b72e955d61bb)
- Generated by @lynnagara in [4a768fbb](https://github.com/getsentry/sentry-api-schema/commit/4a768fbbffd45aa3d12e54be561df5c321ca177d)
- Generated by @NicoHinderling in [4b11aada](https://github.com/getsentry/sentry-api-schema/commit/4b11aada2da98103e8440d1ff410c84dbdc9c0cc)
- Generated by @ceorourke in [a6d2ac43](https://github.com/getsentry/sentry-api-schema/commit/a6d2ac432fc4a4aafa4910218b9a20771539c680)
- Generated by @ceorourke in [08675566](https://github.com/getsentry/sentry-api-schema/commit/086755668deb55e81b88cc82cc5aec421009be2b)

## 0.147.0

### Schema Updates

- Generated by @leeandher in [59279fd4](https://github.com/getsentry/sentry-api-schema/commit/59279fd485113177fdc405c9d988ac3d145a0427)

## 0.146.0

### Schema Updates

- Generated by @bcoe in [a9cfc3e8](https://github.com/getsentry/sentry-api-schema/commit/a9cfc3e80c6cbab658ae71ab3fee4df0f1ba2113)

## 0.145.0

### Schema Updates

- Generated by @Christinarlong in [7c2238e9](https://github.com/getsentry/sentry-api-schema/commit/7c2238e9cb59726d416b7f5bf5b75c46f20a73cc)
- Generated by @dcramer in [8e500c2c](https://github.com/getsentry/sentry-api-schema/commit/8e500c2c8c8944323c64f3536c4a30a6e36c8d5c)

## 0.144.0

### Schema Updates

- Generated by @wedamija in [d389e976](https://github.com/getsentry/sentry-api-schema/commit/d389e976790cf44cf1278ce8df07136fc6c71f65)

## 0.143.0

### Schema Updates

- Generated by @DominikB2014 in [b7615211](https://github.com/getsentry/sentry-api-schema/commit/b76152115f2d47bd4f7ddd874971d19f86e44ee3)

## 0.142.0

### Schema Updates

- Generated by @wmak in [40881314](https://github.com/getsentry/sentry-api-schema/commit/408813148092d1b7b2913dce84a0d09cc346cab3)

## 0.141.0

### New Features

- Add auto-generated Zod schemas via Hey API plugin by @MathurAditya724 in [#70](https://github.com/getsentry/sentry-api-schema/pull/70)

## 0.140.0

### Schema Updates

- Generated by @lynnagara in [9bb5726a](https://github.com/getsentry/sentry-api-schema/commit/9bb5726a5c1455e9e4ab365028f4767235662466)

## 0.139.0

### Schema Updates

- Generated by @wedamija in [f55ca51f](https://github.com/getsentry/sentry-api-schema/commit/f55ca51fd2bc28cf9c4228feedc6690d83f50aff)

## 0.138.0

### Schema Updates

- Generated by @wedamija in [d11c767c](https://github.com/getsentry/sentry-api-schema/commit/d11c767c5cb642a9c3e4d61c38257d2e351ff36d)

## 0.137.0

### Schema Updates

- Generated by @lynnagara in [377be5dc](https://github.com/getsentry/sentry-api-schema/commit/377be5dc9595f7af963112e3b5228fd49304a938)

## 0.136.0

### Schema Updates

- Generated by @Christinarlong in [fce91444](https://github.com/getsentry/sentry-api-schema/commit/fce914449a7ffff4b3e7b01351cd6655b376f06e)

## 0.135.0

### Schema Updates

- Generated by @kcons in [e97bd7d6](https://github.com/getsentry/sentry-api-schema/commit/e97bd7d6a753a060e3405d891bea12fda8ec76b2)

## 0.134.0

### Schema Updates

- Generated by @markstory in [e917886f](https://github.com/getsentry/sentry-api-schema/commit/e917886fb925564551cf7b851e51602a866ae941)

## 0.133.0

### New Features

- Auto-generate typed pagination wrappers per operation by @MathurAditya724 in [#69](https://github.com/getsentry/sentry-api-schema/pull/69)

## 0.132.0

### Schema Updates

- Generated by @kcons in [accac8ce](https://github.com/getsentry/sentry-api-schema/commit/accac8ce9295d18d3a0997ff50fdba35ea94093b)

## 0.131.0

### Schema Updates

- Generated by @MathurAditya724 in [3238293f](https://github.com/getsentry/sentry-api-schema/commit/3238293f613d7828ac6c74557f757c5271691213)

## 0.130.0

### Schema Updates

- Generated by @Christinarlong in [b702b08a](https://github.com/getsentry/sentry-api-schema/commit/b702b08a16d366fcc92b00f12a1a1b7487281220)

## 0.129.0

### Schema Updates

- Generated by @cameroncooke in [529d3f90](https://github.com/getsentry/sentry-api-schema/commit/529d3f90ec0d8da99af69d439f235c88b5baf75f)

## 0.128.0

### Schema Updates

- Generated by @dashed in [7db74b7c](https://github.com/getsentry/sentry-api-schema/commit/7db74b7cd425ff16e1ee6f78f95f97fab55dd474)

## 0.127.0

### Schema Updates

- Generated by @evanpurkhiser in [8d150ba3](https://github.com/getsentry/sentry-api-schema/commit/8d150ba3891898ecb07cc664d577897c478e5618)

## 0.126.0

### Schema Updates

- Generated by @wedamija in [ce7949e8](https://github.com/getsentry/sentry-api-schema/commit/ce7949e8a88f0149db303a285bedc7cfa92314a7)

## 0.125.0

### Schema Updates

- Generated by @Christinarlong in [bc07865a](https://github.com/getsentry/sentry-api-schema/commit/bc07865a03a2dac95cde2faccbce05474c61ff33)

## 0.124.0

### Schema Updates

- Generated by @trevor-e in [dfb90419](https://github.com/getsentry/sentry-api-schema/commit/dfb904198ec92029e14e1a805489137610fc7bc4)

## 0.123.0

### Schema Updates

- Generated by @dashed in [c54c780a](https://github.com/getsentry/sentry-api-schema/commit/c54c780ab89c354bb1504ba1b591d87dc6b56f10)

## 0.122.0

### Schema Updates

- Generated by @lcian in [c49327e3](https://github.com/getsentry/sentry-api-schema/commit/c49327e33ad921ca5e121b8d4a17f11aa004b966)

## 0.121.0

### Schema Updates

- Generated by @evanpurkhiser in [abed394a](https://github.com/getsentry/sentry-api-schema/commit/abed394ad3f792210f71ee563527b776fd849a45)

## 0.120.0

### Schema Updates

- Generated by @mtopo27 in [bb46a4fc](https://github.com/getsentry/sentry-api-schema/commit/bb46a4fc6f63a5aa800ab7d7e3dfb5c564ad6fa2)

## 0.119.0

### Schema Updates

- Generated by @leeandher in [957842bc](https://github.com/getsentry/sentry-api-schema/commit/957842bca05b8e95017d8682031becbae09bd5ad)

## 0.118.0

### Schema Updates

- Generated by @markstory in [d8f47e0e](https://github.com/getsentry/sentry-api-schema/commit/d8f47e0e1d09a7da6dd2b1aadb51ce42c1968d92)
- Generated by @getsentry-bot in [a2fec77c](https://github.com/getsentry/sentry-api-schema/commit/a2fec77c17ed9703c28e23739c625562ab0ba079)

## 0.117.0

### Schema Updates

- Generated by @lcian in [5da84a22](https://github.com/getsentry/sentry-api-schema/commit/5da84a224837737c1c4254c492a4b078833a8e60)

## 0.116.0

### Schema Updates

- Generated by @BYK in [06f4849f](https://github.com/getsentry/sentry-api-schema/commit/06f4849fb20fc3740be9be01f3fda10ac44b5063)

## 0.115.1

### Internal Changes

- Rewrite README and add npm keywords for discoverability by @MathurAditya724 in [#68](https://github.com/getsentry/sentry-api-schema/pull/68)

## 0.115.0

### Schema Updates

- Generated by @BYK in [0fa9d36f](https://github.com/getsentry/sentry-api-schema/commit/0fa9d36f860f65d2ecb92659380c485b4556359d)

## 0.114.0

### Schema Updates

- Generated by @gggritso in [56b8b477](https://github.com/getsentry/sentry-api-schema/commit/56b8b477bbd536bee7e9cb6ca8de8824696ff0db)
- Generated by @Christinarlong in [f1de8569](https://github.com/getsentry/sentry-api-schema/commit/f1de85692a171cc0dc0a6a4b510544196fcc287d)
- Generated by @cvxluo in [126d32a5](https://github.com/getsentry/sentry-api-schema/commit/126d32a5bdf2f28a18d5b9b94804f78bd8d382cd)
- Generated by @michelletran-sentry in [857f8f57](https://github.com/getsentry/sentry-api-schema/commit/857f8f5713c8fbc2f6df7b0062612e47aed30a47)
- Generated by @wedamija in [6380ecfb](https://github.com/getsentry/sentry-api-schema/commit/6380ecfbde57af12a75e7bc295e9246dab663de1)
- Generated by @mrduncan in [94da5787](https://github.com/getsentry/sentry-api-schema/commit/94da57874e19d6c76da9906c6cdf49b0531b233b)
- Generated by @chromy in [80744323](https://github.com/getsentry/sentry-api-schema/commit/807443232e1539684c05d2cdd5482329e865ebc7)
- Generated by @markstory in [69504879](https://github.com/getsentry/sentry-api-schema/commit/69504879a178559a611dfde3771c309bc29f7203)
- Generated by @BYK in [77d1114e](https://github.com/getsentry/sentry-api-schema/commit/77d1114ef288a0340fc21b579fed904ea1aa9763)
- Generated by @chromy in [2000bb6a](https://github.com/getsentry/sentry-api-schema/commit/2000bb6a2ac41397e3fc815ce34a418669b6628f)
- Generated by @nsdeschenes in [c1c94182](https://github.com/getsentry/sentry-api-schema/commit/c1c941821c1e43ad6afb2b02b114480d1ab6e961)
- Generated by @sergical in [3942b872](https://github.com/getsentry/sentry-api-schema/commit/3942b872c0c2a25aece567c785c3714c44899ef4)
- Generated by @skaasten in [2387cb01](https://github.com/getsentry/sentry-api-schema/commit/2387cb01a102591051b2068d7fc9d89271bc1b96)
- Generated by @skaasten in [575e9bf1](https://github.com/getsentry/sentry-api-schema/commit/575e9bf1ec925c6edc7530420f91072111c81d04)
- Generated by @chromy in [1298355c](https://github.com/getsentry/sentry-api-schema/commit/1298355c00686f5ecdfa0c5ff1154c7b2bd079c3)
- Generated by @alexsohn1126 in [686ebd2a](https://github.com/getsentry/sentry-api-schema/commit/686ebd2ad6059b2a08d7936d0bcd821da10b2b94)
- Generated by @wedamija in [c1ff9e4a](https://github.com/getsentry/sentry-api-schema/commit/c1ff9e4aa7846735dc8716602c846e9f35637ece)
- Generated by @evanpurkhiser in [e39e1b71](https://github.com/getsentry/sentry-api-schema/commit/e39e1b7140c0a6a0c9f803bd9faa5d4edef1641b)
- Generated by @skaasten in [95fb9d86](https://github.com/getsentry/sentry-api-schema/commit/95fb9d8695eec4966828147c630a346501053bb4)
- Generated by @srest2021 in [cf761a8f](https://github.com/getsentry/sentry-api-schema/commit/cf761a8fb48bc56c1f9cbe49f25bf001800e39da)
- Generated by @geoffg-sentry in [30d25325](https://github.com/getsentry/sentry-api-schema/commit/30d2532588ec803422c0c2ad00ea2b618da552a7)
- Generated by @cmanallen in [93344065](https://github.com/getsentry/sentry-api-schema/commit/9334406514e3f77f1199ad4c6c968e3c5bc7e4c4)
- Generated by @lynnagara in [1de2adbc](https://github.com/getsentry/sentry-api-schema/commit/1de2adbc989939eb81893ffce7fed5a5e5bf2b83)
- Generated by @JoshFerge in [4c69fc3e](https://github.com/getsentry/sentry-api-schema/commit/4c69fc3e332668b6480c78a9a7cdf0c417ddd317)

## 0.112.1

### Internal Changes

- Sync rpc_method_schema for optional user by @geoffg-sentry in [#66](https://github.com/getsentry/sentry-api-schema/pull/66)

## 0.112.0

### Schema Updates

- Generated by @trevor-e in [7f9f1978](https://github.com/getsentry/sentry-api-schema/commit/7f9f1978b163229ed5511625747e397d776d17c1)

## 0.111.0

### Schema Updates

- Generated by @lynnagara in [f7ea21af](https://github.com/getsentry/sentry-api-schema/commit/f7ea21af981d786ce0059eea4e6a0d839ab6a4ab)

### Other

- Add user in sentry_app_region for external issues by @geoffg-sentry in [#65](https://github.com/getsentry/sentry-api-schema/pull/65)

## 0.110.0

### Schema Updates

- Generated by @cvxluo in [98154a7c](https://github.com/getsentry/sentry-api-schema/commit/98154a7cc96d62f32ade498ba98074c4682f42ae)

## 0.109.0

### Schema Updates

- Generated by @NicoHinderling in [f94ae8cf](https://github.com/getsentry/sentry-api-schema/commit/f94ae8cfed0c2bcd6c012b7a0bb03fb6497c8179)

## 0.108.0

### Schema Updates

- Generated by @ceorourke in [23e17bf4](https://github.com/getsentry/sentry-api-schema/commit/23e17bf41304f3dfced3eacdb3e8ac41f13b6287)

## 0.107.0

### Schema Updates

- Generated by @cvxluo in [fc78ced6](https://github.com/getsentry/sentry-api-schema/commit/fc78ced625e0203b2103e77df2fc064caafe73ec)

## 0.106.0

### Schema Updates

- Generated by @brendanhsentry in [b106062f](https://github.com/getsentry/sentry-api-schema/commit/b106062f048b32dc79eb1faeddacc17fc8b73098)

## 0.105.0

### Schema Updates

- Generated by @wedamija in [0017e1d9](https://github.com/getsentry/sentry-api-schema/commit/0017e1d955ce9ecf6d93ec4e60b450b1b1c8d594)

## 0.104.0

### Schema Updates

- Generated by @getsentry-bot in [fba8b6d9](https://github.com/getsentry/sentry-api-schema/commit/fba8b6d9e38dfdfeebd93125ee9e9841be6dc80c)

## 0.103.0

### Schema Updates

- Generated by @wedamija in [6cce6fda](https://github.com/getsentry/sentry-api-schema/commit/6cce6fda8341b041aac959e6ac574afb5e82f118)

## 0.102.0

### Schema Updates

- Generated by @ceorourke in [ed0270ff](https://github.com/getsentry/sentry-api-schema/commit/ed0270ff365ad1500e9014cb40a0b1f25007e689)

## 0.101.0

### Schema Updates

- Generated by @evanpurkhiser in [e95d8bbd](https://github.com/getsentry/sentry-api-schema/commit/e95d8bbd116636ec99cf1acd3e5447d349b3f2e8)

## 0.100.0

### Schema Updates

- Generated by @lynnagara in [3c5ec0e5](https://github.com/getsentry/sentry-api-schema/commit/3c5ec0e51dd7641c44a56d10027c3a09a266966d)

## 0.99.0

### Schema Updates

- Generated by @ceorourke in [0ae08795](https://github.com/getsentry/sentry-api-schema/commit/0ae08795e09915f1b18e26ff0a9b72de1fe93e3b)

## 0.98.0

### Schema Updates

- Generated by @ceorourke in [ee34d268](https://github.com/getsentry/sentry-api-schema/commit/ee34d268ce4d0b03d8f35a25b607cf78e0567a23)

## 0.97.0

### Schema Updates

- Generated by @leeandher in [92876c2c](https://github.com/getsentry/sentry-api-schema/commit/92876c2cc190ca0d7852c49964613dd6fa6a9194)

## 0.96.0

### Schema Updates

- Generated by @ceorourke in [0d13a894](https://github.com/getsentry/sentry-api-schema/commit/0d13a894e13fc2105b4ccbd02c42df6fdf4d0360)

## 0.95.0

### Schema Updates

- Generated by @NicoHinderling in [60192733](https://github.com/getsentry/sentry-api-schema/commit/6019273307d622a275b284553db9ef9962d7d088)

## 0.94.0

### Schema Updates

- Generated by @ceorourke in [fefced22](https://github.com/getsentry/sentry-api-schema/commit/fefced224b55c3dc6fbb12d79cf78c800beaa251)

## 0.93.0

### Schema Updates

- Generated by @sehr-m in [defc9822](https://github.com/getsentry/sentry-api-schema/commit/defc98225e09e76f8dc0160ee6e939675448807a)

## 0.92.0

### Schema Updates

- Generated by @NicoHinderling in [61820a3e](https://github.com/getsentry/sentry-api-schema/commit/61820a3e367fbba775c08bf075e6304b05a78ca6)

## 0.91.0

### Schema Updates

- Generated by @cvxluo in [3fbe69e3](https://github.com/getsentry/sentry-api-schema/commit/3fbe69e337c22dd0398c4ba14ed0b6488c9b3f26)

## 0.90.0

### Schema Updates

- Generated by @wmak in [9893249d](https://github.com/getsentry/sentry-api-schema/commit/9893249d4138a3063f6c8aff3c0b583c830c5c70)

## 0.89.0

### Schema Updates

- Generated by @srest2021 in [b758ba21](https://github.com/getsentry/sentry-api-schema/commit/b758ba2169b84e1a1da12dc5e6da5a8a5904e94d)

## 0.88.0

### Schema Updates

- Generated by @mujacica in [5e016e65](https://github.com/getsentry/sentry-api-schema/commit/5e016e65d4087320f2cfbd32790ee49bc2c78493)

## 0.87.0

### Schema Updates

- Generated by @ceorourke in [d007bdab](https://github.com/getsentry/sentry-api-schema/commit/d007bdabe9700817b017b4c2d48c855f0e89880a)

## 0.86.0

### Schema Updates

- Generated by @Zylphrex in [b9c72fac](https://github.com/getsentry/sentry-api-schema/commit/b9c72fac6a2e492f7b6be63a14b959b88472881b)

## 0.85.0

### Schema Updates

- Generated by @lynnagara in [06927fd1](https://github.com/getsentry/sentry-api-schema/commit/06927fd159aa82f5e91b7d7acc28c1369fc67881)

## 0.84.0

### Schema Updates

- Generated by @lynnagara in [49da30ff](https://github.com/getsentry/sentry-api-schema/commit/49da30ffd2625da1c355e09aa53275b32134839e)

## 0.83.0

### Schema Updates

- Generated by @billyvg in [9cc2ef2c](https://github.com/getsentry/sentry-api-schema/commit/9cc2ef2cf4b1977fed26c15cfcf29facdcf3aeff)

## 0.82.0

### Schema Updates

- Generated by @ceorourke in [0321a386](https://github.com/getsentry/sentry-api-schema/commit/0321a3866e1f1db3558ecab67f364778699bbfa6)

## 0.81.0

### Schema Updates

- Generated by @evanpurkhiser in [2d0be45a](https://github.com/getsentry/sentry-api-schema/commit/2d0be45adab5fe42731bc1d19fe76e586fc9f26b)

## 0.80.1

### Bug Fixes

- (workflow) Replace `getSantry` with dedicated GH app for api schema workflow by @Jeffreyhung in [#64](https://github.com/getsentry/sentry-api-schema/pull/64)

## 0.80.0

### Schema Updates

- Generated by @cameroncooke in [280c69e3](https://github.com/getsentry/sentry-api-schema/commit/280c69e3c96daf58c2649f3046e0e12e69d350ee)

## 0.79.0

### Schema Updates

- Generated by @Zylphrex in [8307b8c1](https://github.com/getsentry/sentry-api-schema/commit/8307b8c1050e2737020182c836e897b7d7f0dd13)

## 0.78.0

### Schema Updates

- Generated by @sentaur-athena in [f33abbac](https://github.com/getsentry/sentry-api-schema/commit/f33abbac539453af90e36ba14dce8550d817bd8b)

## 0.77.0

### Schema Updates

- Generated by @Mihir-Mavalankar in [4a0e6e33](https://github.com/getsentry/sentry-api-schema/commit/4a0e6e33a48f3330ea0fadd0fa042385af1aae92)

## 0.76.1

### Internal Changes

- Pin GitHub Actions to full-length commit SHAs by @joshuarli in [#62](https://github.com/getsentry/sentry-api-schema/pull/62)

## 0.76.0

### Schema Updates

- Generated by @cvxluo in [6ad2383a](https://github.com/getsentry/sentry-api-schema/commit/6ad2383a3245ebb81d58bdaf22dc93f254e6fc72)

## 0.75.0

### Schema Updates

- Generated by @lynnagara in [57b79920](https://github.com/getsentry/sentry-api-schema/commit/57b799205acd9625bc19ee13b2e64c89ee3cc927)

## 0.74.0

### Schema Updates

- Generated by @lynnagara in [f8966f87](https://github.com/getsentry/sentry-api-schema/commit/f8966f87c2949b441265ed7ed68c3e147b01b29f)

## 0.73.0

### Schema Updates

- Generated by @wmak in [00a87c37](https://github.com/getsentry/sentry-api-schema/commit/00a87c37f4fa774905dedf7d9337ab8424956231)

## 0.72.0

### Schema Updates

- Generated by @ceorourke in [4ef766a4](https://github.com/getsentry/sentry-api-schema/commit/4ef766a4a9285f5ac4949ae2142171fb989c350a)

## 0.71.0

### Schema Updates

- Generated by @lynnagara in [0259ad9a](https://github.com/getsentry/sentry-api-schema/commit/0259ad9aa394be67d7ca060db3b4dd914264a777)

## 0.70.0

### Schema Updates

- Generated by @ajay-sentry in [242bf123](https://github.com/getsentry/sentry-api-schema/commit/242bf1238abd0dede5bae09d2e2d908ecf15b51d)

## 0.69.0

### Schema Updates

- Generated by @ryan953 in [a8cf557f](https://github.com/getsentry/sentry-api-schema/commit/a8cf557f41f64abe89e986f02d86c924d159390b)

## 0.68.0

### Schema Updates

- Generated by @lynnagara in [232252c4](https://github.com/getsentry/sentry-api-schema/commit/232252c4bf73195a9d29a87672aef5144f5fa2df)

## 0.67.0

### Schema Updates

- Generated by @lynnagara in [2ae1bf56](https://github.com/getsentry/sentry-api-schema/commit/2ae1bf56ccf758cd0738b7a2c4230ef64a3651e7)

## 0.66.0

### Schema Updates

- Generated by @geoffg-sentry in [70ca122f](https://github.com/getsentry/sentry-api-schema/commit/70ca122fd63ece6d66e11ef70fc45dfa51a034e1)

## 0.65.0

### Schema Updates

- Generated by @ceorourke in [0b092d06](https://github.com/getsentry/sentry-api-schema/commit/0b092d068263964765bc5d5bf68e038830c84312)

## 0.64.0

### Schema Updates

- Generated by @lynnagara in [783fcbad](https://github.com/getsentry/sentry-api-schema/commit/783fcbadad3199a0a6fdc38ed7afbc471b81bb60)

## 0.63.0

### Schema Updates

- Generated by @wedamija in [a462fde0](https://github.com/getsentry/sentry-api-schema/commit/a462fde062a5ab90ada6e9416246b45277d5e256)

## 0.62.0

### Schema Updates

- Generated by @scttcper in [856d8a93](https://github.com/getsentry/sentry-api-schema/commit/856d8a930d4078c5c8bff64da8121d34a14176af)

## 0.61.0

### Schema Updates

- Generated by @lynnagara in [3987d5eb](https://github.com/getsentry/sentry-api-schema/commit/3987d5eb3a0d3a2f433e7656e28e79830fb0efdd)

## 0.60.0

### Schema Updates

- Generated by @sentry-release-bot[bot] in [5aa8bd7e](https://github.com/getsentry/sentry-api-schema/commit/5aa8bd7e1e9cea540dad51e4bda4febf9e1d2e63)
- Generated by @lynnagara in [3ada0722](https://github.com/getsentry/sentry-api-schema/commit/3ada072206640f535d89016c2ca1c288a3ab8664)

## 0.59.0

### Schema Updates

- Generated by @lynnagara in [ae0f57da](https://github.com/getsentry/sentry-api-schema/commit/ae0f57dac0e57dd195de2d8322b40486fe7ed59b)

## 0.58.0

### Schema Updates

- Generated by @romtsn in [89dd523c](https://github.com/getsentry/sentry-api-schema/commit/89dd523c4b98f645162831e256738b7b1a6d1c3a)

## 0.57.0

### Schema Updates

- Generated by @lynnagara in [3e660fef](https://github.com/getsentry/sentry-api-schema/commit/3e660fefddec85de95a54700150dc3aabf718e12)

## 0.56.0

### Schema Updates

- Generated by @lynnagara in [96182d4d](https://github.com/getsentry/sentry-api-schema/commit/96182d4dac8cb361c5215c4eb17af5554224b977)

## 0.55.0

### Schema Updates

- Generated by @ceorourke in [47472cd2](https://github.com/getsentry/sentry-api-schema/commit/47472cd2e7efae144c35c07f16182c3f334551a5)

## 0.54.0

### Schema Updates

- Generated by @lynnagara in [5d0f31cc](https://github.com/getsentry/sentry-api-schema/commit/5d0f31cc6b28159aff0eadf93422258fa2a20c9f)

## 0.53.0

### Schema Updates

- Generated by @lynnagara in [58824592](https://github.com/getsentry/sentry-api-schema/commit/58824592d837e7f2490d96e7b33ebef4199d5092)

## 0.52.0

### Schema Updates

- Generated by @nsdeschenes in [97036d71](https://github.com/getsentry/sentry-api-schema/commit/97036d712de41fbfecb85b87213e3d69fea9f2c9)

## 0.51.0

### Schema Updates

- Generated by @lynnagara in [a627e281](https://github.com/getsentry/sentry-api-schema/commit/a627e2813d9d35f69fede87d1af5095a878b0f21)

## 0.50.0

### Schema Updates

- Generated by @lynnagara in [5b826217](https://github.com/getsentry/sentry-api-schema/commit/5b826217e7d84313aa93a7fd2257704d796b9d9e)

## 0.49.0

### Schema Updates

- Generated by @getsentry-bot in [8cfb7b4f](https://github.com/getsentry/sentry-api-schema/commit/8cfb7b4fde51c01efe706e5012546cfe6167dde1)

## 0.48.0

### Schema Updates

- Generated by @nsdeschenes in [868c57a3](https://github.com/getsentry/sentry-api-schema/commit/868c57a3696e59f57702129db19a90b94f1d394a)

## 0.47.0

### Schema Updates

- Generated by @lynnagara in [acab8df5](https://github.com/getsentry/sentry-api-schema/commit/acab8df5bc3f6ab6b35a6dda3209090ddba5b77b)

## 0.46.0

### Schema Updates

- Generated by @lynnagara in [dd7331fd](https://github.com/getsentry/sentry-api-schema/commit/dd7331fdb2f004d3f6d8611db350650588a859e2)

## 0.45.0

### Schema Updates

- Generated by @jaydgoss in [77e743f1](https://github.com/getsentry/sentry-api-schema/commit/77e743f108c50d5a9e73b11e07541f82c7de0f55)

## 0.44.0

### Schema Updates

- Generated by @chromy in [e3c8c4ad](https://github.com/getsentry/sentry-api-schema/commit/e3c8c4ad7678e284375ddfbdfd036f2b9c052358)

## 0.43.0

### Schema Updates

- Generated by @DominikB2014 in [ddda9506](https://github.com/getsentry/sentry-api-schema/commit/ddda95066e1e5469719906060605f9fec04010e5)

## 0.42.0

### Schema Updates

- Generated by @lynnagara in [512ff337](https://github.com/getsentry/sentry-api-schema/commit/512ff337a53eccb33dc1540c5651dd233620e007)
- Generated by @cvxluo in [f6b55301](https://github.com/getsentry/sentry-api-schema/commit/f6b553010e679578df9b66a404ef59e366fa1d5c)

## 0.41.0

### Schema Updates

- Generated by @NicoHinderling in [bba35ef5](https://github.com/getsentry/sentry-api-schema/commit/bba35ef53f45a42153aa0aa1d9a92d7823a6ee4b)

## 0.40.0

### Schema Updates

- Generated by @gggritso in [93dbd292](https://github.com/getsentry/sentry-api-schema/commit/93dbd292c09f9794116eed89ec13e8f0ba8e9e48)

## 0.39.0

### Schema Updates

- Generated by @edwardgou-sentry in [fec833de](https://github.com/getsentry/sentry-api-schema/commit/fec833de5cd7e514271ec476a242aca162c1aa1d)
- Generated by @cmanallen in [6b2199fa](https://github.com/getsentry/sentry-api-schema/commit/6b2199fa519360736449b8fb2ab3a34201bf3162)

## 0.38.0

### Schema Updates

- Generated by @runningcode in [6000febd](https://github.com/getsentry/sentry-api-schema/commit/6000febd6825022a5f030384048acd8bb405fdf0)

## 0.37.0

### Schema Updates

- Generated by @cvxluo in [8896fca1](https://github.com/getsentry/sentry-api-schema/commit/8896fca1fbb8ffd08864bfe4f2279c7e4e25f7e7)

## 0.36.0

### Schema Updates

- Generated by @ryan953 in [4e8b36f2](https://github.com/getsentry/sentry-api-schema/commit/4e8b36f21ed897f71318345492681a7c416234a0)

## 0.35.0

### Schema Updates

- Generated by @ceorourke in [39a11fc9](https://github.com/getsentry/sentry-api-schema/commit/39a11fc9bf8132832790ae5e4a02707582832eca)

## 0.34.0

### Schema Updates

- Generated by @lynnagara in [64da383a](https://github.com/getsentry/sentry-api-schema/commit/64da383ad79df2bb8e0846dd6fdd6f757dfb366f)

## 0.33.0

### Schema Updates

- Generated by @Christinarlong in [016cb713](https://github.com/getsentry/sentry-api-schema/commit/016cb713460f585d3f59a2ef4c9af3a381f74365)

## 0.32.0

### Schema Updates

- Generated by @vaind in [8e0baa7d](https://github.com/getsentry/sentry-api-schema/commit/8e0baa7df20a15cf3e6006635671bd895b201c34)

## 0.31.0

### Schema Updates

- Generated by @lynnagara in [a7505c15](https://github.com/getsentry/sentry-api-schema/commit/a7505c151bc0cf089cf334346de38d4ff3a0056c)

## 0.30.0

### Schema Updates

- Generated by @phacops in [b99c9c5a](https://github.com/getsentry/sentry-api-schema/commit/b99c9c5adf4ca99252b32aa27285d84f230a9e7e)

## 0.29.0

### Schema Updates

- Generated by @aliu39 in [9c6d9675](https://github.com/getsentry/sentry-api-schema/commit/9c6d9675d8c13ec474083dd3cdb793c6f2a69383)

## 0.28.0

### Schema Updates

- Generated by @cvxluo in [b02b0fc7](https://github.com/getsentry/sentry-api-schema/commit/b02b0fc72d6cd844ace73aa326582f921bd50bce)

## 0.27.0

### Schema Updates

- Generated by @nikkikapadia in [88204cb6](https://github.com/getsentry/sentry-api-schema/commit/88204cb66c9122824eee7dfb3aad7e5622273424)

## 0.26.0

### Schema Updates

- Generated by @runningcode in [fe5f26b7](https://github.com/getsentry/sentry-api-schema/commit/fe5f26b7e4b83f431de9971b8e181314ced1c5b2)

## 0.25.0

### Schema Updates

- Generated by @gggritso in [882b021b](https://github.com/getsentry/sentry-api-schema/commit/882b021b3db90e72332b90c3907d3086399038e4)

## 0.24.0

### Schema Updates

- Generated by @nikkikapadia in [ccda1d45](https://github.com/getsentry/sentry-api-schema/commit/ccda1d45419a20e7203ebe713e8e513170049d6a)

## 0.23.0

### Schema Updates

- Generated by @priscilawebdev in [542962a4](https://github.com/getsentry/sentry-api-schema/commit/542962a418e0c36fd99f201d67191bccc4055d71)

## 0.22.0

### Schema Updates

- Generated by @trevor-e in [e46e28d6](https://github.com/getsentry/sentry-api-schema/commit/e46e28d6bb1002b12662b42ac7ace71488abe14c)

## 0.21.0

### Schema Updates

- Generated by @markstory in [ad4494b0](https://github.com/getsentry/sentry-api-schema/commit/ad4494b0b154dd5dfa67496fff2bbf109bc02866)

## 0.20.0

### New Features

- Bundle pagination utilities into the SDK entry point by @MathurAditya724 in [#61](https://github.com/getsentry/sentry-api-schema/pull/61)

## 0.19.0

### Schema Updates

- Generated by @MathurAditya724 in [92e4da4e](https://github.com/getsentry/sentry-api-schema/commit/92e4da4e9c55817f4823d2e46cde486733f81778)

## 0.18.0

### Schema Updates

- Generated by @souredoutlook in [0319696c](https://github.com/getsentry/sentry-api-schema/commit/0319696cabf1b91c2fdc69747b19cef56877aa43)

## 0.17.0

### Schema Updates

- Generated by @NicoHinderling in [508ff446](https://github.com/getsentry/sentry-api-schema/commit/508ff446e1d2fd83e0073a0f6edbb6230e033476)

## 0.16.0

### Schema Updates

- Generated by @NicoHinderling in [c4000718](https://github.com/getsentry/sentry-api-schema/commit/c40007183d071d4ef28a886be883697cc4fde251)

## 0.15.0

### Schema Updates

- Generated by @trevor-e in [b086900e](https://github.com/getsentry/sentry-api-schema/commit/b086900e82afcc3b208167de1b913ccfd508ea44)

## 0.14.0

- Generated by @mtopo27 in [76e2909c](https://github.com/getsentry/sentry-api-schema/commit/76e2909c80773ff6e45a05ef0963a10ce3ae9465)

## 0.13.0

- Generated by @trevor-e in [76d8cb49](https://github.com/getsentry/sentry-api-schema/commit/76d8cb490ded8ab770d83bc49abdd2c2700fd292)

## 0.12.0

- Generated by @billyvg in [de4e52a4](https://github.com/getsentry/sentry-api-schema/commit/de4e52a4b5d0b80b1eff55b1ad168db1fb823d16)

## 0.11.0

- Generated by @ryan953 in [edcb7e69](https://github.com/getsentry/sentry-api-schema/commit/edcb7e6901b7beace10f9a320a0f12b32fb403a8)

## 0.10.0

- Generated by @shellmayr in [a38a1a4f](https://github.com/getsentry/sentry-api-schema/commit/a38a1a4fded686287b3658aea3ade8436d818a56)

## 0.9.0

- Generated by @lcian in [d0a82f18](https://github.com/getsentry/sentry-api-schema/commit/d0a82f184b2cde0198c267dd3eb3042143dbe807)

## 0.8.0

- Generated by @kcons in [5aa740ca](https://github.com/getsentry/sentry-api-schema/commit/5aa740cae562dd4a585aacd040f0f3dea0fec020)

## 0.7.0

- Generated by @jaydgoss in [12289694](https://github.com/getsentry/sentry-api-schema/commit/1228969496dfcc433f54e17167f143a93726d639)

## 0.6.0

- Generated by @michelletran-sentry in [2601664f](https://github.com/getsentry/sentry-api-schema/commit/2601664f4aacec70fdd4d367b90057174a0ec39c)

## 0.5.0

- Generated by @ceorourke in [33cfa00f](https://github.com/getsentry/sentry-api-schema/commit/33cfa00f5fb5a8c3ccc653ae5060d18f40cd7e40)

## 0.4.0

- Generated by @narsaynorath in [68f3698b](https://github.com/getsentry/sentry-api-schema/commit/68f3698b98e048648863ff0f18420b2d6299be33)

## 0.3.0

### Bug Fixes

- Minor corrections by @MathurAditya724 in [#58](https://github.com/getsentry/sentry-api-schema/pull/58)

### Other

- Generated by @trevor-e in [36bad087](https://github.com/getsentry/sentry-api-schema/commit/36bad08768f8ad625845b3c70861f5d05429db38)
- Generated by @DominikB2014 in [f95ef75e](https://github.com/getsentry/sentry-api-schema/commit/f95ef75e679e62ad64769a16d4bfcdb3cbe5c6e8)
- Generated by @ceorourke in [c08b89e4](https://github.com/getsentry/sentry-api-schema/commit/c08b89e4a3ccfd1cf99998d0042edeee5dd1af54)

## 0.2.0

### New Features ✨

- Added cache for the bun install step by @MathurAditya724 in [#56](https://github.com/getsentry/sentry-api-schema/pull/56)

### Bug Fixes 🐛

- Minor change by @MathurAditya724 in [#57](https://github.com/getsentry/sentry-api-schema/pull/57)

### Other

- Generated by @NicoHinderling in [fc6e69da](https://github.com/getsentry/sentry-api-schema/commit/fc6e69da258d32a2bd13d9b2c8efd825eb2e28fc)
- Generated by @edwardgou-sentry in [b6771a60](https://github.com/getsentry/sentry-api-schema/commit/b6771a60fe68003b448ffb0dfd62e472c9ed5b5c)
- Generated by @ceorourke in [c22bff82](https://github.com/getsentry/sentry-api-schema/commit/c22bff823a49eabc5b35c0d6abd951a7b4a1a0e9)
- fix: updated the package homepage by @MathurAditya724 in [c2023933](https://github.com/getsentry/sentry-api-schema/commit/c2023933bb699287d32a3b25f633fb06eca0263d)

## 0.1.0

- No documented changes.
