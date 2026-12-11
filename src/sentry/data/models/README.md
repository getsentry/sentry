# Sentry ML Models

This directory contains machine learning models used by Sentry.

## Tokenizer Model

### jina-embeddings-v2-base-en

This directory contains the tokenizer model for the Jina AI embeddings v2 base English model.

- **Model**: `jinaai/jina-embeddings-v2-base-en`
- **File**: `jina-embeddings-v2-base-en/tokenizer.json`
- **Usage**: Used by `src/sentry/seer/similarity/utils.py` for tokenizing stacktrace text

### Updating the Model

To update or re-download the tokenizer model, run from the repository root:

```bash
curl -fsSL -o src/sentry/data/models/jina-embeddings-v2-base-en/tokenizer.json \
  https://huggingface.co/jinaai/jina-embeddings-v2-base-en/resolve/main/tokenizer.json
```

`Tokenizer.from_pretrained` does not work in the Sentry environment, because
`huggingface-hub` is excluded from the dependencies in `pyproject.toml`.
