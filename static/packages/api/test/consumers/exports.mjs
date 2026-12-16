/**
 * Fails when the packed @sentry/api tarball drops an entry point or an export
 * that the latest release on npm has, which breaks code written against that
 * release. A renamed export shows up as the old name going missing.
 *
 * A breaking change releases as a major, which may remove exports, so the
 * removals are listed but allowed when the run's GitHub event marks one: the
 * PR title, or the merged commit's message (see breaking-change.mjs). They are
 * also allowed when a breaking change already on the base branch makes the
 * next release a major, so the changes after it don't fail until it ships.
 *
 *   node test/consumers/exports.mjs path/to/sentry-api-x.y.z.tgz
 */
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import ts from "typescript";
import { baseCommit, changeMessage, isBreakingChange, pendingBreakingChanges } from "./breaking-change.mjs";

const [tarball] = process.argv.slice(2);
if (!tarball) throw new Error("Usage: exports.mjs <packed @sentry/api tarball>");

/** Unpack `file` into `directory` and return it. */
function unpack(file, directory) {
  mkdirSync(directory);
  execFileSync("tar", ["-xzf", file, "-C", directory, "--strip-components=1"]);
  return directory;
}

/** Each entry point's exported names, from its declaration file, by subpath. */
function exportsOf(directory) {
  const { exports } = JSON.parse(readFileSync(join(directory, "package.json"), "utf8"));
  const entries = Object.entries(exports).map(([subpath, { types }]) => [subpath, join(directory, types)]);
  const program = ts.createProgram(entries.map(([, file]) => file), { noEmit: true, skipLibCheck: true, types: [] });
  const checker = program.getTypeChecker();
  return new Map(entries.map(([subpath, file]) => {
    const module = checker.getSymbolAtLocation(program.getSourceFile(file));
    const names = module ? checker.getExportsOfModule(module).map(symbol => symbol.name) : [];
    // An unreadable declaration file would make every comparison pass.
    if (names.length === 0) throw new Error(`Found no exports in ${file} for "${subpath}"`);
    return [subpath, new Set(names)];
  }));
}

/** The GitHub Actions event this run is for, or undefined outside Actions. */
const event = process.env.GITHUB_EVENT_PATH ? JSON.parse(readFileSync(process.env.GITHUB_EVENT_PATH, "utf8")) : undefined;

const work = mkdtempSync(join(tmpdir(), "sentry-api-exports-"));
try {
  const packed = execFileSync("npm", ["pack", "--json", "@sentry/api@latest"], { cwd: work, encoding: "utf8" });
  const [{ filename, version }] = JSON.parse(packed);
  const released = exportsOf(unpack(join(work, filename), join(work, "released")));
  const current = exportsOf(unpack(resolve(tarball), join(work, "current")));

  const missing = [];
  for (const [subpath, names] of released) {
    const now = current.get(subpath);
    if (!now) {
      missing.push(`the "${subpath}" entry point`);
      continue;
    }
    for (const name of names) if (!now.has(name)) missing.push(`${name} from "${subpath}"`);
  }
  const report = `Compared with @sentry/api ${version}, this package no longer exports:\n${missing.map(item => `  ${item}`).join("\n")}`;
  if (missing.length === 0) {
    console.log(`Every entry point and export of @sentry/api ${version} is still there.`);
  } else if (isBreakingChange(changeMessage(event))) {
    console.log(`${report}\nThis is a breaking change, so it releases as a major and may remove them.`);
    // An annotation shows on the PR, so the author sees this before merging.
    console.log(`::warning title=@sentry/api major release::This change removes ${missing.length} export(s) of @sentry/api ${version}, so @sentry/api's next release is a major. See the "api client" job log for the list.`);
  } else {
    const base = baseCommit(event);
    const pending = base
      ? await pendingBreakingChanges({
          repository: process.env.GITHUB_REPOSITORY ?? "getsentry/sentry",
          tag: `api@${version}`,
          head: base,
          token: process.env.GITHUB_TOKEN,
        })
      : [];
    if (pending.length > 0) {
      const commits = pending.map(({ sha, subject }) => `  ${sha.slice(0, 10)} ${subject}`).join("\n");
      console.log(`${report}\nThese breaking changes since ${version} already make the next release a major, so it may remove them:\n${commits}`);
    } else {
      console.error(`${report}\nMark the change breaking (\`type(scope)!:\`) if it should release as a major.`);
      process.exitCode = 1;
    }
  }
} finally {
  rmSync(work, { recursive: true, force: true });
}
