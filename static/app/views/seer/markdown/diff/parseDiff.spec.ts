import {DiffLineType} from 'sentry/components/events/autofix/types';

import {parseDiff, type DiffSection} from './parseDiff';

function linesOf(section: DiffSection | undefined) {
  return section?.patch.hunks.flatMap(hunk =>
    hunk.lines.map(line => `${line.line_type}${line.value}`)
  );
}

describe('parseDiff', () => {
  it('splits a git diff into files with line numbers', () => {
    const sections = parseDiff(
      [
        'diff --git a/src/a.ts b/src/a.ts',
        'index 111..222 100644',
        '--- a/src/a.ts',
        '+++ b/src/a.ts',
        '@@ -10,2 +10,3 @@ function a() {',
        ' const x = 1;',
        '-old();',
        '+fresh();',
        '+more();',
        'diff --git a/src/b.ts b/src/b.ts',
        'new file mode 100644',
        '--- /dev/null',
        '+++ b/src/b.ts',
        '@@ -0,0 +1 @@',
        '+created();',
      ].join('\n')
    );

    expect(sections).toHaveLength(2);
    expect(sections[0]).toMatchObject({
      hasLineNumbers: true,
      patch: {path: 'src/a.ts', added: 2, removed: 1},
    });
    expect(sections[0]!.patch.hunks[0]).toMatchObject({
      source_start: 10,
      target_start: 10,
      section_header: 'function a() {',
    });
    expect(sections[1]).toMatchObject({
      hasLineNumbers: true,
      patch: {path: 'src/b.ts', added: 1, removed: 0},
    });
  });

  it('splits files that only have ---/+++ headers', () => {
    const sections = parseDiff(
      [
        '--- a/one.py',
        '+++ b/one.py',
        '-a = 1',
        '+a = 2',
        '--- a/two.py',
        '+++ b/two.py',
        '+b = 1',
      ].join('\n')
    );

    expect(sections.map(section => section.patch.path)).toEqual(['one.py', 'two.py']);
    expect(sections.every(section => !section.hasLineNumbers)).toBe(true);
    expect(linesOf(sections[0])).toEqual(['-a = 1', '+a = 2']);
  });

  it('keeps every line of a diff without headers', () => {
    const sections = parseDiff(
      [
        "+import {createPortal} from 'react-dom';",
        '...',
        '   triggerId?: string;',
        '+  usePortal?: boolean;',
      ].join('\n')
    );

    expect(sections).toHaveLength(1);
    expect(sections[0]).toMatchObject({
      hasLineNumbers: false,
      patch: {path: '', added: 2, removed: 0},
    });
    expect(linesOf(sections[0])).toEqual([
      "+import {createPortal} from 'react-dom';",
      `${DiffLineType.CONTEXT}...`,
      '   triggerId?: string;',
      '+  usePortal?: boolean;',
    ]);
  });

  it.each([
    ['a hunk header has no positions', ['@@ ... @@', ' a', '+b']],
    ['lines were left out of a hunk', ['@@ -1,9 +1,10 @@', ' a', '...', '+b']],
  ])('drops line numbers but no lines when %s', (_, lines) => {
    const sections = parseDiff(lines.join('\n'));

    expect(sections).toHaveLength(1);
    expect(sections[0]!.hasLineNumbers).toBe(false);
    expect(linesOf(sections[0])).toHaveLength(lines.length);
  });

  it('counts an unprefixed blank line as context', () => {
    const [section] = parseDiff(['@@ -1,3 +1,3 @@', ' a', '', '-b', '+c'].join('\n'));

    expect(section!.hasLineNumbers).toBe(true);
    expect(section!.patch.hunks[0]!.lines.at(-1)).toMatchObject({
      value: 'c',
      target_line_no: 3,
    });
  });

  it('does not mistake changed lines that look like a file header for a new file', () => {
    const sections = parseDiff(
      [
        '--- a/q.sql',
        '+++ b/q.sql',
        '@@ -1,2 +1,2 @@',
        '--- old comment',
        '+++ counter',
        ' x',
      ].join('\n')
    );

    expect(sections).toHaveLength(1);
    expect(linesOf(sections[0])).toEqual(['--- old comment', '+++ counter', ' x']);
  });

  it('keeps the lines of a deleted file', () => {
    const [section] = parseDiff(
      [
        'diff --git a/gone.ts b/gone.ts',
        'deleted file mode 100644',
        '--- a/gone.ts',
        '+++ /dev/null',
        '@@ -1 +0,0 @@',
        '-gone();',
      ].join('\n')
    );

    expect(section!.patch.path).toBe('gone.ts');
    expect(linesOf(section)).toEqual(['-gone();']);
  });

  it('keeps the metadata of a file without changed lines', () => {
    const sections = parseDiff(
      [
        'diff --git a/old.ts b/new.ts',
        'similarity index 100%',
        'rename from old.ts',
        'rename to new.ts',
        'diff --git a/a.ts b/a.ts',
        '--- a/a.ts',
        '+++ b/a.ts',
        '@@ -1 +1 @@',
        '-a',
        '+b',
      ].join('\n')
    );

    expect(sections[0]!.patch.path).toBe('new.ts');
    expect(linesOf(sections[0])).toEqual([
      ' similarity index 100%',
      ' rename from old.ts',
      ' rename to new.ts',
    ]);
  });

  it.each(['', 'just text\nno changes'])(
    'returns nothing for a block with no changes',
    diff => {
      expect(parseDiff(diff)).toEqual([]);
    }
  );

  it.each([
    ['    // ... existing code ...'],
    ['     # ...'],
    ['     {/* … */}'],
    ['     ...'],
    ['+    // ... rest of the function'],
  ])('drops the line numbers when "%s" stands in for lines of a hunk', placeholder => {
    const diff = `--- a/a.ts\n+++ b/a.ts\n@@ -1,9 +1,9 @@\n first\n${placeholder}\n-old\n+new`;

    const [section] = parseDiff(diff);

    expect(section!.hasLineNumbers).toBe(false);
    expect(section!.patch.hunks[0]!.lines).toHaveLength(5);
  });

  it.each([
    ['a complete hunk that has such a comment', '@@ -1,3 +1,3 @@', ' // ... and more'],
    ['spread syntax in a hunk with a wrong length', '@@ -1,9 +1,9 @@', '   ...props,'],
  ])('keeps the line numbers for %s', (_, header, line) => {
    const diff = `--- a/a.ts\n+++ b/a.ts\n${header}\n first\n${line}\n-old\n+new`;

    expect(parseDiff(diff)[0]!.hasLineNumbers).toBe(true);
  });
});
