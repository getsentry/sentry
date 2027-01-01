/**
 * Prints the commits after the release tag that make @sentry/api's next
 * release a major, one `<sha> <subject>` per line, or nothing when there are
 * none. api-package-release-preflight.py reads it.
 *
 *   GH_TOKEN=... node test/consumers/pending-major.mjs api@3.38.0 <head sha>
 */
import { pendingBreakingChanges } from "./breaking-change.mjs";

const [tag, head] = process.argv.slice(2);
if (!tag || !head) throw new Error("Usage: pending-major.mjs <release tag> <head commit>");

const pending = await pendingBreakingChanges({
  repository: process.env.GITHUB_REPOSITORY ?? "getsentry/sentry",
  tag,
  head,
  token: process.env.GH_TOKEN ?? process.env.GITHUB_TOKEN,
});
for (const { sha, subject } of pending) console.log(`${sha} ${subject}`);
