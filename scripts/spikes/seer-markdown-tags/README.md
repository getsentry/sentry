# Seer Markdown tag parser spike

This prototype tests whether a markdown-it-py block rule and inline rule can reproduce Seer's Marked tag tokens. The rules emit a single embed token with its name, placement, string attributes, optional JSON data, and raw tag. The input is a document snapshot.

## Run the comparison

From the Sentry checkout, with its Node dependencies installed and its Python virtualenv configured:

```sh
cd scripts/spikes/seer-markdown-tags
uv venv --python ../../../.venv/bin/python .venv
uv pip install --python .venv/bin/python markdown-it-py==4.0.0
npm install --prefix . --no-save --no-package-lock @markdoc/markdoc@0.7.0
node compare.js
```

The comparison runs the existing Seer Marked tokenizer on inputs collected from its tag tests and generated embed examples, extra Markdown cases, and successive prefixes of five streamed messages. It checks Python token parity, then prints AST observations from Stripe Markdoc 0.7.0. Semantic mismatches in the existing fixtures or generated examples fail the run. Raw-source differences are reported separately.

## Markdoc comparison

[Markdoc's tokenizer plugin](https://github.com/markdoc/markdoc/blob/main/packages/markdoc/src/tokenizer/plugins/annotations.ts) uses the markdown-it block and inline hooks, a PEG grammar for typed tag attributes, and an AST stack for nested tags. Seer's existing tokenizer recognizes a complete matching tag pair as one token and parses the body as JSON. The prototype follows Seer's dialect.

A standalone tag pair containing JSON on one line is a block embed in Seer and an inline tag with a text child in Markdoc. Markdoc also handles nested tags, typed attributes, escaped quotes, and tags inside fenced code by default.

## Streaming limitations

The parser runs on snapshots and does not decide when streamed output is final. A complete tag can change from block to inline when prose arrives. A tag in an open inline code span can appear briefly and disappear when the backtick arrives. Use finalized Markdown or explicit tool-result events when emitting Slack blocks.

The prototype extracts tokens only. Slack rendering and embed schema validation are outside the spike.

## Results

The comparison against master at `b686d684f7f6f` matched the embed name, placement, attributes, and payload in 43 of 43 existing fixture inputs, 84 of 84 generated embed examples, and 244 of 244 streamed prefixes.

The extra probes exposed one semantic difference around an escaped opening brace. Marked also adds trailing newlines to several raw tokens. Exact results are in [results.jsonl](results.jsonl).
