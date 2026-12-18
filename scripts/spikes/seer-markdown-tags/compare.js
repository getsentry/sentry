import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import {dirname, resolve} from 'node:path';
import process from 'node:process';
import {fileURLToPath, pathToFileURL} from 'node:url';
import {runInNewContext} from 'node:vm';

// Installed locally for the spike as described in README.md.
// oxlint-disable-next-line import-js/no-extraneous-dependencies
import Markdoc from '@markdoc/markdoc';

const spikeDir = dirname(fileURLToPath(import.meta.url));
const repo = process.argv[2] ? resolve(process.argv[2]) : resolve(spikeDir, '../../..');
const {Marked} = createRequire(repo + '/package.json')('marked');
const {transpile} = createRequire(repo + '/package.json')('typescript');
const tagPath = resolve(repo, 'static/app/components/core/markdown/extensions/tag.ts');
const {blockTagExtension, inlineTagExtension} = await import(pathToFileURL(tagPath));
const marked = new Marked({extensions: [blockTagExtension, inlineTagExtension]});

function markedTags(source) {
  const tags = [];
  marked.walkTokens(marked.lexer(source), token => {
    if (token.type !== 'tag') {
      return;
    }
    const {raw, level, name, attrs, data} = token;
    tags.push({raw, level, name, attrs, ...(data === undefined ? {} : {data})});
  });
  return tags;
}

// Execute the existing fixture file to collect every string it passes to lex().
const fixtures = new Set();
const file = readFileSync(tagPath.replace(/\.ts$/, '.spec.ts'), 'utf8')
  .replace(/^import .*;.*$/gm, '')
  .replace('return tagMarked.lexer(src);', 'capture(src); return tagMarked.lexer(src);');
const it = (_name, execute) => execute();
it.each = rows => (_name, execute) => rows.forEach(row => execute(...row));
const expectation = new Proxy({}, {get: () => () => {}});
runInNewContext(transpile(file), {
  Marked,
  blockTagExtension,
  inlineTagExtension,
  it,
  describe: it,
  expect: () => expectation,
  capture: source => fixtures.add(source),
});

const sampleTag = '{% issue %}{"id":"EXAMPLE-1"}{% /issue %}';
const cases = [
  {label: 'inline code', source: 'Example: `' + sampleTag + '`'},
  {label: 'fenced code', source: '```text\n' + sampleTag + '\n```'},
  {label: 'indented code', source: '    ' + sampleTag},
  {
    label: 'paragraph then tag without blank line',
    source: 'Before\n' + sampleTag + '\nAfter',
  },
  {label: 'nested tags', source: '{% outer %}\n{% inner /%}\n{% /outer %}'},
  {label: 'typed attribute', source: '{% issue count=3 /%}'},
  {label: 'escaped quote', source: String.raw`{% issue label="a\"b" /%}`},
  {label: 'stream invalid JSON', source: '{% issue %}{bad{% /issue %}'},
  {label: 'multiple tags', source: 'First {% issue /%}; second {% release /%}.'},
  {label: 'blockquote', source: '> ' + sampleTag},
  {label: 'escape', source: '\\' + sampleTag},
  {label: 'Markdown link text', source: '[' + sampleTag + '](https://example.com)'},
];
const streaming = [
  ['paired', sampleTag + ' follows'],
  ['self-closing', '{% issue /%} follows'],
  ['multiline JSON', '{% chart %}{\n  "series": [1, 2]\n}{% /chart %} follows'],
  ['inline code', 'Read `' + sampleTag + '` for an example.'],
  ['fenced code', '```text\n' + sampleTag + '\n```'],
].flatMap(([kind, source]) =>
  Array.from({length: source.length + 1}, (_, end) => ({
    label: kind + ' prefix ' + end,
    source: source.slice(0, end),
  }))
);
const catalog = JSON.parse(
  readFileSync(
    resolve(repo, 'src/sentry/seer/agent/embed_widgets.generated.json'),
    'utf8'
  )
);
const catalogInputs = catalog.flatMap(widget =>
  (widget.examples ?? []).flatMap(({data}) =>
    widget.level.map(level => {
      const tag =
        '{% ' + widget.name + ' %}' + JSON.stringify(data) + '{% /' + widget.name + ' %}';
      return {
        label: widget.name + ' ' + level,
        source: level === 'inline' ? 'See ' + tag + ' for details.' : tag,
      };
    })
  )
);
const groups = {
  'existing Seer fixtures': Array.from(fixtures, source => ({source})),
  'generated embed catalog': catalogInputs,
  'additional probes': cases,
  'stream prefixes': streaming,
};
const all = Object.values(groups).flat();
const py = spawnSync(
  resolve(spikeDir, '.venv/bin/python'),
  [resolve(spikeDir, 'tag_plugin.py')],
  {input: JSON.stringify(all.map(({source}) => source)), encoding: 'utf-8'}
);
assert.equal(py.status, 0, py.stderr);
const parsed = JSON.parse(py.stdout);

function semanticEqual(expected, actual) {
  const semantic = tags => tags.map(({raw, ...data}) => data);
  try {
    assert.deepEqual(semantic(actual), semantic(expected));
    return true;
  } catch {
    return false;
  }
}

let index = 0;
for (const [group, inputs] of Object.entries(groups)) {
  const diffs = [];
  for (const {label, source} of inputs) {
    const expected = markedTags(source);
    const actual = parsed[index++];
    try {
      assert.deepEqual(actual, expected);
    } catch {
      diffs.push({label, source, expected, actual});
    }
  }
  console.log(
    JSON.stringify({
      group,
      total: inputs.length,
      matched: inputs.length - diffs.length,
      semanticMatches:
        inputs.length -
        diffs.filter(({expected, actual}) => !semanticEqual(expected, actual)).length,
      diffs,
    })
  );
  if (
    ['existing Seer fixtures', 'generated embed catalog'].includes(group) &&
    diffs.some(({expected, actual}) => !semanticEqual(expected, actual))
  ) {
    process.exitCode = 1;
  }
}

for (const [probeLabel, probeSource] of [
  ['standalone paired', sampleTag],
  ['tag followed by prose', sampleTag + ' follows'],
  ...cases
    .filter(({label}) =>
      [
        'fenced code',
        'indented code',
        'nested tags',
        'typed attribute',
        'escaped quote',
      ].includes(label)
    )
    .map(({label, source}) => [label, source]),
]) {
  const ast = Markdoc.parse(probeSource);
  const nodes = [...ast.walk()]
    .filter(node => node.tag)
    .map(node => ({
      tag: node.tag,
      inline: node.inline,
      attrs: node.attributes,
      children: node.children.map(child => child.type),
      errors: node.errors.map(error => error.id),
    }));
  console.log(JSON.stringify({markdoc: probeLabel, nodes}));
}

const prefixStart = all.length - streaming.length;
let previousKind = '';
let previousState = '';
for (const [{label}, tags] of streaming.map((input, i) => [
  input,
  parsed[prefixStart + i],
])) {
  const kind = label.split(' prefix ')[0];
  const state = tags.map(({level}) => level).join(', ') || 'none';
  if (kind !== previousKind || state !== previousState) {
    console.log(JSON.stringify({transition: label, detectedTags: state}));
  }
  previousKind = kind;
  previousState = state;
}
