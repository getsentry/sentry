import {
  DiffFileType,
  DiffLineType,
  type DiffLine,
  type FilePatch,
} from 'sentry/components/events/autofix/types';
import {parseFilePatch} from 'sentry/views/seerWorkflows/overview/filePatch';

export interface DiffSection {
  /** False when the lines' position in the file is unknown. */
  hasLineNumbers: boolean;
  /** `path` is empty when the diff doesn't name the file. */
  patch: FilePatch;
}

interface RawSection {
  body: string[];
  metadata: string[];
  path: string;
}

const GIT_HEADER = /^diff --git a\/.+ b\/(.+)$/;
const GIT_METADATA =
  /^(index |(new|deleted) file mode |(old|new) mode |(dis)?similarity index |(rename|copy) (from|to) )/;
const HUNK_HEADER = /^@@ -\d+(,\d+)? \+\d+(,\d+)? @@/;
// `...` on its own or in a comment, but not spread syntax such as `...props`.
const PLACEHOLDER = /^\s*((\/\/|#|--|<!--|\{?\/\*)\s*(\.{3}|…)|(\.{3}|…)(?![\w$({[]))/;
const PREFIXED_PATH = /^(a\/|b\/|\/dev\/null)/;

/** The path in the `---`/`+++` pair starting at `index`, or null if there is no pair. */
function getFileHeaderPath(
  lines: string[],
  index: number,
  isInBody: boolean
): string | null {
  const [source, target, next] = lines.slice(index, index + 3);
  if (!source?.startsWith('--- ') || !target?.startsWith('+++ ')) {
    return null;
  }
  // Inside a hunk the same two lines can be a removed `-- x` and an added `++ y`.
  const isHeader =
    !isInBody ||
    next?.startsWith('@@') ||
    (PREFIXED_PATH.test(source.slice(4)) && PREFIXED_PATH.test(target.slice(4)));
  if (!isHeader) {
    return null;
  }
  const path = target.startsWith('+++ /dev/null') ? source : target;
  return path
    .slice(4)
    .replace(/\t.*$/, '')
    .replace(/^[ab]\//, '');
}

function splitSections(diff: string): RawSection[] {
  const lines = diff.replace(/\r?\n$/, '').split(/\r?\n/);
  const sections: RawSection[] = [];
  let section: RawSection = {path: '', metadata: [], body: []};
  let targetHeaderIndex = -1;
  sections.push(section);

  for (const [index, line] of lines.entries()) {
    if (index === targetHeaderIndex) {
      continue;
    }
    const gitPath = line.match(GIT_HEADER)?.[1];
    const headerPath = getFileHeaderPath(lines, index, section.body.length > 0);
    if (gitPath) {
      section = {path: gitPath, metadata: [], body: []};
      sections.push(section);
    } else if (headerPath !== null) {
      if (section.body.length > 0) {
        section = {path: headerPath, metadata: [], body: []};
        sections.push(section);
      } else {
        section.path = headerPath;
      }
      targetHeaderIndex = index + 1;
    } else if (section.path && section.body.length === 0 && GIT_METADATA.test(line)) {
      section.metadata.push(line);
    } else {
      section.body.push(line);
    }
  }

  return sections;
}

/** Whether the model replaced some of the hunk's lines with a placeholder. */
function isShortened(hunk: FilePatch['hunks'][number]): boolean {
  const added = hunk.lines.filter(line => line.line_type === DiffLineType.ADDED).length;
  const removed = hunk.lines.filter(
    line => line.line_type === DiffLineType.REMOVED
  ).length;
  return (
    // Models often get the lengths in the header wrong, so those alone prove nothing.
    hunk.lines.some(line => PLACEHOLDER.test(line.value)) &&
    (hunk.lines.length - added < hunk.source_length ||
      hunk.lines.length - removed < hunk.target_length)
  );
}

function toLine(line: string, index: number): DiffLine {
  const type =
    [DiffLineType.ADDED, DiffLineType.REMOVED].find(prefix => line.startsWith(prefix)) ??
    DiffLineType.CONTEXT;
  return {
    line_type: type,
    value: line.startsWith(type) ? line.slice(1) : line,
    source_line_no: null,
    target_line_no: null,
    diff_line_no: index + 1,
  };
}

function toSection({path, metadata, body}: RawSection): DiffSection {
  const lines = body.length > 0 ? body : metadata;
  const added = lines.filter(line => line.startsWith('+')).length;
  const removed = lines.filter(line => line.startsWith('-')).length;

  const isValidPatch =
    HUNK_HEADER.test(lines[0] ?? '') &&
    lines.every(line => /^([ +\-\\]|$)/.test(line) || HUNK_HEADER.test(line));
  if (isValidPatch) {
    const patch = parseFilePatch({
      path,
      patch: lines.map(line => line || ' ').join('\n'),
      additions: added,
      deletions: removed,
      // Also for a deleted file, whose lines `FileDiffViewer` replaces with a notice.
      changeType: 'MODIFIED',
    });
    // The line numbers after a left-out line would be wrong.
    if (!patch.hunks.some(isShortened)) {
      return {hasLineNumbers: true, patch};
    }
  }

  return {
    hasLineNumbers: false,
    patch: {
      path,
      source_file: path,
      target_file: path,
      type: DiffFileType.MODIFIED,
      added,
      removed,
      hunks: [
        {
          source_start: 0,
          source_length: 0,
          target_start: 0,
          target_length: 0,
          section_header: '',
          lines: lines.map(toLine),
        },
      ],
    },
  };
}

/**
 * Parses a diff written in a markdown code block, one section per file.
 *
 * Models often write diffs that aren't valid patches: without file or hunk headers, or with
 * `...` in place of lines they left out. We show every line of those too, only without line
 * numbers. A block where no line was added or removed isn't a diff and returns no sections.
 */
export function parseDiff(diff: string): DiffSection[] {
  const sections = splitSections(diff)
    .filter(({path, body}) => path || body.some(line => line.trim()))
    .map(toSection);
  return sections.some(({patch}) => patch.added + patch.removed > 0) ? sections : [];
}
