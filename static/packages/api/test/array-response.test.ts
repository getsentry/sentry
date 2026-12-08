import { describe, expect, test } from "vitest";

import {
  declaresArrayResponse,
  isExactArrayType,
} from "../scripts/array-response.mjs";

describe("pagination array detection", () => {
  test("a plain array page is an array", () => {
    expect(isExactArrayType("Array<{ id: string; }>")).toBe(true);
    expect(isExactArrayType("Array<string | number>")).toBe(true);
  });

  test("a union that starts with an array is compound", () => {
    const union = `Array<{
            id: string;
        }> | {
            data: Array<{
                id: string;
            }>;
            annotationCursor?: string;
            releaseCursor?: string;
        }`;
    expect(isExactArrayType(union)).toBe(false);
    expect(
      declaresArrayResponse(`export type ListOrganizationTimeseriesAnnotationsResponses = {
            /**
             * List timeseries annotations. 200: OK
             */
            200: ${union};
        };`),
    ).toBe(false);
  });

  test("an object page that contains an array is compound", () => {
    expect(
      declaresArrayResponse(`export type ExampleResponses = {
            200: {
                data: Array<{ id: string; }>;
            };
        };`),
    ).toBe(false);
  });

  test("an array page stays an array when a later type is also an array", () => {
    expect(
      declaresArrayResponse(`export type ExampleResponses = {
            /** Returns 200: Array<ignored> */
            200: Array<{ id: string; }>;
        };
        export type NextResponses = {
            200: Array<{ id: string; }>;
        };`),
    ).toBe(true);
  });
});
