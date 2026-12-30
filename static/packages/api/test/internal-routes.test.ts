import { describe, expect, it } from "vitest";
import { withoutOperations } from "../internal-routes.mjs";

const ref = (name: string) => ({ $ref: `#/components/schemas/${name}` });
const responds = (name: string) => ({
  responses: { 200: { content: { "application/json": { schema: ref(name) } } } },
});

describe("withoutOperations", () => {
  it("removes the excluded operations and the components only they used", () => {
    const spec = withoutOperations(
      {
        paths: {
          "/published/": { get: responds("Published") },
          "/both/": { get: responds("Shared"), post: responds("Private") },
        },
        components: {
          schemas: {
            Published: { properties: { shared: ref("Shared") } },
            Shared: { properties: { nested: ref("Nested") } },
            Nested: { type: "string" },
            Private: { properties: { nested: ref("Nested") } },
          },
        },
      },
      new Set(["GET /published/", "GET /both/"]),
    );

    expect(spec.paths).toEqual({ "/both/": { post: responds("Private") } });
    expect(Object.keys(spec.components.schemas)).toEqual(["Nested", "Private"]);
  });
});
