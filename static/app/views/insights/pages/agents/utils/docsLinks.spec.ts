import {
  AI_AGENTS_GETTING_STARTED_DOCS_LINK,
  AI_INSTRUMENTATION_DOCS_LINKS,
  getAiInstrumentationDocsLink,
  getUnsupportedPlatformAgentTracingDocs,
} from './docsLinks';

describe('getAiInstrumentationDocsLink', () => {
  it.each(['javascript', 'javascript-react', 'node', 'node-express', 'bun', 'deno'])(
    'returns the JavaScript guide for %s',
    platform => {
      expect(getAiInstrumentationDocsLink(platform)).toBe(
        AI_INSTRUMENTATION_DOCS_LINKS.javascript
      );
    }
  );

  it.each(['python', 'python-django'])('returns the Python guide for %s', platform => {
    expect(getAiInstrumentationDocsLink(platform)).toBe(
      AI_INSTRUMENTATION_DOCS_LINKS.python
    );
  });

  it.each(['php-laravel', 'ruby', undefined])(
    'falls back to the getting-started guide for %s',
    platform => {
      expect(getAiInstrumentationDocsLink(platform)).toBe(
        AI_AGENTS_GETTING_STARTED_DOCS_LINK
      );
    }
  );
});

describe('getUnsupportedPlatformAgentTracingDocs', () => {
  it.each([
    [
      'dotnet-aspnetcore',
      [
        'https://docs.sentry.io/platforms/dotnet/tracing/instrumentation/ai-agents-module/',
      ],
    ],
    [
      'ruby-rails',
      [
        'https://docs.sentry.io/platforms/ruby/tracing/instrumentation/custom-instrumentation/ai-agents-module/',
      ],
    ],
    ['java', []],
  ])('returns the docs for %s', (platform, hrefs) => {
    expect(
      getUnsupportedPlatformAgentTracingDocs(platform).map(link => link.href)
    ).toEqual(hrefs);
  });

  it.each([
    [
      'react-native',
      'https://docs.sentry.io/platforms/react-native/integrations/openai/',
    ],
    [
      'expo',
      'https://docs.sentry.io/platforms/react-native/guides/expo/integrations/openai/',
    ],
  ])('returns the AI integration docs for %s', (platform, openAiHref) => {
    const links = getUnsupportedPlatformAgentTracingDocs(platform);

    expect(links).toHaveLength(4);
    expect(links[0]!.href).toBe(openAiHref);
  });
});
