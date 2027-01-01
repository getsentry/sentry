# Python typing guidelines

Use these guidelines when writing or reviewing Python. An annotation should describe the values callers can pass and the values the code can return. Check the producer and its callers before changing a type.

## Describe the runtime contract

- Accept the broadest input type the implementation supports. Use `Iterable[T]` for a single pass and `Sequence[T]` when you need indexing. If the function returns a `list[T]`, annotate it as such. Import collection interfaces from `collections.abc` where available.
- Type the producer so callers can use its result directly. A local annotation on an `Any` result leaves the assignment unchecked. Check the receiver type too, since calling a method on an `Any` receiver loses the return type.
- When an abstraction forces casts or manual type assertions at every call site, prefer a typed boundary or plain data whose contract the checker can see. An abstraction that makes truthful typing difficult is often better removed than annotated around.
- Use explicit keyword-only parameters for known arguments. If the function collects them in `**kwargs`, use `Unpack` with a `TypedDict`. Use `ParamSpec` for wrappers that forward a callable's parameters unchanged. Give wrappers that change the callable's parameters an explicit signature or callable `Protocol`.
- Keep overrides compatible with the base class. An override must accept the base method's supported inputs and return a value allowed by its return type. Use composition or a different generic base when the contracts are incompatible.
- Preserve coercion, defaults, errors, mutation, and aliasing in typing-only changes. Treat a new fallback, assertion on supported input, or copy of a shared mapping as a potential behavior change. Call out intended behavior changes in the PR and cover them with a regression test.

## Parse untyped data at the boundary

Treat input with an unknown shape as `object`. Parse it through one typed boundary and return a value whose static type and runtime checks describe the same contract. Prefer a declaration that can drive both parsing and generated schema; don't maintain a second handwritten schema for the same input. Check the input and return a typed value, such as a `TypedDict`, a dataclass, a msgspec `Struct`, or a discriminated union. Pass the parsed value to callers so they can use the guarantees the parser established.

- Keep structural parsing pure. Parsing checks shape, primitive types, constraints, and normalization; it must not query the database, check authorization, or read request context. Perform lookups, authorization, and other effects in an explicit later step, batched where references can repeat, so query cost does not grow with input cardinality.
- Check required keys and any element types or nested shapes your return type promises. Apply defaults and coercions according to the existing contract. If the parser changes strictness, enumerate accepted forms and cover intentional compatibility changes with tests.
- Model raw input, validated data, and serialized output according to their actual shapes. A Python `datetime` in a serializer result becomes a string only after rendering. Check the response `TypedDict` against the Python result and the generated schema against what the endpoint sends.
- Preserve distinct states when they have different meanings. In a total `TypedDict` (the default), `name: str | None` requires the key and accepts null. `name: NotRequired[str]` permits omission. Use `NotRequired[str | None]` when both are valid. Keep omitted, explicit null, empty, and defaulted values separate when they produce different behavior, especially in partial updates and nested merges. Parsers that need a missing sentinel should use an explicit one such as `msgspec.UNSET` and test omitted, null, and empty inputs.
- Resolve parser errors into structured client errors. Map failures to field-safe paths and stable messages instead of exposing raw parser exception text; cover nested field error paths and the response shape.
- For DRF, `serializers.Serializer[Instance, ValidatedData]` is transitional: the second parameter is a manual assertion about runtime behavior, not proof of declared fields, defaults, partial-update semantics, nested shapes, coercions, or custom validation. Use it only where the serializer already establishes the shape, and account for omitted fields on partial updates; the generic comes from the [vendored DRF serializer stub](../fixtures/stubs-for-mypy/rest_framework/serializers.pyi). Do not extend vendored stubs to repair that mismatch. When an input serializer mixes parsing with lookups, authorization, or context transforms, extract a pure typed input parser and resolve references explicitly afterward.

## Narrow values where you use them

- Bind a value to a local variable and narrow it with an explicit check such as `is None` or `isinstance`. Use early returns or separate variables for branches with different types.
- Read and write known attributes directly. Use `getattr` and `setattr` when the attribute name is dynamic.
- Use `TypeGuard` when a true result establishes the full promised type. Use `TypeIs` when a false result also rules that type out. Return `bool` for content checks that leave the input's type unchanged.
- Use assertions for internal invariants the code has already established. Handle missing or invalid input through the appropriate runtime path.
- For DRF `request.user`, use the principal helpers for the operation you need. See [Request principals in the backend guide](../src/AGENTS.md#request-principals).

## Keep typing escape hatches narrow

- Use precise types for first-party payloads, responses, validated data, keyword arguments, and return values. Keep unavoidable `Any` at the dependency boundary, such as a third-party override signature. Test doubles and type-checker plugin internals can also legitimately use `Any`.
- Use `cast` only when a runtime invariant already holds and the checker still cannot infer it after reasonable restructuring. Explain the invariant and why it holds in the PR. A helper that returns a type chosen by the caller needs the same evidence.
- A `cast` cannot establish a new shape after a transformation. Renaming keys, changing container structure, or selecting variants must produce a deliberately typed value; don't cast the result back to the source type.
- Fix inaccurate local stubs in `fixtures/stubs-for-mypy` against the installed dependency's behavior. If an inaccurate external stub requires a suppression, use `# type: ignore[code]` at the affected line and explain the stub mismatch. Keep the surrounding code type-checked.

## Verify the contract

- Run mypy in the project virtualenv. Check callers when you change a shared signature. See the [backend linting commands](../src/AGENTS.md#linting).
- Reuse existing tests for behavior the change preserves. For a behavior fix, add a focused test that fails before the fix. For a new parser or narrowing predicate, cover accepted values and malformed values the check must reject.
- For typed parsers, cover accepted minimal input, omitted versus null values, malformed nested fields, and any intentionally changed coercions. Assert the structured error shape without matching raw parser text.
- If a parser feeds API documentation, check that the generated schema and declared request type stay aligned on fields, optionality, and nullability.
- Pass supported values such as `None` directly in tests. If the annotation rejects a supported value, correct the contract where that value is accepted.
- Use `assert_type` when a specific regression could erase a precise type to `Any` and ordinary use would still type-check.
