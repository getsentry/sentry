import {getModelPlatform} from './modelName';

// Test suite for getModelPlatform function
describe('getModelPlatform Function', () => {
  it('returns platform for known modelId', () => {
    expect(getModelPlatform('gpt-3')).toBe('openai');
    expect(getModelPlatform('gpt-3.5')).toBe('openai');
    expect(getModelPlatform('gpt-4o')).toBe('openai');
    expect(getModelPlatform('gpt-4o-mini')).toBe('openai');
    expect(getModelPlatform('o1-mini')).toBe('openai');
    expect(getModelPlatform('o3')).toBe('openai');
    expect(getModelPlatform('o4')).toBe('openai');
    expect(getModelPlatform('openai/text-embedding-3-small')).toBe('openai');
    expect(getModelPlatform('text-embedding-3-large')).toBe('openai');
    expect(getModelPlatform('text-embedding-ada-002')).toBe('openai');

    expect(getModelPlatform('gemini-2.5')).toBe('gemini');
    expect(getModelPlatform('text-embedding-005')).toBe('google');
    expect(getModelPlatform('gemma-7b')).toBe('gemini');
    expect(getModelPlatform('claude-3.5-sonnet')).toBe('anthropic-claude');
    expect(getModelPlatform('cohere/command-r-plus')).toBe('cohere');
    expect(getModelPlatform('deepseek-coder')).toBe('deepseek');
    expect(getModelPlatform('grok-beta')).toBe('grok');
    expect(getModelPlatform('groq-llama')).toBe('groq');
    expect(getModelPlatform('huggingface/meta-llama/Llama-3.1')).toBe('huggingface');
    expect(getModelPlatform('mistral-7b')).toBe('mistral');
    expect(getModelPlatform('ministral-8b-latest')).toBe('mistral');
    expect(getModelPlatform('magistral-medium-latest')).toBe('mistral');
    expect(getModelPlatform('mixtral-8x7b-instruct-v0.1')).toBe('mistral');
    expect(getModelPlatform('codestral-latest')).toBe('mistral');
    expect(getModelPlatform('devstral-latest')).toBe('mistral');
    expect(getModelPlatform('pixtral-large-2502')).toBe('mistral');
    expect(getModelPlatform('voxtral-small-latest')).toBe('mistral');
    expect(getModelPlatform('nvidia/llama-3.1-nemotron')).toBe('nvidia');
    expect(getModelPlatform('perplexity-sonar')).toBe('perplexity');
    expect(getModelPlatform('sonar-pro')).toBe('perplexity');
    expect(getModelPlatform('amazon.titan-embed-text-v2:0')).toBe('amazon');
    expect(getModelPlatform('us.amazon.nova-lite-v1:0')).toBe('amazon');
    expect(getModelPlatform('nova-2-lite-v1')).toBe('amazon');
    expect(getModelPlatform('typesafe/jev-1.13-20260917')).toBe('typesafe-ai');
    expect(getModelPlatform('typesafe-ai/jev')).toBe('typesafe-ai');
    expect(getModelPlatform('jev-latest')).toBe('typesafe-ai');
    expect(getModelPlatform('@cf/cloudflare/clef')).toBe('cloudflare');
    expect(getModelPlatform('clef-flash')).toBe('cloudflare');
    expect(getModelPlatform('clef-omni')).toBe('cloudflare');
    expect(getModelPlatform('clairic')).toBe('cloudflare');
  });

  it('returns null for unknown modelId', () => {
    expect(getModelPlatform('unknown-model')).toBeNull();
    expect(getModelPlatform('Llama 3.1')).toBeNull();
    expect(getModelPlatform('Qwen 2.5')).toBeNull();
    expect(getModelPlatform('random-ai-model')).toBeNull();
  });

  it('does not match a keyword inside an unrelated model name', () => {
    expect(getModelPlatform('upstage/solar-pro4')).toBeNull();
    expect(getModelPlatform('allenai/molmo3-4b')).toBeNull();
    expect(getModelPlatform('sensenova-6.9-flash')).toBeNull();
    expect(getModelPlatform('nova-3')).toBeNull();
  });
});
