import { describe, expect, it, vi } from "vitest";
import { baseCommit, changeMessage, isBreakingChange, pendingBreakingChanges } from "./consumers/breaking-change.mjs";

describe("isBreakingChange", () => {
  it.each([
    "ref(api)!: Remove the response cache",
    "feat!: Drop Node 20",
    "fix(api): Read the reset header\n\nBREAKING CHANGE: parseRetryDelayMs moved",
    "fix(api): Read the reset header\n\nBREAKING-CHANGE: parseRetryDelayMs moved",
  ])("treats %j as breaking", (message) => {
    expect(isBreakingChange(message)).toBe(true);
  });

  it.each([
    undefined,
    "",
    "feat(api): Add a helper",
    "fix(api): Say why a breaking change! needs a major",
    "docs(api): Explain BREAKING CHANGE: footers",
  ])("treats %j as not breaking", (message) => {
    expect(isBreakingChange(message)).toBe(false);
  });
});

describe("changeMessage", () => {
  it("reads the PR title, then the pushed or queued commit message", () => {
    expect(changeMessage({ pull_request: { title: "ref(api)!: Drop it" } })).toBe("ref(api)!: Drop it");
    expect(changeMessage({ head_commit: { message: "ref(api)!: Drop it (#1)" } })).toBe("ref(api)!: Drop it (#1)");
    expect(changeMessage({ merge_group: { head_commit: { message: "ref(api)!: Drop it" } } })).toBe("ref(api)!: Drop it");
  });

  it("has no message outside GitHub Actions", () => {
    expect(changeMessage(undefined)).toBeUndefined();
  });
});

describe("baseCommit", () => {
  it("reads the PR base, the merge queue base, then the commit before a push", () => {
    expect(baseCommit({ pull_request: { base: { sha: "pr" } }, before: "push" })).toBe("pr");
    expect(baseCommit({ merge_group: { base_sha: "queue" } })).toBe("queue");
    expect(baseCommit({ before: "push" })).toBe("push");
    expect(baseCommit(undefined)).toBeUndefined();
  });
});

describe("pendingBreakingChanges", () => {
  /** Answers the GitHub API paths in `responses`, and fails on any other. */
  function fakeGitHub(responses: Record<string, unknown>) {
    return vi.fn(async (url: URL, _init?: RequestInit) => {
      const path = `${url.pathname.replace("/repos/getsentry/sentry/", "")}${url.search}`;
      if (!(path in responses)) throw new Error(`Unexpected request for ${path}`);
      return new Response(JSON.stringify(responses[path]));
    });
  }

  const commit = (sha: string, message: string) => ({ sha, commit: { message } });

  it("returns breaking commits that touch the package or carry its changelog label", async () => {
    const fetch = fakeGitHub({
      "compare/api%403.38.0...head?per_page=100&page=1": {
        total_commits: 5,
        commits: [
          commit("a", "feat(api): Add a helper"),
          commit("b", "feat(inbox)!: Remove item deletion (#1)\n\nbody"),
          commit("c", "ref(api)!: Rename a helper"),
          commit("d", "feat(ui)!: Drop a page"),
          commit("e", "fix(api): Read a header\n\nBREAKING CHANGE: moved"),
        ],
      },
      "commits/b/pulls": [{ labels: [{ name: "changelog: @sentry/api" }] }],
      "commits/c/pulls": [{ labels: [] }],
      "commits/c": { files: [{ filename: "static/packages/api/lib/client.mjs" }] },
      "commits/d/pulls": [{ labels: [{ name: "Scope: Frontend" }] }],
      "commits/d": { files: [{ filename: "static/app/views/page.tsx" }] },
      "commits/e/pulls": [],
      "commits/e": { files: [{ filename: "static/packages/api/lib/retry.mjs" }] },
    });

    await expect(
      pendingBreakingChanges({ repository: "getsentry/sentry", tag: "api@3.38.0", head: "head", token: "t", fetch }),
    ).resolves.toEqual([
      { sha: "b", subject: "feat(inbox)!: Remove item deletion (#1)" },
      { sha: "c", subject: "ref(api)!: Rename a helper" },
      { sha: "e", subject: "fix(api): Read a header" },
    ]);
    expect(fetch.mock.calls[0]?.[1]).toMatchObject({ headers: { Authorization: "Bearer t" } });
  });

  it("reads every page of the range", async () => {
    const fetch = fakeGitHub({
      "compare/api%403.38.0...head?per_page=100&page=1": { total_commits: 2, commits: [commit("a", "feat: One")] },
      "compare/api%403.38.0...head?per_page=100&page=2": { total_commits: 2, commits: [commit("b", "feat!: Two")] },
      "commits/b/pulls": [],
      "commits/b": { files: [{ filename: "static/packages/api/package.json" }] },
    });

    await expect(
      pendingBreakingChanges({ repository: "getsentry/sentry", tag: "api@3.38.0", head: "head", token: undefined, fetch }),
    ).resolves.toEqual([{ sha: "b", subject: "feat!: Two" }]);
  });

  it("fails when GitHub does not answer", async () => {
    const fetch = vi.fn(async () => new Response("", { status: 404 }));

    await expect(
      pendingBreakingChanges({ repository: "getsentry/sentry", tag: "api@3.38.0", head: "head", token: undefined, fetch }),
    ).rejects.toThrow("GitHub answered 404");
  });
});
