// eslint-disable-next-line import/no-nodejs-modules
import fs from 'node:fs';
// eslint-disable-next-line import/no-nodejs-modules
import path from 'node:path';

import {controlsiloUrlPattern} from './controlsiloUrlMatcher.generated';
import {controlsiloUrlPatterns} from './controlsiloUrlPatterns';

type Atom = {quantifier: string; source: string};

/**
 * Splits a pattern into atoms (a character, escape, class or group, each with
 * its quantifier) so a shared prefix is never cut in the middle of one.
 */
function tokenize(source: string): Atom[] {
  const atoms: Atom[] = [];
  let i = 0;
  while (i < source.length) {
    const start = i;
    const char = source[i]!;
    if (char === '\\') {
      i += 2;
    } else if (char === '[') {
      i++;
      while (source[i] !== ']') {
        i += source[i] === '\\' ? 2 : 1;
      }
      i++;
    } else if (char === '(') {
      let depth = 0;
      do {
        if (source[i] === '\\') {
          i++;
        } else if (source[i] === '(') {
          depth++;
        } else if (source[i] === ')') {
          depth--;
        }
        i++;
      } while (depth > 0);
    } else if ('|)^$*+?{}'.includes(char)) {
      throw new Error(`Unsupported syntax "${char}" in ${source}`);
    } else {
      i++;
    }
    const atom = source.slice(start, i);
    let quantifier = '';
    if (i < source.length && '?+*'.includes(source[i]!)) {
      quantifier = source[i]!;
      i++;
    }
    atoms.push({source: atom, quantifier});
  }
  return atoms;
}

/**
 * The pattern without its anchors. One without `$` accepts any suffix.
 */
function patternBody(patternSource: string): string {
  // `RegExp.source` escapes slashes, which a pattern built from a string doesn't need.
  const source = patternSource.replaceAll('\\/', '/');
  return source.endsWith('$') ? source.slice(1, -1) : `${source.slice(1)}[\\s\\S]*`;
}

type TrieNode = {children: Map<string, TrieNode>; terminal: boolean};

function serialize(node: TrieNode): string {
  const branches = Array.from(
    node.children,
    ([atom, child]) => `${atom}${serialize(child)}`
  );
  if (branches.length === 0) {
    return '';
  }
  if (branches.length === 1 && !node.terminal) {
    return branches[0]!;
  }
  return `(?:${branches.join('|')})${node.terminal ? '?' : ''}`;
}

/**
 * Folds the generated list into one anchored expression by sharing prefixes.
 * `^ab$ | ^ac$` becomes `^a(?:b|c)$`, which accepts exactly the same paths.
 */
function buildPatternSource(patterns: RegExp[]): string {
  const root: TrieNode = {children: new Map(), terminal: false};
  for (const pattern of patterns) {
    if (pattern.flags !== '' || !pattern.source.startsWith('^')) {
      throw new Error(`Unsupported pattern ${pattern}`);
    }
    // A pattern without `$` accepts any suffix.
    let node = root;
    for (const atom of tokenize(patternBody(pattern.source))) {
      const key = `${atom.source}${atom.quantifier}`;
      let child = node.children.get(key);
      if (!child) {
        child = {children: new Map(), terminal: false};
        node.children.set(key, child);
      }
      node = child;
    }
    node.terminal = true;
  }
  return `^${serialize(root)}$`;
}

/**
 * Paths a pattern accepts, taking every optional atom both ways.
 */
function samplePaths(source: string): string[] {
  let samples = [''];
  for (const atom of tokenize(source)) {
    let values: string[];
    if (atom.source.startsWith('\\')) {
      values = atom.source === '\\s' ? [' '] : [atom.source.slice(1)];
    } else if (atom.source === '[^/]') {
      values = ['a1-b_c'];
    } else if (atom.source === '[\\s\\S]') {
      values = ['x/y'];
    } else if (atom.source.startsWith('(?:')) {
      values = samplePaths(atom.source.slice(3, -1));
    } else if (atom.source.length === 1) {
      values = [atom.source];
    } else {
      throw new Error(`No sample for "${atom.source}" in ${source}`);
    }
    if (atom.quantifier === '?' || atom.quantifier === '*') {
      values = ['', ...values];
    }
    samples = samples.flatMap(sample => values.map(value => `${sample}${value}`));
  }
  return samples;
}

function matchesGeneratedList(candidate: string) {
  return controlsiloUrlPatterns.some(pattern => pattern.test(candidate));
}

const expectedSource = buildPatternSource(controlsiloUrlPatterns);

// Regenerate after controlsiloUrlPatterns.ts changes:
// UPDATE_CONTROLSILO_URL_MATCHER=1 CI=true pnpm jest static/app/data/controlsiloUrlMatcher.spec.ts
if (process.env.UPDATE_CONTROLSILO_URL_MATCHER) {
  fs.writeFileSync(
    path.join(__dirname, 'controlsiloUrlMatcher.generated.ts'),
    [
      '// This is generated code: controlsiloUrlPatterns.ts folded into one expression.',
      '// To update it run `UPDATE_CONTROLSILO_URL_MATCHER=1 CI=true pnpm jest static/app/data/controlsiloUrlMatcher.spec.ts`',
      '// The source list has routes that overlap, and so do the alternatives here.',
      '/* oxlint-disable regexp/no-dupe-disjunctions */',
      'export const controlsiloUrlPattern = new RegExp(',
      `  '${JSON.stringify(expectedSource).slice(1, -1)}'`,
      ');',
      '',
    ].join('\n')
  );
}

describe('controlsiloUrlPattern', () => {
  it('is built from the current generated list', () => {
    expect(controlsiloUrlPattern.source).toBe(new RegExp(expectedSource).source);
  });

  it.each(controlsiloUrlPatterns.map(pattern => [pattern.source]))(
    'accepts what %s accepts',
    source => {
      const samples = samplePaths(patternBody(source));

      expect(samples.filter(sample => !new RegExp(source).test(sample))).toEqual([]);
      expect(samples.filter(sample => !controlsiloUrlPattern.test(sample))).toEqual([]);
    }
  );

  it('agrees with the generated list on near misses', () => {
    const nearMisses = controlsiloUrlPatterns.flatMap(pattern => {
      return samplePaths(patternBody(pattern.source)).flatMap(sample => [
        `${sample}x`,
        `${sample}/`,
        `${sample}/x/`,
        `/${sample}`,
        `x${sample}`,
        sample.slice(0, -1),
        sample.slice(1),
        sample.replace('/', '//'),
        sample.replace('a1-b_c', ''),
        sample.replace('a1-b_c', 'a/b'),
        sample.toUpperCase(),
      ]);
    });

    const disagreements = nearMisses.filter(
      candidate =>
        controlsiloUrlPattern.test(candidate) !== matchesGeneratedList(candidate)
    );

    expect(disagreements).toEqual([]);
    // The candidates must exercise both outcomes to mean anything.
    expect(nearMisses.some(matchesGeneratedList)).toBe(true);
    expect(nearMisses.some(candidate => !matchesGeneratedList(candidate))).toBe(true);
  });

  it('rejects region paths', () => {
    expect(controlsiloUrlPattern.test('api/0/organizations/sentry/issues/')).toBe(false);
    expect(controlsiloUrlPattern.test('api/0/projects/sentry/javascript/')).toBe(false);
  });
});
