# Campaign: truthful type contracts after #129614

## Status

- **Goal:** every cast, `Any`, `type: ignore`, and fixed-name `getattr`/`setattr` that [#129614](https://github.com/getsentry/sentry/pull/129614) (merged as `ae29b66fe41a`) added has been replaced by a contract that matches runtime behavior, or is kept under a named exemption from **Decisions → Escape-hatch policy**. A parallel strategic workstream eliminates DRF input serializers in favor of pure msgspec parsing and batched resolution; see **Strategic workstream: eliminate DRF input serializers**. Each change ships as a small draft PR.
- **Integration baseline:** `88ba366b551` (`origin/master`, 2026-12-28). The combined draft [#130956](https://github.com/getsentry/sentry/pull/130956) integrates all 37 related open PRs plus R1a [#135468](https://github.com/getsentry/sentry/pull/135468), R1b [#135484](https://github.com/getsentry/sentry/pull/135484), R1c [#135490](https://github.com/getsentry/sentry/pull/135490), and R1d [#135483](https://github.com/getsentry/sentry/pull/135483); see **Rebase of combined draft (2026-12-18)** and **Merge of master (2026-12-28)**. The older source drafts were last rebased onto `0ede0e4bd4c` in the earlier 2026-12-18 pass and stay draft.
- **Last recorded sweep:** cast 1203, Any 3364, type-ignore 13, fixed-name-reflection 79, measured on `master` at `de37779b53f` on 2026-11-03. These historical counts do not describe the integration branch.
- **DRF input serializers:** R0 complete: 394 DRF serializer classes, 297 input serializers (206 simple, 60 medium, 31 complex), 23 with parse-method I/O; see **R0 inventory**. R1a–R1d are implemented as stacked drafts: R1a #135468 resolves the S028 and CodeQL findings with declared msgspec schema recognition and safe structured errors; R1b #135484 proves batched project resolution with the shared resolver and a query-budget test; R1c #135490 proves nested partial-update compatibility, nested error paths, and project-key PUT/POST migration while removing the legacy DRF input module; R1d #135483 adds msgspec OpenAPI schema/lint recognition, schema omissions/deprecations, and shared `parse_input` recognition. R1d still needs API-team review/buy-in and gates R2; see **Shared migration kit (ready for R2)**.
- **Items:** C1 #129702 is merged. B1 #129704 is included in the integration draft (consolidated into #130968). Other seed items, all 159 sweep packages, and the R workstream retain their ledger status; collecting open PRs does not complete the campaign.
- **Verification:** refreshing the pinned dependencies cleared the eight baseline errors in the Seer credit-check files. Full-tree mypy passes on the baseline. Integration validation is recorded below.
- **Next:** review the stacked R1a–R1d drafts (#135483, #135468, #135484, #135490) and get API-team buy-in on #135483's schema/lint recognition; once R1d lands, start R2 using the shared migration kit and resume B2.

The executor rewrites this block in place after every accepted slice. The **Ledger** is the single tracker for all work: every item, every audit finding (through its item), and every sweep package has a row there.

## Consolidation of open PRs (2026-11-12)

The 38 related open drafts were consolidated into six thematic review units plus seven singles. The combined draft #130956 retains all the code either way; no behavior changed in the moves. Every branch in the bundles was verified byte-identical to the individually validated member branches on the paths they touch.

| Bundle                                                     | Combines                           | Result                                                                                                     |
| ---------------------------------------------------------- | ---------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| [#130964](https://github.com/getsentry/sentry/pull/130964) | #127793, #127813                   | Monitor status filtering; monitor deletion audit GUID.                                                     |
| [#130965](https://github.com/getsentry/sentry/pull/130965) | #127798, #127848, #129618, #129620 | Release owner, first/last seen merge, health-stats and group-count defaults, artifact manifest validation. |
| [#130966](https://github.com/getsentry/sentry/pull/130966) | #129622, #129623                   | Non-string sourcemap headers and artifact-bundle debug ids are treated as absent.                          |
| [#130967](https://github.com/getsentry/sentry/pull/130967) | #127797, #127812                   | Social auth extra-argument copies; form-encoded OAuth2 token responses.                                    |
| [#130968](https://github.com/getsentry/sentry/pull/130968) | #129616, #129619, #129704          | Teams conversation id, jira search query requirement, slack unfurl null widget type.                       |
| [#130963](https://github.com/getsentry/sentry/pull/130963) | #129617, #129624, #129621          | Blank origin and blank allowed-domains preservation, dashboard threshold validation.                       |

The nine original drafts (#129427 through #129438) were closed as superseded by their restacked twins, which in turn were closed into the bundles. The five already-covered PRs (#127788, #127796, #127847, #129433, #129615) were closed with no code change. The remaining seven singles are #127794, #127795, #127800, #127844, #127886, #127906, #127922. Vacuous tests were removed from the affected drafts and the integration before this consolidation; the kept tests are the ones that fail before each PR's change.

## Integration of open PRs (2026-11-12)

The owner requested one combined draft, rebasing every related open PR onto the latest `master`, retaining draft status, and updating this document. This request includes the 16 earlier typing fixes. The integration preserves original and restacked source histories. For overlapping fixes, the corrected restacked behavior wins. Dashboard thresholds accept decimal maximums, and nonempty scalar strings remain invalid list-field inputs. The manifest, list-field, and debug-ID originals also use corrections from their restacked versions when resolving rebase or typing failures.

This table accounts for all 37 related open PRs. Paired PRs implement the same fix; both histories are included, with one resulting implementation. Five fixes are already covered by `master` and contribute no code changes.

| Fix                           | Source PRs                                                                                                             | Integration result                                                                                                                            |
| ----------------------------- | ---------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| Retry exception strings       | [#127788](https://github.com/getsentry/sentry/pull/127788)                                                             | Already covered; preserve the direct string return.                                                                                           |
| Monitor status filtering      | [#127793](https://github.com/getsentry/sentry/pull/127793)                                                             | Include list handling, the `ok` status, and environment-scoped filtering.                                                                     |
| Static bundle checksums       | [#127794](https://github.com/getsentry/sentry/pull/127794)                                                             | Hash every file with its own checksum.                                                                                                        |
| Staff SSO test setup          | [#127795](https://github.com/getsentry/sentry/pull/127795)                                                             | Use `STAFF_ORG_ID`.                                                                                                                           |
| Selenium driver service       | [#127796](https://github.com/getsentry/sentry/pull/127796)                                                             | Already covered; preserve Chrome reuse and launch helpers.                                                                                    |
| Social auth settings          | [#127797](https://github.com/getsentry/sentry/pull/127797)                                                             | Copy extra arguments before modifying them.                                                                                                   |
| Empty release owner           | [#127798](https://github.com/getsentry/sentry/pull/127798)                                                             | Accept `None` and retain a nullable validator signature.                                                                                      |
| First-event SDK name          | [#127800](https://github.com/getsentry/sentry/pull/127800)                                                             | Read `event.data`.                                                                                                                            |
| OAuth form responses          | [#127812](https://github.com/getsentry/sentry/pull/127812)                                                             | Decode bytes before parsing form values.                                                                                                      |
| Monitor deletion audit ID     | [#127813](https://github.com/getsentry/sentry/pull/127813)                                                             | Pass the scheduled deletion GUID.                                                                                                             |
| Response TypedDict contracts  | [#127844](https://github.com/getsentry/sentry/pull/127844)                                                             | Retain current API descriptions and apply remaining contract corrections. Release defaults below keep health stats and group counts non-null. |
| Segment release environment   | [#127847](https://github.com/getsentry/sentry/pull/127847)                                                             | Already covered; preserve `environment_name`.                                                                                                 |
| Release first and last seen   | [#127848](https://github.com/getsentry/sentry/pull/127848)                                                             | Merge timestamps across projects using the release ID.                                                                                        |
| Empty BitField flags          | [#127886](https://github.com/getsentry/sentry/pull/127886)                                                             | Materialize valid keys so the empty-input guard works.                                                                                        |
| Empty stats CSV               | [#127906](https://github.com/getsentry/sentry/pull/127906)                                                             | Return an empty string and type the result as `str`.                                                                                          |
| Replay environment filter     | [#127922](https://github.com/getsentry/sentry/pull/127922)                                                             | Resolve environment IDs to names.                                                                                                             |
| Previous-page ordering        | [#129615](https://github.com/getsentry/sentry/pull/129615)                                                             | The fix and regression test are already covered.                                                                                              |
| Teams conversation ID         | [#129427](https://github.com/getsentry/sentry/pull/129427), [#129616](https://github.com/getsentry/sentry/pull/129616) | Require the response ID.                                                                                                                      |
| Blank origin                  | [#129428](https://github.com/getsentry/sentry/pull/129428), [#129617](https://github.com/getsentry/sentry/pull/129617) | Preserve the blank value.                                                                                                                     |
| Release defaults              | [#129429](https://github.com/getsentry/sentry/pull/129429), [#129618](https://github.com/getsentry/sentry/pull/129618) | Default missing health stats and group counts.                                                                                                |
| Jira search query             | [#129430](https://github.com/getsentry/sentry/pull/129430), [#129619](https://github.com/getsentry/sentry/pull/129619) | Require a query before calling the client.                                                                                                    |
| Manifest JSON shape           | [#129432](https://github.com/getsentry/sentry/pull/129432), [#129620](https://github.com/getsentry/sentry/pull/129620) | Require object-shaped manifests and `files`.                                                                                                  |
| Anonymous search-view queries | [#129433](https://github.com/getsentry/sentry/pull/129433)                                                             | Already covered; retain principal-aware ownership queries.                                                                                    |
| Dashboard thresholds          | [#129434](https://github.com/getsentry/sentry/pull/129434), [#129621](https://github.com/getsentry/sentry/pull/129621) | Use #129621, accepting numeric maximums and nullable units.                                                                                   |
| Artifact debug IDs            | [#129435](https://github.com/getsentry/sentry/pull/129435), [#129622](https://github.com/getsentry/sentry/pull/129622) | Treat non-string debug IDs as absent.                                                                                                         |
| Sourcemap headers             | [#129436](https://github.com/getsentry/sentry/pull/129436), [#129623](https://github.com/getsentry/sentry/pull/129623) | Treat non-string headers as absent.                                                                                                           |
| Blank allowed domains         | [#129438](https://github.com/getsentry/sentry/pull/129438), [#129624](https://github.com/getsentry/sentry/pull/129624) | Use #129624, retaining scalar-string rejection.                                                                                               |
| Null Slack widget type        | [#129704](https://github.com/getsentry/sentry/pull/129704)                                                             | Skip unsupported widgets and preserve the existing `ValueError` path.                                                                         |

The response contract changes affect generated OpenAPI schemas: event attachment objects, nullable transaction timestamps, string issue-view sorts, required ownership `schema`, and session query time unions. `query_replays_dataset_tagkey_values.environment` is now `list[str] | None`, matching its only caller and its `IN` filter. The integration changes no frontend code, migrations, CI workflows, or mypy settings.

Validation on the combined tree:

- Full-tree mypy passes across 8,733 files on the final aggregate. Before the final refresh, all 37 source branches passed across 8,730 files at `442b0ecccf8`, reusing results for identical source trees. The final rebase preserves the campaign's code and test patches exactly. The initial Seer protobuf errors disappeared after refreshing pinned dependencies.
- The combined regression and API documentation run has 621 passing tests, four skipped tests, five passing subtests, and one sourcemap documentation case returning 404. That case passes in isolation on both the integration branch and `master`; the combined-run failure remains unresolved.
- Another 83 focused checks pass across sourcemap debugging, monitor filtering, OAuth, onboarding, release serialization, and CSV downloads.
- API schema generation and example validation pass. Repository hooks pass with formatters skipped; Ruff and whitespace checks pass separately.

This integration retains escape hatches from the source drafts. In particular, checking that an artifact index is an object does not establish the nested `ArtifactIndex` shape promised by its cast. The contract-repair campaign remains open.

## Rebase onto latest master (2026-11-25)

All 14 still-open campaign drafts were rebased onto `origin/master` at `0d74e59b9391` from their prior bases (the integration from `f5c759434c9`, the source drafts from older bases) and force-pushed with lease. Draft status is unchanged; no PR was marked ready, closed, labeled, or commented on.

| PR                                                            | Branch                                                                                                                                                                                           |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| #130956                                                       | `ref/typing-campaign-integration` (combined draft)                                                                                                                                               |
| #130963–#130968                                               | `josh/typing-bundle/drf-validation`, `josh/typing-bundle/auth`, `josh/typing-bundle/integrations`, `josh/typing-bundle/monitors`, `josh/typing-bundle/releases`, `josh/typing-bundle/sourcemaps` |
| #127794, #127795, #127800, #127844, #127886, #127906, #127922 | the seven remaining singles                                                                                                                                                                      |

Every rebase applied without conflicts and preserved all commits, including the integration's 44. Full-tree mypy on each rebased branch reports exactly the one error that plain `origin/master` reports in this checkout: `src/sentry/runner/commands/run.py:355`, `Unexpected keyword argument "health_port" for "PushTaskWorker"`. The locally installed `taskbroker-client` is 0.20.36 while `uv.lock` pins 0.20.33; no campaign-specific typing error was introduced by the rebase. The validation results above still describe the campaign's code and tests: this rebase changes only the base revision.

## Rebase of combined draft (2026-12-18)

`ref/typing-campaign-integration` (draft #130956) was rebased onto `origin/master` at `ba011d52368` and then merged the latest R1a–R1d branches: R1d #135483 adds msgspec OpenAPI/lint support, R1a #135468 adds the service-hook input migration and safe validation errors, R1b #135484 batches release-deploy project resolution, and R1c #135490 migrates the nested project-key update input. The combined draft now carries all four R1 slices.

In the earlier 2026-12-18 pass, the still-open legacy source drafts (#130963–#130968, the seven singles #127794/#127795/#127800/#127844/#127886/#127906/#127922) were rebased onto `0ede0e4bd4c` and force-pushed with lease. #127844 intentionally keeps nullable health stats and group counts that the combined draft makes non-null via the release-default fixes, as its PR body records. The `typing-tighten` branch was removed: its only content, `tighten-typing.md`, is identical to this branch's copy.

Current integrated validation: 396 focused tests pass across the R1a–R1d, project-resolver, omission, lint, and existing campaign suites; full-tree mypy passes across 9,392 files; and S025–S028 input checks pass on all migrated endpoints.

## Merge of master (2026-12-28)

`origin/master` at `88ba366b551` was merged into `ref/typing-campaign-integration`. The one conflict was `src/sentry/releases/use_cases/release.py`, which #135937 deleted along with the second releases list endpoint. The deletion stands, so the first/last seen fix from #127848 contributes no code: the remaining serializer in `src/sentry/api/serializers/models/release.py` already merges those timestamps across projects.

The public schema build requires a description on every body parameter. `DeployInput`, `ProjectKeyCreateInput`, and `ProjectKeyUpdateInput` now carry the descriptions their DRF predecessors had, and `browserSdkVersion` keeps its documented choices.

The `@sentry/api` client exports a type for each schema component. Struct inputs keep their DRF component names through `@extend_schema_serializer(component_name=...)`, and nested Structs are now separate components, not inlined, so no export is removed. The source drafts #135483, #135484, and #135490 do not have these fixes.

getsentry's Vercel deploy webhook (getsentry#24212) calls `create_deploy` with a `DeploySerializer`, so both stay supported until getsentry passes a `DeployInput`. #135484 removes `DeploySerializer` and would break getsentry without this.

## Charter

1. **Types state what runtime does.** An annotation is correct when every value the code can produce or accept at runtime fits it. A green mypy run reached through escape hatches is not success. Tighten contracts; never loosen one to make a patch fit.
2. **No behavior change by default.** If a truthful type needs a runtime change (a real bug, or a change that unlocks a much better contract), make it in its own PR when possible. Add a test that fails before the change, and fill in the PR's **Behavior change** section. A PR with no runtime change says `None` there. A behavior change that nobody called out is a defect.
3. **Small, elegant, reviewable drafts.** One contract per PR: a producer, its consumers, and their tests. Target at most about 300 changed non-test lines and about 12 files. Go past that only when the contract cannot be split, and say why in the PR body. Readability beats cleverness: a reviewer should see in a minute why the new type is truer than the old one.
4. **Decide and keep going.** Within the bounds below, make the call, then write it in the PR body. Only decisions that later items depend on go into **Decisions**.
5. **Hard stops park the item:** an action outside the execution grant, a contract change touching frontend code (`static/`), a migration, or an item still red after 3 root-caused attempts. Record the cause and a retry condition in the Ledger, then move on.
6. **Fix egregious problems in passing** in their own commit and PR: a crash reachable from a supported input, or a check that fails in more than 1 of 5 runs. Record other findings in the Ledger and leave them.
7. **One writer by default.** Run parallel lanes only as **Sequence → Parallelism** allows.
8. **Commits and PR titles use Sentry style** (owner decision): `ref(<scope>): Capitalized imperative subject`, `fix(...)` for behavior fixes, `test(...)` for test-only changes. Put the item ID in the body, never in code. Code comments never cite this doc, an item ID, or the audit.
9. **Follow `AGENTS.md`, `src/AGENTS.md`, and `tests/AGENTS.md`.** Don't run formatters. Run `.venv/bin/prek run -q` on changed files before each push.

## Decisions

### Owner (2026-11-03)

- **Scope: seeds plus a full sweep.** Finish the seed workstreams (Phase 1–2), then sweep package by package (Phase 3) until the sweep counter reads zero or every remaining count is a recorded exemption.
- **Draft PRs are authorized.** Push branches and open PRs with `gh pr create --draft`. Never mark one ready, request reviewers, add labels, comment on other PRs, merge, or close.
- **Followups #129615–#129624:** the 2026-11-12 integration request authorizes rebasing these branches and including them in the combined draft. Keep every PR draft and open. The earlier restriction remains in effect for unrelated changes.
- **The executor may fix CI on its own drafts.** Check status with `gh pr checks <n>`. Reproduce a failure locally, fix it on the same branch, and push. Never touch workflow files, and never rerun or fix CI on PRs it did not open.
- **Titles use Sentry style**, overriding the owner's global lowercase rule for this campaign.

### DRF input serializers (owner, 2026-12-17)

- **Eliminating DRF input serializer machinery is a strategic workstream**, not an annotation-repair loop; see **Strategic workstream: eliminate DRF input serializers**.
- **msgspec is the parser.** It is already pinned (`msgspec>=0.19.0` in `pyproject.toml`). Pydantic stays out of this workstream (the repository pins `pydantic>=1.10.26,<2`).
- **Keep DRF where it is not the problem.** Retain `Endpoint`/`APIView`, authentication, routing, permissions, response handling, and the output serializer batching in `src/sentry/api/serializers/base.py`. Do not rewrite DRF primitives, `Endpoint`, or vendored stubs as part of this workstream. Eliminate DRF input serializers before considering eliminating DRF itself.
- **Behavior changes ship separately with tests.** A migration that intentionally accepts input DRF rejects (or rejects input DRF accepts) records that under **Behavior change** and tests it rather than claiming compatibility.
- **API team guardrails are first-class.** Do not bypass S025–S028 or add API-lint exemptions for msgspec input. Establish declaration, schema, and lint recognition with the API team, and gate large-scale migration (R2) on R1d.
- **Validation errors are safe and structured.** Return stable, structured field errors through a small error adapter; never return raw exception text, which CodeQL flags as exception information exposure.
- **No second framework around msgspec.** Shared infrastructure stays limited to a small error adapter, OpenAPI schema integration, and API-lint recognition.

### Escape-hatch policy (owner, 2026-11-03)

The audit's original rule banned `Any` outright. That is too strict for a Django/DRF codebase. Some dependency generics and test doubles genuinely produce `Any`, and replacing those with `object` buys nothing except `isinstance` noise. Treat each hatch by what it hides:

| Hatch                                                                  | Rule                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `cast`                                                                 | Effectively banned. Restructure instead: stable local bindings, early returns, branch-local variables, typed accumulators, `isinstance`, typed constructors. Allowed only for an invariant that is true, cannot be expressed to mypy, and that no restructuring can preserve. The PR body must state that invariant and why it holds. Expect close to zero. A helper that returns a caller-chosen type counts as a cast.                                                                                                                                                                                                     |
| `Any`                                                                  | Strongly discouraged, and never for first-party data shapes: payloads, responses, validated data, known `**kwargs`, or the return type of our own functions. Allowed only in these exemption categories: **(E1)** a type argument or override signature that a dependency's stub fixes as `Any` and we cannot reshape (for example DRF `Field` generics, `validated_data: Any` in `create`/`update`); **(E2)** a test double (`MagicMock`, `patch` results) where the mock _is_ the value; **(E3)** mypy-plugin code in `tools/mypy_helpers`. For data that is genuinely unknown, use `object` and parse it at the boundary. |
| `type: ignore[code]`                                                   | Only for a wrong third-party stub we do not vendor. Add a one-line comment naming the dependency quirk; the global comment rule allows this. For stubs under `fixtures/stubs-for-mypy`, fix the stub instead.                                                                                                                                                                                                                                                                                                                                                                                                                |
| `@no_type_check`, blanket `__getattr__` in stubs, weaker mypy settings | Banned.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| Fixed-name `getattr`/`setattr`                                         | Banned as a way around a known attribute's type. Allowed only where the attribute really is dynamic (for example a `getattr(obj, name, default)` probe across heterogeneous objects).                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `assert x is not None`                                                 | Only for an internal invariant that is already established, and only where it preserves existing behavior. Never on a value the model, field, or API allows to be `None`. The counter reports new asserts in `src/` as `note`, and the PR body justifies each one.                                                                                                                                                                                                                                                                                                                                                           |
| `TypeGuard`/`TypeIs`                                                   | `TypeIs` only when the function classifies both branches correctly. `TypeGuard` only for a real positive refinement that checks the full promised shape: keys and element types. Each new guard gets a false-branch test (**Test policy**). A content predicate such as `check_if_results_have_data` stays `-> bool`.                                                                                                                                                                                                                                                                                                        |

Every `FAIL` line from the counter's `diff` mode must appear in the PR body under **Escape hatches kept**, with its category (E1/E2/E3, or the stated invariant for a cast). An unlisted `FAIL` blocks the push.

### Prescribed design rules

- **Parse, don't validate.** At HTTP, RPC, JSON/YAML, config, queue, browser, database-JSON, and untyped-dependency boundaries, parse `object` into a precise `TypedDict`, dataclass, or discriminated union, and pass the parsed value on. Validators return what they established: required keys, normalized values, defaults, valid variants. For DRF input serializers, the vendored stub's second type parameter, `serializers.Serializer[Instance, ValidatedData]` ([`fixtures/stubs-for-mypy/rest_framework/serializers.pyi:79`](fixtures/stubs-for-mypy/rest_framework/serializers.pyi), tested in [`tests/tools/mypy_helpers/test_typed_validated_data.py`](tests/tools/mypy_helpers/test_typed_validated_data.py)), is transitional infrastructure: it is a manual assertion, not proof of runtime shape. Do not extend vendored stubs or `ValidatedData` scaffolding to repair an input serializer; migrate it under **Strategic workstream: eliminate DRF input serializers** instead. Keep `ValidatedData` only for serializers not yet migrated.
- **Structural parsing is pure; resolution is explicit and batched.** Parsing input must not query the database, check authorization, or read request context. Resolve references afterwards in explicit, batched steps; see **Strategic workstream: eliminate DRF input serializers**.
- **Keep these representations separate:** raw input, validated data, in-memory serialization, and wire JSON. Keep these distinctions too: missing vs explicit null, create vs partial update, valid empty object vs absent, unsaved/nullable ORM state vs completed state.
- **Known `**kwargs`** become keyword-only parameters, or `**kwargs: Unpack[SomeOptions]`, keeping required-nullable keys (`k: T | None`) distinct from optional ones (`k: NotRequired[T]`). Transparent forwarding uses `ParamSpec`. A wrapper that changes its arguments gets an explicit `Protocol`.
- **Fix the producer, not the consumer.** Don't reparse a value that already has a precise type. Repair receiver types too: a precise return type behind an `Any` receiver checks nothing.
- **Preserve runtime semantics:** coercions, error types, mutation, and aliasing. Never turn `None` into `""`, `0`, `{}`, `"None"`, or a fake timestamp to satisfy a type. Copying a mapping counts as a behavior change.
- **Overrides stay substitutable.** When a subclass's real contract is incompatible with its base (for example a nullable `DecimalField`), change the class design (compose, or subclass the generic `Field[...]` with honest parameters). Don't suppress the override error.
- **`request.user` is a union.** mypy types DRF `request.user` as `User | AnonymousUser | ServiceAccountPrincipal` outside `tools/mypy_helpers/request_user_allowlist.txt` (#129402). Narrow it with `has_user(request.user)`, `acting_user_id(request.user)`, `acting_user(request.user)` or `require_user(request)` from `sentry.auth.principal`. Never `cast(User, request.user)` and never an `assert`. A service account has no user, so a cast or assert there is the same false contract this campaign removes. Never add a file to the allowlist; remove a file from it when its PR makes it narrow. A change that edits an allowlisted file may need to leave the file on the list. Say so in the PR body. Casts of `request.user` itself (for example `organization_onboarding_tasks.py`) are repaired this way when their package comes up in Phase 3; `seer/monitor_cleanup/runs.py` predates #129614 and is out of scope.
- **JSON values:** if a boundary needs a JSON type, define one `type JSONValue = ...` recursive alias in `src/sentry/utils/json.py` the first time it is needed. Note that PR in the Ledger so later items reuse it.

### Test policy (owner, 2026-11-03)

Full-tree mypy is the proof of a typing change. Tests are proportional to regression risk; they are never an automatic requirement. Most contract repairs, and every removal of unreachable code, ship with no new test (C1/#129702 is the reference).

- **A test must exercise what the PR changes.** A test that would pass both before and after the PR only describes existing behavior, so it does not belong in this PR. That includes tests of code the PR leaves untouched (C1's blank-to-`None` path lives in the unchanged `run_validation`).
- **Add a test only when:**
  - the PR changes runtime behavior, so the test must fail before the change;
  - the PR adds a parser, `TypeGuard`, or `TypeIs` (test the false branch and one malformed input);
  - the repair's safety depends on a runtime fact the types don't show, and no existing test covers it.
- **Search existing coverage before adding anything,** including integration and endpoint tests. Search both the dict form and the keyword form (`"resolveAge": ""` and `resolveAge=""`). Missing one form caused the C1 mistake.
- **Don't add:**
  - tests of dependency behavior (DRF parsing, `min_value`, `allow_null`, `required`);
  - smoke or "returns without error" tests;
  - an `assert_type` for every annotation;
  - parametrized grids beyond the cases at risk;
  - cases that duplicate existing coverage.
- **Size:** the smallest test that fails when the changed behavior breaks. That is usually one case, and one parametrized test across sibling classes rather than a file per class.
- **Mutation check:** before committing, break the guarded line, confirm the test fails, then revert. A test that still passes gets deleted.
- **`assert_type`:** only where an `Any` receiver used to erase a precise type (C14, C15). There mypy alone would not notice the precise type decaying back to `Any`, and `assert_type` fails on `Any`.
- **Negative type tests** that expect a mypy diagnostic use the `call_mypy` harness pattern from `tests/tools/mypy_helpers/test_plugin.py`, never an ignore.
- **Location:** extend the test file that mirrors the source module (`tests/AGENTS.md`). Create one only when none exists.
- **The PR description names the existing test** that covers unchanged behavior a reviewer might worry about, instead of adding a new one.

### Delegated (executor decides within the bound, and states the choice in the PR body)

- **Splitting items:** split any item into more PRs to meet Charter 3. Merge two items only if they touch the same function and stay under the size target.
- **`None` vs `[]` and similar semantic questions** (for example C4): settle them by reading the consumers and running a test. If the two values behave differently, keep both states in the type. If proving that would take more than 30 minutes, keep the current runtime value, type it honestly, and record the open question in the Ledger.
- **Stacking:** start every branch from `origin/master`. Stack on another campaign branch only when an unmerged prerequisite makes that unavoidable. Keep stacks at most 2 deep and write `Stacked on #N` in the body.
- **Rebasing drafts:** only on a merge conflict or a CI failure caused by `master` drift.

## Strategic workstream: eliminate DRF input serializers (owner, 2026-12-17)

The existing campaign repairs contracts inside DRF's input serializer machinery. That machinery conflates pure structural parsing with coercion, validation hooks, database retrieval, authorization, and context-dependent transforms. Its `Serializer[Instance, ValidatedData]` stub is a manually maintained assertion about runtime behavior, not a proof of the declared fields, defaults, partial-update semantics, `source` mappings, nested serializers, or runtime coercion. Rather than repair those annotations indefinitely, this workstream removes DRF input serializers from first-party HTTP inputs.

### Evidence

- **`ServiceHookProjectsInputSerializer` (`src/sentry/sentry_apps/api/endpoints/installation_service_hook_projects.py:17-46`)** validates a list as "all strings or all integers" and annotates `validate_projects -> list[int]`, while the downstream service (`src/sentry/sentry_apps/services/cell/impl.py:467-525`) accepts `list[int | str]`, partitions identifiers by type, and queries both IDs and slugs. `tests/sentry/sentry_apps/services/test_cell_service.py:804-813` already proves mixed identifiers work at the service layer. The HTTP invariant is unnecessary, excludes valid input, and accepts booleans because `bool` subclasses `int`.
- **`ProjectField` (`src/sentry/api/serializers/rest_framework/project.py:37-76`)** performs identifier parsing, database retrieval, organization scoping, authorization, and error translation inside `to_internal_value`. A `ListField(child=ProjectField(...))` (for example `src/sentry/releases/endpoints/release_deploys.py:78`) therefore performs one lookup per identifier. The production latency impact is unmeasured; the abstraction makes the N-lookup pattern the default.
- **`CamelSnakeSerializer` / `convert_dict_key_case` (`src/sentry/api/serializers/rest_framework/base.py:73-122`)** casts `T -> T` while renaming dictionary keys. Renaming keys changes the contract of a `TypedDict`; the cast is false for any typed schema whose keys are part of its type.

### Target architecture

| Layer   | Responsibility                                            | External I/O         |
| ------- | --------------------------------------------------------- | -------------------- |
| Parse   | Structure, primitive types, constraints, normalization    | Forbidden            |
| Resolve | Database retrieval, authorization, contextual constraints | Explicit and batched |
| Execute | Domain operations and mutations                           | Allowed              |
| Encode  | Convert typed output to wire representation               | Forbidden            |

A simple endpoint does not need four functions or three types; `InputWire` can serve as the internal type when no resolution is needed. The structural rule is that parsing is pure and effectful resolution is explicit and batched.

**Use msgspec**, already pinned at `msgspec>=0.19.0` in `pyproject.toml` and already used for replay ingestion, SCM webhooks, span processing, anomaly detection, and configuration parsing, including externally supplied payloads. Pydantic is constrained to 1.x (`pydantic>=1.10.26,<2`). Do not recreate DRF through Pydantic validators, lifecycle hooks, or hidden database lookups, and do not build a second framework around msgspec.

**Keep DRF where it is not the problem.** Retain `Endpoint`/`APIView`, authentication, routing, permissions, and response handling. Retain and progressively tighten the output serializer protocol in `src/sentry/api/serializers/base.py:132-153`, whose two-phase `get_attrs` then per-item serialization already batches shared work. Eliminate DRF input serializers before considering eliminating DRF itself, and do not perform a comprehensive rewrite of DRF primitives or vendored stubs.

### API guardrails and error contracts

The first migration surfaced two integration requirements that must not be worked around with exemptions:

- **Declared inputs for API tooling.** API lint S028 reports `msgspec.convert(request.data, ServiceHookProjectsInput)` in #135468 as an undeclared whole-body hand-off because it only recognizes DRF serializers declared in `@extend_schema`. R1d fixes this with real msgspec schema and lint recognition for `msgspec.convert`, `msgspec.json.decode`, and shared `parse_input`, not an `api-exception`. Do not start R2 until R1d has API-team review/buy-in.
- **Safe structured validation errors.** CodeQL flags returning `str(error)` from `msgspec.ValidationError` as exception information exposure. Map validation failures through a small error adapter to a safe, structured contract with stable messages and field locations; never return raw exception text.

Existing msgspec adoption in spans, replays, SCM webhooks, anomaly detection, and configuration parsing establishes the runtime precedent; the shared infrastructure for this workstream stays limited to a small error adapter, OpenAPI schema integration, and lint recognition.

### Shared migration kit (ready for R2)

The R1 reference migrations use this kit; reuse it instead of forking parsing or resolution logic:

- **Input schema:** declare a `msgspec.Struct` in the endpoint's domain input module, use `msgspec.UNSET` when omission differs from null, and declare the request schema with `@extend_schema(request=Struct)`. For fields withheld from public docs or deprecated, use `@sentry_schema_serializer(...)`; its omission/deprecation overrides now apply to Structs through `MsgspecStructSerializerExtension`, with omission-guard checks preserved.
- **Pure parse and normalization:** call `parse_input(request.data, Struct, strict=...)` directly at the endpoint (the default is strict; opt out only for an intentional DRF-coercion compatibility decision) and keep normalization/domain validation pure. Raise `InputValidationError` with field-keyed errors; do not query the database, check authorization, or read context while parsing.
- **Shared resolution:** resolve project IDs/slugs with `resolve_projects_by_identifiers(...)` from `sentry.api.helpers.projects` (which shares `parse_project_id_or_slug` with `ProjectIdOrSlugField`), passing explicit scopes and `id_allowed`; map `ProjectResolutionError` to the input field's structured error. Batch new reference resolvers the same way and add a query-budget test.
- **Keep the surface small:** reuse the shared error adapter, Struct schema extension, lint recognition, and project resolver; keep DRF HTTP transport and output serializers unchanged. The project-key PUT/POST and release-deploy migrations are the current worked examples.

### Migration phases

- **R0 — Inventory and audit.** AST-extract every first-party DRF serializer declaration, field, custom field, `to_internal_value`, `to_representation`, `validate_*`, `run_validation`, `create`, `update`, context dependency, persistence hook, and query operation. Classify by migration complexity, verify suspected bugs with executable regression tests, and record the input-serializer baseline in this document. Extend the extractor beyond `validate_*`/`run_validation`; include nested serializers, `ListField`/`many=True`, custom fields, and persistence hooks.
- **R1a — Prove and harden the first migration.** Migrate `ServiceHookProjectsInputSerializer` (#135468) to a msgspec input schema; resolve the S028 API-lint finding through real declaration/schema recognition and replace raw exception text with a safe structured validation-error contract. Mixed identifiers are accepted and boolean identifiers rejected, pinned by tests.
- **R1b — Demonstrate measurable query-count improvements.** Migrate release deploys project input to batched resolution and record before/after query counts, proving that query growth is bounded by batches rather than identifier count.
- **R1c — Establish nested and partial-update compatibility.** Migrate a nested serializer with partial-update semantics (missing vs null, omitted vs empty, nested error responses) and specify the minimal shared compatibility infrastructure.
- **R1d — First-class OpenAPI and API-lint support.** With API team buy-in, make the API schema generator and lint rules recognize msgspec input schemas and declared inputs, without exemptions. R1d gates R2.
- **R2 — Begin large-scale migration.** Migrate independent endpoint families in small reviewable draft PRs once R1d guardrails are in place. Shared parsing and error infrastructure has one owner; endpoint families must not fork it.
- **R3 — Ratchet and delete.** Prevent new DRF input serializers, remove custom fields once their callers migrate, simplify vendored stubs to what remaining output/transport use requires, and delete obsolete typing exemptions and validators.

### Acceptance for every migrated serializer

- No `Any`, casts, or suppressions along the first-party input data path.
- Malformed input produces the intended client error through the safe structured contract (stable message and field location), not an incidental runtime exception or raw exception text.
- Existing accepted inputs and error contracts are preserved unless the PR explicitly records the behavior change and tests it.
- Missing versus null semantics are preserved.
- Organization isolation, authorization, and transactional behavior are preserved.
- OpenAPI schema parity is verified (generated schema and example validation pass; changes are called out as API contract changes), and API lint recognizes the declared input schema without an exemption.
- No API-lint exemption (`api-exception`) is added for msgspec inputs.
- Pure parsing executes zero database queries.
- Batched resolution has a tested query budget.
- Net handwritten code decreases wherever practical.

OpenAPI integration, existing coercion rules, camel/snake-case handling, and DRF's structured multi-field error responses are the largest compatibility costs. msgspec is not a behavioral drop-in; the R1 vertical slices establish how much compatibility infrastructure is justified.

### Structural metrics

Record these alongside the escape-hatch sweep. They measure the architecture, not only the annotations:

| Metric                                         | Desired direction                  |
| ---------------------------------------------- | ---------------------------------- |
| First-party `Any`                              | Decrease                           |
| Casts and suppressions                         | Decrease                           |
| DRF input serializers                          | Eventually zero                    |
| API lint undeclared-input findings (S025–S028) | Decrease without new exemptions    |
| Handwritten field validators                   | Decrease substantially             |
| I/O inside parsing                             | Zero                               |
| Duplicate runtime and static schemas           | Decrease                           |
| Handwritten validation LOC                     | Decrease                           |
| Query growth with input cardinality            | Bounded where batching is possible |

The R0 inventory establishes the initial counts; until then these are directional targets, not measurements. Related existing items: C16 (`convert_dict_key_case`) and C17a/C17b (dashboard serializers) should prefer migration under R2 over further DRF annotation repair; `ServiceHookProjectsInputSerializer` is the R1a target and `ProjectField` is the R1b target.

### R0 inventory (2026-12-18)

AST scan of `src/` (5,512 Python files; resolves `rest_framework.serializers` imports and transitive first-party subclasses; input serializer = used with `data=` or defines validation/persistence hooks; parse-method I/O = `.objects` or `.save`/`.delete` calls inside `validate*`, `to_internal_value`, or `run_validation`):

| Measure                                                                        | Baseline                                                                                 |
| ------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| DRF serializer classes                                                         | 394                                                                                      |
| Input serializers                                                              | 297 (206 simple, 60 medium, 31 complex)                                                  |
| Input serializers used with `data=`                                            | 250                                                                                      |
| Input serializers with validation or persistence hooks                         | 156                                                                                      |
| Serializers with validation methods                                            | 155 (291 methods, 3,413 LOC)                                                             |
| Serializers with `Serializer[Instance, ValidatedData]` two-argument annotation | 8                                                                                        |
| Serializers with any query or persistence I/O                                  | 31                                                                                       |
| Serializers with database I/O inside parse methods                             | 23                                                                                       |
| Serializers with context dependencies                                          | 41                                                                                       |
| Serializers with nested serializers                                            | 23                                                                                       |
| Serializers using custom fields                                                | 15                                                                                       |
| Serializers with persistence hooks (`create`/`update`)                         | 14                                                                                       |
| Custom DRF field classes                                                       | 19 (3 with I/O, 2 with parse I/O, 215 validation LOC)                                    |
| Query growth with input cardinality                                            | unmeasured; `ProjectField` under `ListField` in `release_deploys` is the first candidate |

The script in the Appendix prints every parse-I/O location and the simple/medium/complex samples. The R1a/R1b targets from the audit are present: `ServiceHookProjectsInputSerializer` (`src/sentry/sentry_apps/api/endpoints/installation_service_hook_projects.py:17`, one `ListField`, 27 validation LOC, declaring `list[int]` while accepting mixed or homogeneous values) and `ProjectField` (`src/sentry/api/serializers/rest_framework/project.py:37`, queries at lines 62 and 67; custom fields with parse I/O also include `EnvironmentField` at `src/sentry/api/serializers/rest_framework/environment.py:13`, query at line 23). Confirmed structural bugs verified by endpoint tests: mixed string/integer identifiers are rejected at HTTP even though the service accepts `list[int | str]`, and boolean identifiers pass `isinstance(..., int)` validation (`[True]` validates as project id `1`). R1a #135468 pins both behavior changes.

## Baseline (measured at `1cd41fc29e1`)

- **Full mypy** (`.venv/bin/mypy`, warm cache): green across 8526 files in **17.5 s** wall. Two files take 7.3 s. Full-tree mypy is therefore the per-PR gate.
- **Focused pytest:** `tests/sentry/utils/test_concurrent.py` runs 15 tests in 4.0 s. devservices postgres and redis are up.
- **Sweep counter, full tree:** 44 s. Results by package (top 12):

  | Package                   | cast | Any | other                  |
  | ------------------------- | ---- | --- | ---------------------- |
  | src/sentry/api            | 220  | 188 | 2 ignore, 7 reflection |
  | src/sentry/integrations   | 121  | 155 | 1 ignore               |
  | src/sentry/testutils      | 31   | 536 | 8 reflection           |
  | fixtures/stubs-for-mypy   | 0    | 161 |                        |
  | src/sentry/utils          | 28   | 121 | 4 reflection           |
  | tests/sentry/utils        | 14   | 140 | 1 ignore, 1 reflection |
  | tests/sentry/integrations | 19   | 133 |                        |
  | tests/sentry/seer         | 5    | 124 |                        |
  | src/sentry/interfaces     | 1    | 115 | 1 reflection           |
  | src/sentry/lang           | 2    | 114 |                        |
  | src/social_auth/backends  | 6    | 103 | 3 reflection           |
  | tests/sentry/api          | 28   | 85  | 4 reflection           |

- **Pinned dependency versions:** sentry-relay 0.10.1, google-cloud-storage 2.18.0, selenium 4.16.0, djangorestframework 3.18.2, django-stubs 5.2.9, djangorestframework-stubs 3.16.8.
- **Re-measured at `de37779b53f`:** full mypy is green across 8549 files in 21.7 s wall (warm cache).
- **Known red:** none in mypy. Snuba-backed tests (e.g. `tests/sentry/integrations/slack/test_unfurl.py`) need `.venv/bin/devservices up` (`devservices` is not on a non-direnv shell's PATH). After `master` gains a migration, `--reuse-db` fails with `UndefinedColumn`; run once with `--create-db` (about 20 s for one file). No full pytest run has been made, so treat any failure in a test file the PR doesn't touch as pre-existing until it reproduces on `origin/master`.
- **Gotcha:** `.venv` is an editable install pointing at `/Users/josh/dev/sentry/src` (`easy-install.pth`). In a worktree, prefix **both** pytest and mypy with `PYTHONPATH=$PWD/src` (the Django mypy plugin imports `sentry` at runtime), and check once with `python -c 'import sentry; print(sentry.__file__)'`. Never copy `.mypy_cache` from another checkout: a cache built on a different revision produced false errors in C1. A cold full mypy run takes 19 s wall. Create worktrees with `git -c core.hooksPath=/dev/null worktree add ...`; the repo's post-checkout hook otherwise starts devservices and runs migrations.

## Sequence

Branches are named `josh/typing-contracts/<id>-<slug>`. Line numbers were verified at `1cd41fc29e1` and may drift; find symbols by name.

### P0: ground

| ID  | Work                                                                                                                                                                       | Acceptance                                                                      |
| --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| G1  | Copy the **Appendix** script to `.work/bin/escape_hatches.py`. Make sure `.work/` is in `.git/info/exclude`. Re-run the sweep and update **Status** if `master` has moved. | `python3 -I .work/bin/escape_hatches.py sweep \| tail -1` prints the TOTAL line |

### Phase 1: behavior regressions and latent bugs (each its own `fix(...)` PR, with a test that fails before the fix)

| ID  | Files                                                        | Work                                                                                                                                                                                                                                                                                                                                        |
| --- | ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| B1  | `src/sentry/integrations/slack/unfurl/dashboards.py:153,250` | #129614 added `assert widget.widget_type is not None`. The model allows null (`src/sentry/models/dashboard_widget.py`), and before #129614 a null type fell through to the missing-config skip. Restore the skip with explicit narrowing. Test: a null-type widget among valid unfurls is skipped and the rest still unfurl.                |
| B2  | `src/sentry/utils/concurrent.py:270` (`FutureSet`)           | `__init__` iterates its `Iterable` argument twice, so a generator loses the aggregate completion callback. Materialize the argument once into a stable snapshot. Iterating the live pending set is unsafe because callbacks fire synchronously. Test: a generator input fires the callback.                                                 |
| B3  | `src/sentry/api/endpoints/organization_stats_summary.py:174` | `_generate_csv` returns `str \| None`. With no projects the `cast(str, ...)` hides `None`, and Django writes the literal body `None` into the downloaded CSV (it does not raise). Remove the cast and produce a real empty CSV (match the header the non-empty path writes). Test: a download with no projects yields that CSV, not `None`. |

### Phase 2: seed contract repairs (one `ref(...)` PR each unless noted)

| ID         | Files                                                                                                                                                                                                                                                                                                  | Wrong today                                                                                                                                                                  | Repair                                                                                                                                                                                                                           |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| C1 (pilot) | `src/sentry/api/fields/empty_decimal.py`, `empty_integer.py`, `src/sentry/monitors/validators.py` (`MissedMarginField`)                                                                                                                                                                                | Blank input returns `cast(Decimal/int, None)`.                                                                                                                               | Done in #129702: the cast branch was unreachable (`run_validation` maps `""` first), so the overrides were deleted.                                                                                                              |
| C2         | `src/sentry/integrations/gitlab/issue_sync.py:322-350` + caller                                                                                                                                                                                                                                        | An invalid issue key returns `cast("IssuePayload", None)`.                                                                                                                   | Return `IssuePayload \| None` (or an explicit outcome) and handle it in the caller. Behavior stays the same.                                                                                                                     |
| C3         | `src/sentry/integrations/jira/integration.py:1465`, `jira_server/integration.py:1323`, both clients' assign methods                                                                                                                                                                                    | Unassignment sends `None` disguised as `str`.                                                                                                                                | Make the assignee ID nullable through to the client payload type. Never `"None"` or `""`.                                                                                                                                        |
| C4         | `src/sentry/api/base.py:795` (`StatsMixin._parse_args`)                                                                                                                                                                                                                                                | `environment_id and [environment_id]` produces `None`, cast to `list[int]`.                                                                                                  | Type the absent-filter state truthfully. Settle `None` vs `[]` per **Delegated**.                                                                                                                                                |
| C5         | `src/sentry/utils/samples.py:190` (`load_data`) + callers                                                                                                                                                                                                                                              | The no-sample branch returns `None` while promising a dict.                                                                                                                  | Return a precise sample schema `\| None` and propagate it. Also fix `samples.py:111` (`cast(str, username)`).                                                                                                                    |
| C6         | `src/sentry/api/serializers/models/event.py:640-664`                                                                                                                                                                                                                                                   | `SharedEventSerializer` deletes `context`, `contexts`, `user`, `tags`, `sdk`, `errors`, then casts to the full response type.                                                | Define the shared-event response type without those keys. Do not restore the omitted fields.                                                                                                                                     |
| C7         | `src/sentry/api/serializers/models/pullrequest.py:140-142,217`                                                                                                                                                                                                                                         | Empty author object cast to `Author`; optional URL cast to `str`.                                                                                                            | Make the response type match what is actually produced (author can be empty/absent, URL can be `None`).                                                                                                                          |
| C8         | `src/sentry/api/serializers/models/userreport.py:158`                                                                                                                                                                                                                                                  | `group=None` produces `issue=None`, cast to a dict.                                                                                                                          | Make `issue` nullable in the response type.                                                                                                                                                                                      |
| C9         | `src/sentry/replays/endpoints/project_replay_jobs_delete.py:77`                                                                                                                                                                                                                                        | Four `datetime` values cast into a `TypedDict` that declares `str`.                                                                                                          | Separate the in-memory payload type from the rendered wire type.                                                                                                                                                                 |
| C10        | `src/sentry/api/paginator.py:622,928-933`, `src/sentry/api/endpoints/organization_trace_item_stats.py:118`                                                                                                                                                                                             | A whole page dict is typed as a `Sequence` of rows; a `(dict, count)` pair is typed as a sequence of dicts.                                                                  | Separate the page-payload type from the row type in the paginator's result type. Response shape and metadata stay the same. Check the order_by fix already on `master` rather than #129615's status.                             |
| C11        | `src/sentry/integrations/jira/client.py:171,212`                                                                                                                                                                                                                                                       | Nested JSON is cast to `MappingApiResponse`/`SequenceApiResponse` wrapper classes.                                                                                           | Return parsed transition/project payload types. Headers/status stay on the real envelope.                                                                                                                                        |
| C12        | `src/sentry/snuba/metrics/mqb_query_transformer.py:316,334`, `src/sentry/snuba/metrics/fields/base.py` resolver                                                                                                                                                                                        | `Sequence[int]` project IDs cast to `Sequence[Project]`; the generic fallback reads project attributes.                                                                      | Pass real `Project`s or change the resolver to take the IDs/org it actually needs. Add a test for the fallback path.                                                                                                             |
| C13        | `src/sentry/services/eventstore/snuba/backend.py:536,981`                                                                                                                                                                                                                                              | String event IDs cast to `Sequence[int]`; orderby cast.                                                                                                                      | Give the filter mapping value types per key.                                                                                                                                                                                     |
| C14        | `src/sentry/api/endpoints/organization_events.py:584` (`scoped_dataset: Any`), `_data_fn`, `src/sentry/snuba/rpc_dataset_common.py:564` (`run_table_query`)                                                                                                                                            | The dataset receiver is `Any`; `EventsResponse` is cast to `dict[str, Any]`.                                                                                                 | Introduce a truthful dataset dispatch type (a `Protocol` or per-dataset union) so `EventsResponse`/`EAPResponse` reach consumers. Add an `assert_type` test on the receiver result.                                              |
| C15        | `src/sentry/snuba/rpc_dataset_common.py:1175`, `src/sentry/api/endpoints/organization_events_stats.py:311,325`, `organization_events_timeseries.py` consumers (needs C14)                                                                                                                              | RPC top-events returns `Any`; local `rpc_result: SnubaTSResult` really holds a dict.                                                                                         | Use `-> dict[str, SnubaTSResult]` plus a typed accumulator. Keep the legacy Discover/errors `SnubaTSResult \| dict[str, SnubaTSResult]` union. Delete the false local annotations. `check_if_results_have_data` stays `-> bool`. |
| C16        | `src/sentry/api/serializers/rest_framework/base.py:73-102` (`convert_dict_key_case`)                                                                                                                                                                                                                   | `T -> T` claims key renaming preserves `T`.                                                                                                                                  | Give it an honest transformed domain (for example `JSONValue -> JSONValue`), or explicit schema-to-schema functions at callers.                                                                                                  |
| C17a       | `src/sentry/api/serializers/rest_framework/dashboard.py:465` (`_get_attr`), widget validation                                                                                                                                                                                                          | The fallback picks the result type; validated data is `dict[str, Any]`.                                                                                                      | Validated widget create and partial-update types (keep omitted vs null distinct), and typed field access instead of `_get_attr`.                                                                                                 |
| C17b       | `dashboard.py:1347-1353,1586-1600` (needs C17a)                                                                                                                                                                                                                                                        | `cast(int, ...)` on `None`; `setattr(widget, "widget_type", None)` hides nullable model fields.                                                                              | Use direct assignment with nullable model field types, built from the C17a variants.                                                                                                                                             |
| C18        | `src/sentry/snuba/snuba_query_validator.py:223`                                                                                                                                                                                                                                                        | `validate` returns `dict[str, Any]` after normalizing.                                                                                                                       | Return a typed validated-query type carrying normalized enums and valid variants; update consumers.                                                                                                                              |
| C19        | `src/sentry/utils/types.py:21-163`                                                                                                                                                                                                                                                                     | `Type.test`'s `TypeGuard` checks only `isinstance`, so `DictType` admits `{1: "one"}`; YAML conversion can return a scalar typed as a dict; `cast("T \| None", ...)` at :46. | Make the guard check what it promises (or drop it to `bool`). Return truthful YAML results. Add false-branch tests.                                                                                                              |
| C20a       | `fixtures/stubs-for-mypy/google/cloud/storage/blob.pyi:9`                                                                                                                                                                                                                                              | `updated: datetime`; 2.18.0 returns `None` before metadata loads.                                                                                                            | Use `datetime \| None` and fix the consumers it breaks (narrow where metadata is loaded).                                                                                                                                        |
| C20b       | `fixtures/stubs-for-mypy/selenium/webdriver/support/wait.pyi:17`                                                                                                                                                                                                                                       | `until_not -> T`; 4.16.0 also returns `Literal[True]`.                                                                                                                       | Make the return type `T \| Literal[True]`.                                                                                                                                                                                       |
| C20c       | `fixtures/stubs-for-mypy/sentry_relay/processing.pyi:22`                                                                                                                                                                                                                                               | `split_chunks -> list[str]`; Relay returns structured chunk dicts.                                                                                                           | Read the installed 0.10.1 wheel (`.venv/lib/python3.13/site-packages/sentry_relay/processing.py`) and call it, then write a chunk `TypedDict`.                                                                                   |
| C21        | `src/sentry/testutils/pytest/mocking.py:112-114` (`capture_results`)                                                                                                                                                                                                                                   | Caught exceptions are recorded into a `list[T]`.                                                                                                                             | Use an outcome type of `T \| BaseException` or explicit success/error variants, and update users.                                                                                                                                |
| C22        | `tests/sentry/tasks/test_assemble.py:52` (`_NO_RELEASE`), `tests/snuba/search/test_backend.py:55` (`UNBOUNDED_DATETIME`), `tests/sentry/incidents/serializers/test_workflow_engine_data_condition.py:26`, `tests/snuba/metrics/naming_layer/test_mri.py:16,22`, preprod tests with `cast("int", None)` | Tests hide supported `None`/float inputs.                                                                                                                                    | Widen the producer signatures only along paths that really support the state (not every search backend), then pass real values. One PR per area.                                                                                 |

### Phase 3: sweep

Work packages in descending order of the sweep counter's output. Each PR clears one package subtree, or one module if the subtree is over the size target. It removes every hatch #129614 added there, applying the design rules (`Unpack` for known kwargs, truthful factories and task kwargs, typed accumulators, parsed boundaries). Before opening a PR, check whether its files overlap #129615–#129624 (`gh pr diff <n> --name-only`). If they do, write `Supersedes #N` or `Overlaps #N`. When a package turns out to be only E1/E2/E3 exemptions, record that in the Ledger instead of opening a PR.

### Phase 4: close

Run `review` on the combined campaign diff (all campaign branches merged into a scratch branch under `.work/wt/close`). Fix P1/P2 findings in new drafts. Close every Ledger row and write the final **Status**.

### Workstream R: eliminate DRF input serializers

See **Strategic workstream: eliminate DRF input serializers** for the architecture, acceptance criteria, and structural metrics. Branches use `josh/typing-contracts/<id>-<slug>`.

| ID  | Work                                                                                                                                                                                                                                                                  | Acceptance                                                                                                                                                                                                                                  |
| --- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R0  | AST inventory and audit of first-party DRF input serializers, fields, custom fields, validation/parsing/persistence hooks, context dependencies, and queries; cover `to_internal_value`, `to_representation`, `create`, `update`, `validate_*`, and `run_validation`. | Inventory and structural baseline counts recorded in this document; suspected bugs verified by executable regression tests before migration.                                                                                                |
| R1a | Migrate `ServiceHookProjectsInputSerializer` to a msgspec input schema; pass `list[int \| str]` through and separate structural parsing from service resolution; resolve the open S028 API-lint and CodeQL error-exposure findings.                                   | R workstream acceptance criteria; mixed identifiers and boolean rejection are tested behavior changes; declared input recognized by API tooling without an exemption; safe structured validation-error contract with no raw exception text. |
| R1b | Migrate `release_deploys` project input to batched resolution; measure before/after query counts and add a query-budget test.                                                                                                                                         | R workstream acceptance criteria; measurable query-count improvement recorded; query budget test proves query count is bounded by batches, not identifier count.                                                                            |
| R1c | Prove nested serializer migration with partial-update semantics: missing vs null, omitted vs empty, and nested error responses; specify the minimal shared compatibility infrastructure.                                                                              | R workstream acceptance criteria; compatibility infrastructure for nested/partial/errors is specified before R2.                                                                                                                            |
| R1d | With API team buy-in, establish first-class OpenAPI and API-lint support for msgspec input schemas and declared inputs; no exemptions.                                                                                                                                | A migrated msgspec input appears in the generated OpenAPI schema and API lint recognizes it without `api-exception`; API team aligned; gates R2.                                                                                            |
| R2  | Begin large-scale migration: migrate independent endpoint families in small draft PRs once R1d guardrails are in place; one owner for shared parsing and error-compatibility infrastructure.                                                                          | Each migrated serializer meets the R workstream acceptance criteria; shared infrastructure has one owner; no mass migration before R1d.                                                                                                     |
| R3  | Ratchet and delete: block new DRF input serializers, remove migrated custom fields, simplify vendored stubs, and delete obsolete typing exemptions and validators.                                                                                                    | No first-party DRF input serializers remain, or each remaining one is a recorded exemption.                                                                                                                                                 |

### Parallelism

One writer through C1, the pilot, so the PR template and loop are proven once. After that, up to 3 lanes in `.work/wt/<id>`, but only between items whose owned files are disjoint. C14→C15 and C17a→C17b are serial. C3 and C11 share Jira files and are serial. Phase 3 lanes take disjoint package prefixes. R0 runs before R1; R1a–R1d prove the shared parsing, error, and API-tooling interface before R2 lanes split, and R2 lanes take disjoint endpoint families with one owner for parsing and error-compatibility infrastructure. R1d requires API team coordination and gates R2. Lanes share one postgres, and `--reuse-db` test databases collide, so only one lane runs pytest at a time: hold `mkdir /Users/josh/dev/sentry/.work/pytest.lock` (retry until it succeeds) for the length of the run, then `rmdir` it. Lane and worktree mechanics follow `orchestrate`'s worktree lifecycle. Run the parent steering checkpoint after each accepted slice: update **Status** and the Ledger, and re-plan if an assumption changed.

## Acceptance

### Per PR (all must pass on the branch before `gh pr create --draft`)

```bash
.venv/bin/mypy                                                    # full tree, green
python3 -I .work/bin/escape_hatches.py diff origin/master          # every FAIL listed under "Escape hatches kept"
.venv/bin/pytest -n3 --reuse-db <focused test files>               # green
.venv/bin/prek run -q --files <changed files>                      # green
```

- The target hatches for the item are gone: `escape_hatches.py sweep <file>` shows no remaining count for the repaired symbols.
- Tests follow **Decisions → Test policy**: every added test fails when the code it guards is broken.
- Migrations under Workstream R additionally meet **Strategic workstream: eliminate DRF input serializers → Acceptance for every migrated serializer**, including zero queries in parsing, a tested resolution query budget, OpenAPI parity, API-lint recognition without exemptions, and a safe structured validation-error contract.
- Items that change a serializer response type (C6–C10, and any sweep PR that does): `make validate-api-docs` and `.venv/bin/pytest --reuse-db tests/apidocs` are green. This loop has not been timed yet; record its time in **Baseline** the first time it runs.
- The PR body follows the template below.
- After pushing, `gh pr checks <n>` ends green, or the failure is shown to reproduce on `origin/master` and is noted in the PR body.

### PR body template

Write it with the repo's `pr-writer` skill: a short reviewer cover note with no `Summary`/`Test Plan` sections and no pasted commands. It must still cover, in prose:

- **The contract:** what the type claimed, what runtime actually does, and the new type.
- **Behavior change:** a bold `**Behavior change:**` line in every PR, saying `none` or exactly what changes at runtime, for which inputs, and which test pins it.
- **Escape hatches kept:** a bold `**Escape hatches kept:**` line whenever the counter printed a `FAIL`, giving each one's category (E1/E2/E3) or, for a cast, the stated invariant. Omit it when there are none.
- **Supersedes #N / Overlaps #N / Stacked on #N:** when any applies.

#129702 is the reference example.

### Campaign done

- `python3 -I .work/bin/escape_hatches.py sweep` reports a TOTAL where every remaining count appears as an exemption in the Ledger.
- Full mypy is green on a scratch merge of all campaign branches.
- Every **Ledger** row is `merged`, `parked`, `exempt`, or `n/a`.
- Workstream R is complete: every R Ledger row is `merged`, `parked`, `exempt`, or `n/a`, and no first-party DRF input serializer remains or each remaining one has a recorded exemption.
- No Workstream R migration relies on new API-lint exemptions; generated OpenAPI and API lint recognize every migrated input schema.
- Structural metrics are recorded and point in the desired direction; the Phase 4 `review` covers the R migration diff as well.
- A Phase 4 `review` has no open P1/P2 findings.

The campaign is not "fully repaired" while any Ledger row is `todo` or `draft`, or is `parked` without a recorded cause, or while Workstream R is open.

## Needs environment

- **Downstream typing (getsentry):** a contract change to a public Sentry symbol can break getsentry's mypy. If a getsentry checkout exists at `~/dev/getsentry`, run its mypy against the campaign branch for items that change exported signatures (C1, C10, C14, C15, C18, C21). Otherwise list them in the PR body as "getsentry not checked".
- **Full pytest suite:** never run locally without a specific reason. CI on each draft covers selected tests.

## Execution boundary and non-goals

- **Integration exception (owner, 2026-11-12):** create and push the combined draft, rebase all 37 related source PR branches (including fork branches) with lease protection, keep every PR draft, and update this document. This grant overrides the branch restrictions below for this task. The two ready originals return to draft. No PR is merged or closed.
- **Authorized:** local edits and commits; pushing `josh/typing-contracts/*` branches; opening and updating campaign draft PRs; reading any PR or issue with `gh`.
- **Forbidden:** pushing to `master` or to any other branch, especially the #129615–#129624 branches; marking a PR ready; requesting review; commenting on, labeling, or closing any PR; editing CI workflows; migrations; frontend changes; changing mypy settings in `pyproject.toml` (including `warn_return_any`).
- **Non-goals:** escape hatches that existed before #129614, unless a repair has to go through them; rewriting the followups; runtime refactors that don't improve a contract; and, in Workstream R, rewriting DRF itself (`Endpoint`/`APIView`, authentication, routing, responses), replacing the output serializer protocol, adding API-lint exemptions for msgspec inputs, or building a second framework around msgspec beyond a small error adapter, OpenAPI schema integration, and lint recognition. Eliminate DRF input serializers before considering eliminating DRF itself.
- **Contract changes to surface to the owner:** each PR that changes a public signature, a serializer response type, or a stub says so under **Contract**. A response-type change that alters the generated OpenAPI spec is a public API contract change, so its PR body says so in **Behavior change**.

## Audit

This section inlines the owner's audit of #129614 (2,474-file diff; checked against `7a6446c9b5e`, re-verified at `1cd41fc29e1`). The audit summarized 45 detailed finding records. Only that summary reached this campaign, so the findings below are the complete known set. Anything else the records held is found by the Phase 3 sweep, which covers every file #129614 touched.

### What the audit established

- The criticism is right in substance. Some casts are only unnecessary, but others promise values, classes, or response fields the code never produces. The followups #129615–#129624 explain why some behavior fixes were split out. They do not make the remaining contracts sound, and several of them still use casts or `Any`.
- `**kwargs: object` is safer than `**kwargs: Any`, but neither states a known keyword schema. Known options take `Unpack[TypedDict]` or keyword-only parameters.
- Banning the spelling `cast` is not enough. With an `Any` producer, a plain annotation such as `rpc_result: SnubaTSResult = ...` can be just as false.
- An annotation is unsound even when it caused no new runtime failure. Most findings below keep the runtime behavior that predates #129614 and add a false type on top.
- The audit did not run full mypy or pytest; its isolated probes are not integration results.

Finding classes used below: **FC** false contract, **LI** lost inference (types already exist and an escape hatch drops them), **BR** behavior regression from #129614, **LB** latent bug, **ST** stub stronger than the pinned dependency, **TD** test hides a supported state, **NB** examined and not a bug (change the type only).

| ID  | Location                                                                          | Finding                                                                                                                                                                                                     | Class | Item                                            |
| --- | --------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----- | ----------------------------------------------- |
| A01 | `src/sentry/api/endpoints/organization_events.py` `_data_fn`                      | A typed `DatasetQuery` result (`EventsResponse`) is cast to `dict[str, Any]`.                                                                                                                               | LI    | C14                                             |
| A02 | `organization_events.py:584` (`scoped_dataset: Any`), `rpc_dataset_common.py:564` | RPC table-query paths lose their method signatures through an `Any` receiver, so `run_table_query`'s `EAPResponse` checks nothing.                                                                          | LI    | C14                                             |
| A03 | `src/sentry/snuba/rpc_dataset_common.py:1175`                                     | `run_top_events_timeseries_query -> Any` builds `{}` or a dict of `SnubaTSResult`. Type both the return value and the accumulator.                                                                          | LI    | C15                                             |
| A04 | `organization_events_timeseries.py` consumers                                     | The cast to `SnubaTSResult \| dict[str, SnubaTSResult]` is unchecked and broader than needed, but it is not a false runtime shape.                                                                          | LI    | C15                                             |
| A05 | `src/sentry/snuba/discover.py` `top_events_timeseries`                            | The legacy Discover/errors paths really do return the union. Do not narrow them to dict-only.                                                                                                               | NB    | C15                                             |
| A06 | `organization_events_stats.py:311,325`                                            | `rpc_result: SnubaTSResult` receives a dict, and `top_events_result: SnubaTSResult` can receive one. `Any` lets both annotations through.                                                                   | FC    | C15                                             |
| A07 | `organization_events_stats.py:107` (`check_if_results_have_data`)                 | A content predicate: either representation can be empty or non-empty. Keep it `-> bool`; never make it a type guard.                                                                                        | NB    | C15                                             |
| A08 | `src/sentry/api/fields/empty_decimal.py`, `empty_integer.py`                      | Blank input returns `cast(Decimal/int, None)`.                                                                                                                                                              | FC    | C1                                              |
| A09 | `src/sentry/integrations/gitlab/issue_sync.py:346`                                | An invalid issue key returns `cast("IssuePayload", None)`.                                                                                                                                                  | FC    | C2                                              |
| A10 | `jira/integration.py:1465`, `jira_server/integration.py:1323`                     | Ordinary unassignment sends `None` disguised as `str`. An assert or `"None"` would break valid behavior.                                                                                                    | FC    | C3                                              |
| A11 | `src/sentry/api/base.py:795`                                                      | With no environment, `environment_id and [environment_id]` is `None`, cast to `list[int]`.                                                                                                                  | FC    | C4                                              |
| A12 | `src/sentry/utils/samples.py:190`                                                 | The no-sample branch returns `None` while promising a dict.                                                                                                                                                 | FC    | C5                                              |
| A13 | `src/sentry/api/serializers/models/event.py:640`                                  | `SharedEventSerializer` deletes six keys, then claims the full response type, in which they are required.                                                                                                   | FC    | C6                                              |
| A14 | `src/sentry/api/serializers/models/pullrequest.py:140-142`                        | An empty author object is cast to a populated `Author`, and an optional URL to `str`.                                                                                                                       | FC    | C7                                              |
| A15 | `src/sentry/api/serializers/models/userreport.py:158`                             | `group=None` produces `issue=None`, which is claimed to be a dict.                                                                                                                                          | FC    | C8                                              |
| A16 | `src/sentry/replays/endpoints/project_replay_jobs_delete.py:77`                   | Four `datetime` values are cast into a `TypedDict` that declares `str`.                                                                                                                                     | FC    | C9                                              |
| A17 | `src/sentry/api/paginator.py:622,928-933`                                         | A whole page dict is advertised as a `Sequence` of rows.                                                                                                                                                    | FC    | C10                                             |
| A18 | `src/sentry/api/endpoints/organization_trace_item_stats.py:118`                   | `(dict, count)` is advertised as a sequence of dicts.                                                                                                                                                       | FC    | C10                                             |
| A19 | `src/sentry/api/paginator.py` order_by typo                                       | Already corrected on `master` even though its PR (#129615) is open. Check the code, not the PR status.                                                                                                      | NB    | C10                                             |
| A20 | `src/sentry/integrations/jira/client.py:171,212`                                  | Plain nested JSON is cast to the HTTP wrapper classes `MappingApiResponse`/`SequenceApiResponse`.                                                                                                           | FC    | C11                                             |
| A21 | `src/sentry/snuba/metrics/mqb_query_transformer.py:316,334`                       | `Sequence[int]` project IDs are cast to `Sequence[Project]`. The resolver's generic fallback (`metrics/fields/base.py`) reads project attributes, although known-entity branches return before reaching it. | FC    | C12                                             |
| A22 | `src/sentry/services/eventstore/snuba/backend.py:536`                             | String event IDs are cast to `Sequence[int]`. The filter mapping needs value types per key.                                                                                                                 | FC    | C13                                             |
| A23 | `src/sentry/api/serializers/rest_framework/base.py:73`                            | `convert_dict_key_case(obj: T) -> T` renames keys, so a `TypedDict` requiring `snake_key` comes back as `snakeKey`.                                                                                         | FC    | C16                                             |
| A24 | `src/sentry/api/serializers/rest_framework/dashboard.py:465`                      | In `_get_attr(..., empty_value: T) -> T`, the fallback picks the claimed type of `Any` data.                                                                                                                | FC    | C17a                                            |
| A25 | `dashboard.py:1347-1353,1586-1600`                                                | `None` is cast to `int`, and `setattr(widget, "widget_type", None)` hides model fields that are nullable.                                                                                                   | FC    | C17b                                            |
| A26 | `src/sentry/snuba/snuba_query_validator.py:223`                                   | `validate` normalizes fields and checks query/event-type combinations, then returns `dict[str, Any]`.                                                                                                       | LI    | C18                                             |
| A27 | `src/sentry/utils/types.py:51,126`                                                | `Type.test`'s `TypeGuard` checks only `isinstance`, while `DictType` promises `str` keys: `{1: "one"}` passes. YAML conversion can return a scalar typed as a dict.                                         | FC    | C19                                             |
| A28 | `fixtures/stubs-for-mypy/google/cloud/storage/blob.pyi:9`                         | `updated: datetime`, but GCS 2.18.0 returns `None` before metadata is loaded.                                                                                                                               | ST    | C20a                                            |
| A29 | `fixtures/stubs-for-mypy/selenium/webdriver/support/wait.pyi:17`                  | `until_not -> T`, but Selenium 4.16.0 also returns `Literal[True]` on an ignored exception.                                                                                                                 | ST    | C20b                                            |
| A30 | `fixtures/stubs-for-mypy/sentry_relay/processing.pyi:22`                          | `split_chunks -> list[str]`, but Relay's own tests receive structured chunk dicts. Verify against the installed wheel.                                                                                      | ST    | C20c                                            |
| A31 | `src/sentry/testutils/pytest/mocking.py:112-114`                                  | `capture_results` records caught exceptions into an accumulator typed as holding only `T`.                                                                                                                  | FC    | C21                                             |
| A32 | `tests/sentry/tasks/test_assemble.py:52`                                          | `_NO_RELEASE = cast(str, None)` hides supported artifact assembly without a release.                                                                                                                        | TD    | C22                                             |
| A33 | `tests/snuba/search/test_backend.py:55`                                           | `UNBOUNDED_DATETIME = cast("datetime", None)` hides supported unbounded searches. Widen only the paths that support them.                                                                                   | TD    | C22                                             |
| A34 | `tests/sentry/incidents/serializers/test_workflow_engine_data_condition.py:26`    | `_float_comparison` returns a float typed as a union that excludes floats.                                                                                                                                  | TD    | C22                                             |
| A35 | `src/sentry/integrations/slack/unfurl/dashboards.py:153,250`                      | The added `assert widget.widget_type is not None` turns the null-type skip into a crash.                                                                                                                    | BR    | B1                                              |
| A36 | `src/sentry/utils/concurrent.py:270`                                              | The `FutureSet(Iterable)` annotation admits generators, but the constructor iterates its argument twice, so a generator gets no completion callback.                                                        | LB    | B2                                              |
| A37 | `src/sentry/api/endpoints/organization_stats_summary.py:174`                      | A `str \| None` CSV is cast to `str`. Django writes `b"None"` rather than raising.                                                                                                                          | NB/LB | B3                                              |
| A38 | #129616 (msteams)                                                                 | The followup still casts the Teams result while changing `.get("id")` to `["id"]`.                                                                                                                          | FC    | P3 `src/sentry/integrations`; supersede #129616 |
| A39 | #129620 (releases artifacts)                                                      | The followup casts the artifact schema after checking only the outer shape.                                                                                                                                 | FC    | P3 `src/sentry/api`; supersede #129620          |
| A40 | #129624 (projects allowed domains)                                                | The followup still uses `Any`/`list[Any]`.                                                                                                                                                                  | LI    | P3 `src/sentry/api`; supersede #129624          |
| A41 | Sweep-wide patterns named by the audit                                            | Known `**kwargs` typed as `object`/`Any`, untruthful factories and task kwargs, normalized argument defaults, metrics parameter schemas.                                                                    | LI    | P3 (every package)                              |

Also from the audit: some suspicious fallthroughs are already constrained by earlier validation, and some assertions reflect real internal invariants. Before treating either as a bug, read the producer.

## Ledger

Statuses: `todo`, `draft #N`, `merged #N`, `parked: <cause>; retry when <condition>`, `exempt: <category>` (sweep packages only), `n/a: <reason>`. Every row is updated in place, and the campaign is done only when no row is `todo` or `draft`.

### Items

| ID    | Status         | Notes                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ----- | -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| G1    | n/a: done      | Script at `.work/bin/escape_hatches.py` (untracked); sweep re-run at `de37779b53f`.                                                                                                                                                                                                                                                                                                                                                                                           |
| B1    | draft #129704  | Explicit skip; `build_widget_timeseries_params` raises its `ValueError` again. One test, sharing the unsupported-type skip test's body.                                                                                                                                                                                                                                                                                                                                       |
| B2    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| B3    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C1    | merged #129702 | Overrides deleted; `MissedMarginField` typed; no new tests (covered by `test_resolve_age` and mypy).                                                                                                                                                                                                                                                                                                                                                                          |
| C2    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C3    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C4    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C5    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C6    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C7    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C8    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C9    | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C10   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C11   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C12   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C13   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C14   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C15   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C16   | todo           | Prefer R2 migration of `CamelSnakeSerializer` over repairing `convert_dict_key_case`; keep row until decided.                                                                                                                                                                                                                                                                                                                                                                 |
| C17a  | todo           | Dashboard DRF input serializer; prefer R2 migration over extending `ValidatedData` scaffolding.                                                                                                                                                                                                                                                                                                                                                                               |
| C17b  | todo           | Depends on C17a; migrate with the dashboard input serializer under R2 where practical.                                                                                                                                                                                                                                                                                                                                                                                        |
| C18   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C19   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C20a  | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C20b  | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C20c  | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C21   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| C22   | todo           |                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| R0    | n/a: done      | AST inventory in **R0 inventory**; baseline 394 DRF serializer classes, 297 input serializers (206 simple, 60 medium, 31 complex), 23 parse-I/O.                                                                                                                                                                                                                                                                                                                              |
| R1a   | draft #135468  | msgspec input schema; mixed identifiers accepted, boolean identifiers rejected; endpoint tests pin both. Declared `@extend_schema(request=ServiceHookProjectsInput)` and shared safe field errors resolve the S028 and CodeQL findings without exemptions; stacked on R1d.                                                                                                                                                                                                    |
| R1b   | draft #135484  | Release-deploy input uses msgspec; `projects` resolves through shared `resolve_projects_by_identifiers` in one organization-scoped batched query with explicit scope checks; omitted projects keep the release fallback and explicit null stays rejected. Helper tests cover mixed identifiers, missing/invalid refs, slug-only, and scope denial; query-budget test pins one batched project lookup (five project-table queries total for five slugs).                       |
| R1c   | draft #135490  | Project-key PUT and POST use nested msgspec structs; missing-vs-null rate-limit and loader-option semantics, unknown loader keys, partial merges, and nested error paths are preserved and tested. POST keeps public/secret key material out of the public schema through Struct omission support, and the legacy DRF project-key input module is removed. Shared adapter resolves nested struct error paths and supports strict parsing opt-out for DRF-compatible coercion. |
| R1d   | draft #135483  | Adds `MsgspecStructSerializerExtension`/schema conversion, Struct schema omission/deprecation overrides, and API-lint recognition for `msgspec.convert`, `msgspec.json.decode`, and shared `parse_input` calls without exemptions; needs API-team review/buy-in and gates R2.                                                                                                                                                                                                 |
| R2    | todo           | Begin large-scale endpoint-family migrations after R1d; one owner for shared parsing/error infrastructure.                                                                                                                                                                                                                                                                                                                                                                    |
| R3    | todo           | Ratchet and delete: block new DRF input serializers; remove custom fields, stubs, and exemptions.                                                                                                                                                                                                                                                                                                                                                                             |
| Close | todo           | Phase 4 review                                                                                                                                                                                                                                                                                                                                                                                                                                                                |

### Discovered during the campaign

Record findings here that come up mid-campaign and need their own work (Charter 6, delegated open questions, getsentry breakage), each with an ID `D<n>`, location, finding, and status.

| ID  | Location | Finding | Status |
| --- | -------- | ------- | ------ |

### Sweep packages (Phase 3)

The counts are hatches #129614 added that remain, measured on `master` at `de37779b53f` (open campaign drafts not applied). Refresh a row with `escape_hatches.py sweep <package>/` when its PR opens. A package that a Phase 2 item partly covers still needs its own row closed.

| Package                          | cast | Any | ignore | reflection | Status |
| -------------------------------- | ---- | --- | ------ | ---------- | ------ |
| `src/sentry/testutils`           | 31   | 538 | 0      | 8          | todo   |
| `src/sentry/api`                 | 219  | 188 | 2      | 7          | todo   |
| `src/sentry/integrations`        | 121  | 155 | 1      | 0          | todo   |
| `fixtures/stubs-for-mypy`        | 0    | 161 | 0      | 0          | todo   |
| `tests/sentry/utils`             | 14   | 144 | 1      | 1          | todo   |
| `src/sentry/utils`               | 28   | 121 | 0      | 4          | todo   |
| `tests/sentry/integrations`      | 19   | 133 | 0      | 0          | todo   |
| `tests/sentry/seer`              | 5    | 124 | 0      | 0          | todo   |
| `tests/sentry/api`               | 28   | 85  | 0      | 4          | todo   |
| `src/sentry/lang`                | 2    | 114 | 0      | 0          | todo   |
| `src/sentry/interfaces`          | 1    | 113 | 0      | 1          | todo   |
| `src/social_auth/backends`       | 6    | 103 | 0      | 3          | todo   |
| `src/sentry/db`                  | 14   | 90  | 7      | 0          | todo   |
| `tests/sentry/tasks`             | 46   | 58  | 0      | 0          | todo   |
| `tests/snuba/api`                | 0    | 95  | 0      | 0          | todo   |
| `tests/sentry/preprod`           | 25   | 68  | 0      | 0          | todo   |
| `src/sentry/models`              | 33   | 44  | 0      | 5          | todo   |
| `src/sentry/monitors`            | 17   | 55  | 0      | 2          | todo   |
| `src/sentry/snuba`               | 30   | 37  | 0      | 0          | todo   |
| `src/sentry/sentry_apps`         | 7    | 52  | 0      | 0          | todo   |
| `src/sentry/tagstore`            | 19   | 39  | 0      | 0          | todo   |
| `src/sentry/search`              | 24   | 28  | 1      | 1          | todo   |
| `tests/sentry/middleware`        | 3    | 47  | 1      | 0          | todo   |
| `src/sentry/seer`                | 5    | 44  | 0      | 0          | todo   |
| `tests/sentry/profiles`          | 12   | 37  | 0      | 0          | todo   |
| `fixtures/integrations`          | 4    | 34  | 0      | 0          | todo   |
| `src/sentry/grouping`            | 4    | 34  | 0      | 0          | todo   |
| `src/sentry/replays`             | 12   | 26  | 0      | 0          | todo   |
| `src/sentry/discover`            | 12   | 24  | 0      | 0          | todo   |
| `src/sentry/identity`            | 28   | 7   | 0      | 0          | todo   |
| `tests/sentry/spans`             | 23   | 6   | 0      | 0          | todo   |
| `src/sentry/tasks`               | 6    | 22  | 0      | 0          | todo   |
| `src/social_auth`                | 6    | 21  | 0      | 1          | todo   |
| `src/sentry/apidocs`             | 17   | 9   | 0      | 0          | todo   |
| `src/sentry/tsdb`                | 21   | 5   | 0      | 0          | todo   |
| `src/sentry/uptime`              | 5    | 21  | 0      | 0          | todo   |
| `src/sentry/issues`              | 18   | 7   | 0      | 0          | todo   |
| `tests/sentry/auth`              | 16   | 6   | 0      | 3          | todo   |
| `src/sentry/core`                | 18   | 2   | 0      | 4          | todo   |
| `tests/sentry/search`            | 0    | 24  | 0      | 0          | todo   |
| `src/sentry/backup`              | 3    | 19  | 0      | 0          | todo   |
| `tests/relay_integration`        | 0    | 21  | 0      | 0          | todo   |
| `tests/sentry/core`              | 2    | 19  | 0      | 0          | todo   |
| `src/sentry/releases`            | 3    | 16  | 0      | 1          | todo   |
| `src/sentry/services`            | 11   | 9   | 0      | 0          | todo   |
| `src/sentry/web`                 | 4    | 12  | 0      | 2          | todo   |
| `tests/sentry/identity`          | 2    | 15  | 0      | 0          | todo   |
| `tests/sentry/notifications`     | 7    | 8   | 0      | 2          | todo   |
| `tests/sentry/uptime`            | 4    | 13  | 0      | 0          | todo   |
| `tests/sentry/web`               | 3    | 11  | 0      | 3          | todo   |
| `src/sentry/similarity`          | 16   | 0   | 0      | 0          | todo   |
| `tests/sentry/issues`            | 7    | 9   | 0      | 0          | todo   |
| `tests/sentry/monitors`          | 0    | 16  | 0      | 0          | todo   |
| `tests/snuba`                    | 8    | 8   | 0      | 0          | todo   |
| `tests/sentry/migrations`        | 0    | 15  | 0      | 0          | todo   |
| `tests/sentry/services`          | 11   | 4   | 0      | 0          | todo   |
| `tests/snuba/search`             | 10   | 5   | 0      | 0          | todo   |
| `tests/snuba/tasks`              | 0    | 15  | 0      | 0          | todo   |
| `src/sentry`                     | 12   | 0   | 0      | 2          | todo   |
| `src/sentry/management`          | 12   | 2   | 0      | 0          | todo   |
| `src/sentry/net`                 | 1    | 13  | 0      | 0          | todo   |
| `tests/sentry/buffer`            | 1    | 12  | 0      | 0          | todo   |
| `tests/sentry/dashboards`        | 0    | 12  | 0      | 0          | todo   |
| `tests/sentry/investigations`    | 8    | 4   | 0      | 0          | todo   |
| `src/sentry/explore`             | 10   | 1   | 0      | 0          | todo   |
| `src/sentry/plugins`             | 1    | 9   | 0      | 0          | todo   |
| `src/sentry/relay`               | 6    | 4   | 0      | 0          | todo   |
| `src/sentry/shared_integrations` | 2    | 8   | 0      | 0          | todo   |
| `tests/sentry/incidents`         | 9    | 0   | 0      | 1          | todo   |
| `tests/sentry/rules`             | 6    | 4   | 0      | 0          | todo   |
| `tests/sentry/event_manager`     | 2    | 7   | 0      | 0          | todo   |
| `tests/sentry/features`          | 3    | 6   | 0      | 0          | todo   |
| `tests/symbolicator`             | 8    | 1   | 0      | 0          | todo   |
| `src/bitfield`                   | 3    | 5   | 0      | 0          | todo   |
| `src/sentry/release_health`      | 8    | 0   | 0      | 0          | todo   |
| `src/sentry/toolbar`             | 0    | 8   | 0      | 0          | todo   |
| `tests/sentry/dynamic_sampling`  | 4    | 4   | 0      | 0          | todo   |
| `tests/sentry/models`            | 3    | 4   | 0      | 1          | todo   |
| `tests/snuba/sessions`           | 0    | 8   | 0      | 0          | todo   |
| `fixtures/sudo_testutils.py`     | 1    | 6   | 0      | 0          | todo   |
| `src/sentry/attachments`         | 6    | 1   | 0      | 0          | todo   |
| `src/sentry/flags`               | 5    | 2   | 0      | 0          | todo   |
| `src/sentry/incidents`           | 1    | 4   | 0      | 2          | todo   |
| `src/sentry/notebooks`           | 3    | 4   | 0      | 0          | todo   |
| `src/sentry/receivers`           | 2    | 5   | 0      | 0          | todo   |
| `tests/sentry/issue_detection`   | 7    | 0   | 0      | 0          | todo   |
| `tests/sentry/sudo`              | 3    | 0   | 0      | 4          | todo   |
| `src/sentry/new_migrations`      | 3    | 2   | 0      | 1          | todo   |
| `src/sentry/notifications`       | 5    | 1   | 0      | 0          | todo   |
| `tests/sentry/apidocs`           | 3    | 3   | 0      | 0          | todo   |
| `tests/sentry/sentry_apps`       | 2    | 4   | 0      | 0          | todo   |
| `fixtures/page_objects`          | 1    | 4   | 0      | 0          | todo   |
| `src/sentry/stacktraces`         | 0    | 5   | 0      | 0          | todo   |
| `src/sentry/users`               | 5    | 0   | 0      | 0          | todo   |
| `src/sentry/workflow_engine`     | 3    | 0   | 0      | 2          | todo   |
| `tests/relay_integration/lang`   | 0    | 5   | 0      | 0          | todo   |
| `tests/sentry/db`                | 3    | 2   | 0      | 0          | todo   |
| `fixtures/sdk_crash_detection`   | 0    | 4   | 0      | 0          | todo   |
| `src/sentry/hybridcloud`         | 2    | 0   | 0      | 2          | todo   |
| `src/sentry/ingest`              | 1    | 3   | 0      | 0          | todo   |
| `src/sentry/options`             | 2    | 2   | 0      | 0          | todo   |
| `src/sentry/profiles`            | 4    | 0   | 0      | 0          | todo   |
| `src/sentry/spans`               | 2    | 2   | 0      | 0          | todo   |
| `tests/acceptance`               | 1    | 1   | 0      | 2          | todo   |
| `tests/apigw`                    | 2    | 2   | 0      | 0          | todo   |
| `tests/sentry/lang`              | 0    | 4   | 0      | 0          | todo   |
| `tests/sentry/processing_errors` | 1    | 3   | 0      | 0          | todo   |
| `tests/sentry/replays`           | 2    | 2   | 0      | 0          | todo   |
| `tests/sentry/scm`               | 0    | 4   | 0      | 0          | todo   |
| `tests/sentry/snuba`             | 1    | 3   | 0      | 0          | todo   |
| `src/apigw`                      | 2    | 1   | 0      | 0          | todo   |
| `src/sentry/auth`                | 2    | 1   | 0      | 0          | todo   |
| `src/sentry/cache`               | 2    | 1   | 0      | 0          | todo   |
| `src/sentry/dashboards`          | 3    | 0   | 0      | 0          | todo   |
| `src/sentry/investigations`      | 2    | 1   | 0      | 0          | todo   |
| `src/sentry/metrics`             | 3    | 0   | 0      | 0          | todo   |
| `src/sentry/templatetags`        | 1    | 0   | 0      | 2          | todo   |
| `tests/sentry/feedback`          | 3    | 0   | 0      | 0          | todo   |
| `tests/sentry/hybridcloud`       | 1    | 1   | 0      | 1          | todo   |
| `tests/sentry/options`           | 2    | 1   | 0      | 0          | todo   |
| `tests/sentry/release_health`    | 0    | 3   | 0      | 0          | todo   |
| `tests/sentry`                   | 0    | 1   | 0      | 2          | todo   |
| `src/sentry/data_export`         | 1    | 1   | 0      | 0          | todo   |
| `src/sentry/digests`             | 2    | 0   | 0      | 0          | todo   |
| `src/sentry/loader`              | 2    | 0   | 0      | 0          | todo   |
| `src/sentry/logging`             | 0    | 2   | 0      | 0          | todo   |
| `src/sentry/middleware`          | 0    | 0   | 0      | 2          | todo   |
| `src/sentry/preprod`             | 2    | 0   | 0      | 0          | todo   |
| `src/sentry/silo`                | 1    | 1   | 0      | 0          | todo   |
| `tests/sentry/eventstream`       | 2    | 0   | 0      | 0          | todo   |
| `tests/sentry/explore`           | 0    | 2   | 0      | 0          | todo   |
| `tests/sentry/ingest`            | 0    | 2   | 0      | 0          | todo   |
| `tests/sentry/mail`              | 1    | 1   | 0      | 0          | todo   |
| `tests/sentry/metrics`           | 0    | 0   | 0      | 2          | todo   |
| `tests/sentry/pipeline`          | 0    | 2   | 0      | 0          | todo   |
| `tests/sentry/relocation`        | 2    | 0   | 0      | 0          | todo   |
| `tests/sentry/sentry_metrics`    | 2    | 0   | 0      | 0          | todo   |
| `tests/sentry/tagstore`          | 0    | 2   | 0      | 0          | todo   |
| `tests/sentry/workflow_engine`   | 0    | 2   | 0      | 0          | todo   |
| `tests/snuba/tsdb`               | 0    | 2   | 0      | 0          | todo   |
| `src/apigw/views`                | 1    | 0   | 0      | 0          | todo   |
| `src/sentry/adoption`            | 1    | 0   | 0      | 0          | todo   |
| `src/sentry/assistant`           | 0    | 1   | 0      | 0          | todo   |
| `src/sentry/conf`                | 0    | 1   | 0      | 0          | todo   |
| `src/sentry/dynamic_sampling`    | 1    | 0   | 0      | 0          | todo   |
| `src/sentry/feedback`            | 0    | 1   | 0      | 0          | todo   |
| `src/sentry/mail`                | 1    | 0   | 0      | 0          | todo   |
| `src/sentry/projectoptions`      | 0    | 1   | 0      | 0          | todo   |
| `src/sentry/rules`               | 0    | 1   | 0      | 0          | todo   |
| `src/sentry/runner`              | 1    | 0   | 0      | 0          | todo   |
| `tests/apidocs/endpoints`        | 0    | 1   | 0      | 0          | todo   |
| `tests/sentry/analytics`         | 0    | 1   | 0      | 0          | todo   |
| `tests/sentry/debug_files`       | 0    | 0   | 0      | 1          | todo   |
| `tests/sentry/receivers`         | 0    | 1   | 0      | 0          | todo   |
| `tests/sentry/relay`             | 0    | 1   | 0      | 0          | todo   |
| `tests/sentry/releases`          | 0    | 1   | 0      | 0          | todo   |
| `tests/sentry/runner`            | 0    | 1   | 0      | 0          | todo   |
| `tests/sentry/tsdb`              | 1    | 0   | 0      | 0          | todo   |
| `tests/snuba/tagstore`           | 1    | 0   | 0      | 0          | todo   |

## Appendix: `escape_hatches.py`

Counts by AST, resolving `typing`/`typing_extensions` imports and aliases and parsing quoted annotations. `diff [BASE]` compares changed files (renamed files against their old path) with the merge base: it exits 1 when any FATAL category grows, and reports new `src/` asserts and guards as `note`. `sweep [PREFIX]` reports, for files #129614 touched, how many hatches remain above their pre-#129614 counts.

```python
import ast
import io
import subprocess
import sys
import tokenize
import warnings
from collections import Counter, defaultdict

TYPING = {"typing", "typing_extensions"}
FATAL = ("cast", "Any", "type-ignore", "no_type_check", "fixed-name-reflection")
NOTE = ("assert", "TypeGuard/TypeIs")
STRICT_TYPES_COMMIT = "ae29b66fe41a4b1919f69f01a8918c3372a6adf7"


def count(source: str, path: str = "") -> Counter[str]:
    tree = ast.parse(source)
    names: dict[str, str] = {}
    modules: set[str] = set()
    tracked = ("cast", "Any", "no_type_check", "TypeGuard", "TypeIs")
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in TYPING:
            for alias in node.names:
                if alias.name in tracked:
                    names[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in TYPING:
                    modules.add(alias.asname or alias.name)

    def kind(node: ast.expr) -> str | None:
        if isinstance(node, ast.Name):
            return names.get(node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in modules and node.attr in tracked:
                return node.attr
        return None

    found: Counter[str] = Counter()
    is_test = path.startswith("tests/") or "/tests/" in path or "/testutils/" in path

    def visit(root: ast.AST) -> None:
        for node in ast.walk(root):
            if isinstance(node, ast.Assert) and not is_test:
                found["assert"] += 1
            elif isinstance(node, ast.Call):
                if kind(node.func) == "cast":
                    found["cast"] += 1
                elif (
                    isinstance(node.func, ast.Name)
                    and node.func.id in ("getattr", "setattr")
                    and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)
                ):
                    found["fixed-name-reflection"] += 1
            elif isinstance(node, (ast.Name, ast.Attribute)):
                match kind(node):
                    case "Any":
                        found["Any"] += 1
                    case "no_type_check":
                        found["no_type_check"] += 1
                    case "TypeGuard" | "TypeIs":
                        found["TypeGuard/TypeIs"] += 1
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "Any" in node.value:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    try:
                        visit(ast.parse(node.value, mode="eval"))
                    except (SyntaxError, ValueError):
                        pass

    visit(tree)
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and token.string.lstrip("# ").startswith("type: ignore"):
            found["type-ignore"] += 1
    return found


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True)


def at(rev: str | None, path: str) -> Counter[str]:
    if rev is None:
        try:
            with open(path) as f:
                return count(f.read(), path)
        except FileNotFoundError:
            return Counter()
    result = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True, text=True)
    return count(result.stdout, path) if result.returncode == 0 else Counter()


def diff(base: str) -> int:
    merge_base = git("merge-base", base, "HEAD").strip()
    status = git("diff", "--name-status", "--find-renames", "--diff-filter=AMR", merge_base, "--", "*.py", "*.pyi")
    worse = False
    for line in status.splitlines():
        old_path, path = line.split("\t")[1], line.split("\t")[-1]
        before, after = at(merge_base, old_path), at(None, path)
        for key in FATAL + NOTE:
            delta = after[key] - before[key]
            if delta:
                fatal = key in FATAL and delta > 0
                worse |= fatal
                tag = "FAIL" if fatal else "note" if delta > 0 else "ok"
                print(f"{tag}\t{path}\t{key}\t{before[key]} -> {after[key]}")
    return 1 if worse else 0


def sweep(prefix: str) -> int:
    paths = git(
        "diff", "--name-only", "--diff-filter=AM", f"{STRICT_TYPES_COMMIT}~1", STRICT_TYPES_COMMIT,
        "--", "*.py", "*.pyi",
    ).split()
    remaining: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for path in paths:
        if not path.startswith(prefix):
            continue
        before, now = at(f"{STRICT_TYPES_COMMIT}~1", path), at(None, path)
        parts = path.split("/")
        package = "/".join(parts[:3] if parts[0] in ("src", "tests") and len(parts) > 3 else parts[:2])
        for key in FATAL:
            excess = now[key] - before[key]
            if excess > 0:
                remaining[package][key] += excess
                if prefix:
                    print(f"{path}\t{key}\t+{excess}")
    total: Counter[str] = Counter()
    for package, counts in sorted(remaining.items(), key=lambda kv: -sum(kv[1].values())):
        total += counts
        print(f"{package}\t" + "\t".join(f"{k}={counts[k]}" for k in FATAL if counts[k]))
    print("TOTAL\t" + "\t".join(f"{k}={total[k]}" for k in FATAL))
    return 1 if total else 0


if __name__ == "__main__":
    command, *rest = sys.argv[1:] or ["diff"]
    if command == "diff":
        sys.exit(diff(rest[0] if rest else "origin/master"))
    if command == "sweep":
        sys.exit(sweep(rest[0] if rest else ""))
    sys.exit(f"usage: {sys.argv[0]} diff [BASE] | sweep [PATH_PREFIX]")
```

## Appendix: R0 inventory script

Run from the repository root with `.venv/bin/python`.

```python
from __future__ import annotations

import ast
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path("src")
TEST_ROOT = Path("tests")
DRF_SERIALIZER_BASES = {
    "rest_framework.serializers.Serializer",
    "rest_framework.serializers.ModelSerializer",
    "rest_framework.serializers.BaseSerializer",
    "rest_framework.serializers.ListSerializer",
    "rest_framework.serializers.HyperlinkedModelSerializer",
}
DRF_FIELD_BASES = {
    "rest_framework.serializers.Field",
    "rest_framework.fields.Field",
    "rest_framework.relations.RelatedField",
    "rest_framework.relations.RelatedField",
    "rest_framework.fields.ModelField",
}
QUERY_METHODS = {
    "get",
    "filter",
    "all",
    "exists",
    "select_related",
    "prefetch_related",
    "values",
    "values_list",
    "aggregate",
    "count",
    "first",
    "last",
    "update",
    "delete",
    "bulk_create",
    "bulk_update",
    "create",
}
PARSE_METHODS = ("validate", "to_internal_value", "run_validation")


@dataclass
class ClassRecord:
    name: str
    fqn: str
    path: str
    line: int
    bases: list[str] = field(default_factory=list)
    base_generic_args: list[int] = field(default_factory=list)
    validation_methods: int = 0
    methods: dict[str, int] = field(default_factory=dict)
    fields: list[str] = field(default_factory=list)
    field_refs: list[str] = field(default_factory=list)
    child_refs: list[str] = field(default_factory=list)
    arg_refs: list[str] = field(default_factory=list)
    custom_fields: list[str] = field(default_factory=list)
    nested_fields: list[str] = field(default_factory=list)
    context_lines: list[int] = field(default_factory=list)
    parse_query_lines: list[int] = field(default_factory=list)
    other_query_lines: list[int] = field(default_factory=list)
    persistence_hook: bool = False
    persistence_lines: list[int] = field(default_factory=list)
    validation_loc: int = 0
    is_input: bool = False
    complexity: str = ""


def attr_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        return attr_name(node.value)
    return None


def chain(node: ast.AST) -> list[str]:
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    return list(reversed(parts))


def module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def file_is_package(path: Path) -> bool:
    return path.name == "__init__.py"


def collect_imports(tree: ast.Module, path: Path) -> dict[str, str]:
    module = module_name(path)
    imported: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module or ""
            else:
                parts = module.split(".")
                if not file_is_package(path):
                    parts = parts[:-1]
                if node.level > 1:
                    parts = parts[: -(node.level - 1)]
                base = ".".join(parts + ([node.module] if node.module else []))
            for alias in node.names:
                local = alias.asname or alias.name
                imported[local] = f"{base}.{alias.name}" if base else alias.name
        elif isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name
                imported[local] = alias.name
    return imported


def resolve_expr(node: ast.AST, imports: dict[str, str], module: str) -> str:
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Name):
        return imports.get(node.id, f"{module}.{node.id}")
    if isinstance(node, ast.Attribute):
        parts = chain(node)
        if parts and parts[0] in imports:
            return ".".join([imports[parts[0]], *parts[1:]])
        return ".".join(parts)
    return ""


def is_query_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    parts = chain(node.func)
    if not parts or parts[-1] not in QUERY_METHODS:
        return False
    if "objects" in parts or parts[-1] in {"save", "delete"}:
        return True
    return False


def analyze_file(path: Path) -> list[ClassRecord]:
    source = path.read_text()
    tree = ast.parse(source)
    imports = collect_imports(tree, path)
    module = module_name(path)
    records: list[ClassRecord] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        bases = [resolve_expr(base, imports, module) for base in node.bases]
        generic_args = []
        for base in node.bases:
            if isinstance(base, ast.Subscript):
                slice_node = base.slice
                generic_args.append(len(slice_node.elts) if isinstance(slice_node, ast.Tuple) else 1)
        record = ClassRecord(
            name=node.name,
            fqn=f"{module}.{node.name}",
            path=str(path),
            line=node.lineno,
            bases=bases,
            base_generic_args=generic_args,
        )
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                record.methods[stmt.name] = stmt.lineno
                if stmt.name in PARSE_METHODS or stmt.name.startswith("validate_"):
                    record.validation_loc += (stmt.end_lineno or stmt.lineno) - stmt.lineno + 1
                    record.validation_methods += 1
                for child in ast.walk(stmt):
                    if isinstance(child, ast.Attribute) and chain(child)[-2:] == ["self", "context"]:
                        record.context_lines.append(getattr(child, "lineno", 0))
                    if is_query_call(child):
                        line = getattr(child, "lineno", 0)
                        if stmt.name in PARSE_METHODS or stmt.name.startswith("validate_"):
                            record.parse_query_lines.append(line)
                        else:
                            record.other_query_lines.append(line)
                    if isinstance(child, ast.Call) and attr_name(child.func) in {"save", "delete"}:
                        record.persistence_lines.append(getattr(child, "lineno", 0))
                if stmt.name in {"create", "update"}:
                    record.persistence_hook = True
            elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
                value = stmt.value
                if not isinstance(value, ast.Call):
                    continue
                resolved = resolve_expr(value.func, imports, module)
                simple = resolved.rsplit(".", 1)[-1]
                if not simple.endswith("Field") and not simple.endswith("Serializer"):
                    continue
                record.fields.append(simple)
                record.field_refs.append(resolved)
                for kw in value.keywords:
                    if kw.arg == "child":
                        child_resolved = resolve_expr(kw.value, imports, module)
                        if child_resolved.rsplit(".", 1)[-1].endswith(("Field", "Serializer")):
                            record.child_refs.append(child_resolved)
                for arg in value.args:
                    arg_resolved = resolve_expr(arg, imports, module)
                    if arg_resolved.rsplit(".", 1)[-1].endswith("Serializer"):
                        record.arg_refs.append(arg_resolved)
        records.append(record)
    return records


def main() -> int:
    paths = sorted(ROOT.rglob("*.py"))
    all_classes: list[ClassRecord] = []
    for path in paths:
        all_classes.extend(analyze_file(path))

    by_fqn = {record.fqn: record for record in all_classes}
    drf_serializers: set[str] = set()
    drf_fields: set[str] = set()
    changed = True
    while changed:
        changed = False
        for record in all_classes:
            if record.fqn in drf_serializers or record.fqn in drf_fields:
                continue
            if any(base in DRF_SERIALIZER_BASES or base in drf_serializers for base in record.bases):
                drf_serializers.add(record.fqn)
                changed = True
            if any(base in DRF_FIELD_BASES or base in drf_fields for base in record.bases):
                drf_fields.add(record.fqn)
                changed = True

    serializer_records = [by_fqn[fqn] for fqn in sorted(drf_serializers)]
    field_records = [by_fqn[fqn] for fqn in sorted(drf_fields)]

    for record in serializer_records:
        for base in record.bases:
            if base in drf_fields:
                record.custom_fields.append(base)
        for ref in record.field_refs + record.child_refs:
            if ref in drf_fields:
                record.custom_fields.append(ref)
        for ref in record.field_refs + record.child_refs + record.arg_refs:
            if ref in drf_serializers:
                record.nested_fields.append(ref)
        record.fields = list(dict.fromkeys(record.fields))
        record.custom_fields = list(dict.fromkeys(record.custom_fields))
        record.nested_fields = list(dict.fromkeys(record.nested_fields))

    usage_with_data: set[str] = set()
    serializer_simple_names = {record.name: record.fqn for record in serializer_records}
    for path in list(paths) + sorted(TEST_ROOT.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text())
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = attr_name(node.func)
                if name in serializer_simple_names and any(kw.arg == "data" for kw in node.keywords):
                    usage_with_data.add(name)

    def has_input_hooks(record: ClassRecord) -> bool:
        return any(
            name in {"create", "update", "to_internal_value", "run_validation"} or name.startswith("validate")
            for name in record.methods
        )

    def is_input(record: ClassRecord) -> bool:
        return record.name in usage_with_data or has_input_hooks(record)

    def complexity(record: ClassRecord) -> str:
        if record.parse_query_lines or record.other_query_lines or record.persistence_hook or record.persistence_lines:
            return "complex"
        if (
            record.context_lines
            or record.nested_fields
            or record.custom_fields
            or len(record.fields) > 4
            or record.validation_loc > 20
        ):
            return "medium"
        return "simple"

    for record in serializer_records:
        record.is_input = is_input(record)
        record.complexity = complexity(record)

    input_serializers = [record for record in serializer_records if record.is_input]
    production_input = [record for record in input_serializers if not record.path.startswith("src/sentry/testutils/")]
    parse_io_serializers = [record for record in input_serializers if record.parse_query_lines]
    io_serializers = [
        record
        for record in input_serializers
        if record.parse_query_lines or record.other_query_lines or record.persistence_hook
    ]
    field_io = [record for record in field_records if record.parse_query_lines or record.other_query_lines or record.persistence_hook]
    fields_parse_io = [record for record in field_records if record.parse_query_lines]
    validation_serializers = [
        record
        for record in input_serializers
        if any(name in record.methods for name in PARSE_METHODS) or any(name.startswith("validate_") for name in record.methods)
    ]
    persistence_serializers = [record for record in input_serializers if record.persistence_hook]
    context_serializers = [record for record in input_serializers if record.context_lines]
    nested_serializers = [record for record in input_serializers if record.nested_fields]
    custom_field_serializers = [record for record in input_serializers if record.custom_fields]

    summary = {
        "scope": str(ROOT),
        "python_files": len(paths),
        "drf_serializer_classes": len(serializer_records),
        "input_serializers": len(input_serializers),
        "production_input_serializers": len(production_input),
        "input_by_complexity": dict(Counter(record.complexity for record in input_serializers)),
        "production_by_complexity": dict(Counter(record.complexity for record in production_input)),
        "serializers_with_input_hooks": len(
            {record.fqn for record in validation_serializers} | {record.fqn for record in persistence_serializers}
        ),
        "input_serializers_used_with_data": len(
            {record.fqn for record in input_serializers if record.name in usage_with_data}
        ),
        "validation_serializers": len(validation_serializers),
        "validation_methods": sum(record.validation_methods for record in input_serializers),
        "serializers_with_validated_data_param": len(
            [record for record in input_serializers if any(arg >= 2 for arg in record.base_generic_args)]
        ),
        "validation_loc": sum(record.validation_loc for record in input_serializers),
        "serializers_with_parse_io": len(parse_io_serializers),
        "serializers_with_any_io": len(io_serializers),
        "serializers_with_context": len(context_serializers),
        "serializers_with_nested": len(nested_serializers),
        "serializers_with_custom_fields": len(custom_field_serializers),
        "serializers_with_persistence_hooks": len(persistence_serializers),
        "custom_field_classes": len(field_records),
        "custom_fields_with_io": len(field_io),
        "fields_with_parse_io": len(fields_parse_io),
        "field_validation_loc": sum(record.validation_loc for record in field_records),
    }

    print("SUMMARY")
    for key, value in summary.items():
        print(f"{key}: {value}")
    print()
    print("PARSE I/O SERIALIZERS")
    for record in parse_io_serializers:
        print(f"{record.path}:{record.line} {record.name} parse_lines={record.parse_query_lines}")
    print()
    print("IO FIELDS")
    for record in field_io:
        print(f"{record.path}:{record.line} {record.name} parse={record.parse_query_lines} other={record.other_query_lines}")
    print()
    print("COMPLEX SAMPLE")
    for record in [r for r in input_serializers if r.complexity == "complex"][:60]:
        print(f"{record.path}:{record.line} {record.name} parse={record.parse_query_lines} other={record.other_query_lines} hook={record.persistence_hook}")
    print()
    print("SIMPLE SAMPLE")
    for record in [r for r in input_serializers if r.complexity == "simple"][:40]:
        print(f"{record.path}:{record.line} {record.name} fields={record.fields} val_loc={record.validation_loc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```
