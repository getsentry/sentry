import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import type {PromptCacheRow} from 'sentry/views/explore/conversations/hooks/usePromptCache';

import {PromptCacheTable} from './promptCacheTable';

const organization = OrganizationFixture({features: ['gen-ai-prompt-cache-insights']});

const ROW: PromptCacheRow = {
  provider: 'anthropic',
  model: 'claude-sonnet-4',
  agent: 'support',
  callSite: {filePath: 'agents/support.py', function: 'reply'},
  ttlSeconds: 300,
  calls: 120,
  conversations: 8,
  expiredRewrites: 14,
  prefixChanges: 2,
  wastedUsd: 4.2,
  warmingCostUsd: 0.6,
  warmingSavingsUsd: 3.1,
  extendedTtlSavingsUsd: 0,
  monthlyWastedUsd: 540,
  monthlyWarmingSavingsUsd: 410,
  monthlyExtendedTtlSavingsUsd: 0,
  topConversations: [{conversationId: 'conv-a', projectId: '7', wastedUsd: 1.5}],
};

function mockPromptCache(rows: PromptCacheRow[], truncated = false) {
  return MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/agents/prompt-cache/`,
    body: {
      data: rows,
      meta: {
        sampledConversations: 50,
        sampledCalls: 900,
        unpricedCalls: 0,
        unsupportedCalls: 3,
        truncated,
      },
    },
  });
}

describe('PromptCacheTable', () => {
  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('ranks groups and links to their worst conversations', async () => {
    const request = mockPromptCache([ROW]);

    render(<PromptCacheTable />, {
      organization,
      initialRouterConfig: {
        location: {
          pathname: `/organizations/${organization.slug}/explore/agents/`,
          query: {query: 'gen_ai.agent.name:support'},
        },
      },
    });

    expect(await screen.findByText('claude-sonnet-4')).toBeInTheDocument();
    expect(request).toHaveBeenCalledWith(
      expect.any(String),
      expect.objectContaining({
        query: expect.objectContaining({query: 'gen_ai.agent.name:support'}),
      })
    );
    expect(screen.getByText('5 minutes cache lifetime')).toBeInTheDocument();
    expect(screen.getByText('agents/support.py in reply')).toBeInTheDocument();
    expect(screen.getByText('14 expired')).toBeInTheDocument();
    expect(screen.getByText('2 prefix changes')).toBeInTheDocument();
    expect(screen.getByText('$540')).toBeInTheDocument();
    expect(screen.getByText('$410')).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'conv-a'})).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/explore/agents/conversations/conv-a/?referrer=prompt-cache-table&project=7`
    );
    expect(
      screen.getByText(/3 calls from providers without a reliable cache lifetime/)
    ).toBeInTheDocument();
  });

  it('shows an empty state and a truncation notice', async () => {
    mockPromptCache([], true);

    render(<PromptCacheTable />, {organization});

    expect(
      await screen.findByText(
        'No prompt cache rewrites found in the sampled conversations.'
      )
    ).toBeInTheDocument();
    expect(
      screen.getByText(/had more LLM calls than one request reads/)
    ).toBeInTheDocument();
  });

  it('marks groups without a recorded call site', async () => {
    mockPromptCache([{...ROW, agent: null, callSite: null}]);

    render(<PromptCacheTable />, {organization});

    expect(await screen.findByText('(not recorded)')).toBeInTheDocument();
    expect(screen.getByText('(no agent)')).toBeInTheDocument();
  });
});
