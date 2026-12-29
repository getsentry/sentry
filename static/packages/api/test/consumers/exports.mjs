/**
 * Fails when the packed @sentry/api tarball drops an entry point or an export
 * that a baseline has, which breaks code written against it. A renamed export
 * shows up as the old name going missing.
 *
 * In CI the baseline is the package built from the base commit's API spec, so
 * only the change that removes an export fails, not every change after it
 * until the next release. Without one, it's the latest release on npm.
 *
 * A breaking change releases as a major, which may remove exports, so the
 * removals are listed but allowed when the run's GitHub event marks one (the
 * PR title, or the merged commit's message, see breaking-change.mjs), or when
 * the package is a new major compared with the npm release.
 *
 *   node test/consumers/exports.mjs path/to/sentry-api-x.y.z.tgz [path/to/baseline.tgz]
 */
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { API } from "tsrs/sync";
import { changeMessage, isBreakingChange } from "./breaking-change.mjs";

const [tarball, baselineTarball] = process.argv.slice(2);
if (!tarball) throw new Error("Usage: exports.mjs <packed @sentry/api tarball> [baseline tarball]");

/** Unpack `file` into `directory` and return it. */
function unpack(file, directory) {
  mkdirSync(directory);
  execFileSync("tar", ["-xzf", file, "-C", directory, "--strip-components=1"]);
  return directory;
}

/** The major version in the unpacked package's package.json. */
function majorOf(directory) {
  const { version } = JSON.parse(readFileSync(join(directory, "package.json"), "utf8"));
  return Number(version.split(".")[0]);
}

/** Each entry point's exported names, from its declaration file, by subpath. */
function exportsOf(directory) {
  const { exports } = JSON.parse(readFileSync(join(directory, "package.json"), "utf8"));
  const entries = Object.entries(exports).map(([subpath, { types }]) => [subpath, join(directory, types)]);
  using api = new API({ cwd: directory });
  using snapshot = api.createSnapshot({
    createPrograms: [{
      rootFiles: entries.map(([, file]) => file),
      compilerOptions: { noEmit: true, skipLibCheck: true, types: [] },
    }],
  });
  const [program] = snapshot.operation.createdPrograms;
  const { checker } = program.getProject();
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
  let baseline;
  let baselineDirectory;
  if (baselineTarball) {
    baseline = "the base commit";
    baselineDirectory = unpack(resolve(baselineTarball), join(work, "baseline"));
  } else {
    const packed = execFileSync("npm", ["pack", "--json", "@sentry/api@latest"], { cwd: work, encoding: "utf8" });
    const [{ filename, version }] = JSON.parse(packed);
    baseline = `@sentry/api ${version}`;
    baselineDirectory = unpack(join(work, filename), join(work, "baseline"));
  }
  const currentDirectory = unpack(resolve(tarball), join(work, "current"));
  const released = exportsOf(baselineDirectory);
  const current = exportsOf(currentDirectory);
  // A release branch's package already has the major version it releases as.
  const newMajor = !baselineTarball && majorOf(currentDirectory) > majorOf(baselineDirectory);

  const missing = [];
  for (const [subpath, names] of released) {
    const now = current.get(subpath);
    if (!now) {
      missing.push(`the "${subpath}" entry point`);
      continue;
    }
    for (const name of names) if (!now.has(name)) missing.push(`${name} from "${subpath}"`);
  }
  const report = `Compared with ${baseline}, this package no longer exports:\n${missing.map(item => `  ${item}`).join("\n")}`;
  if (missing.length > 0 && (newMajor || isBreakingChange(changeMessage(event)))) {
    console.log(`${report}\nThis is a breaking change, so it releases as a major and may remove them.`);
    // An annotation shows on the PR, so the author sees this before merging.
    if (!newMajor) {
      console.log(`::warning title=@sentry/api major release::This change removes ${missing.length} export(s) of @sentry/api, so its next release is a major. See the "api client" job log for the list.`);
    }
  } else if (missing.length > 0) {
    console.error(`${report}\nMark the change breaking (\`type(scope)!:\`) if it should release as a major.`);
    process.exitCode = 1;
  } else {
    console.log(`Every entry point and export of ${baseline} is still there.`);
  }
} finally {
  rmSync(work, { recursive: true, force: true });
}
