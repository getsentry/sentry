import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {Image} from '@sentry/scraps/image';

import * as analytics from 'sentry/utils/analytics';
import {OrganizationContext} from 'sentry/utils/organizationContext';

import {ProductEmptyState} from './productEmptyState';

function countTracked(trackAnalytics: jest.SpyInstance, eventKey: string) {
  return trackAnalytics.mock.calls.filter(([key]) => key === eventKey).length;
}

describe('ProductEmptyState', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture({id: 'proj-123', slug: 'my-project', platform: 'node'});
  const url = `/organizations/${organization.slug}/agent-handoff/prompts/`;
  const code = 'sntryh_example';
  const handoffId = 'a'.repeat(32);
  const write = jest.fn();

  const baseProps = {
    title: 'Search and visualize logs at scale',
    benefits: ['View logs in context with errors', 'Query and filter by any attribute'],
    media: <Image src="/test.svg" alt="test" />,
    agentSteps: ['Install the Sentry CLI', 'Configure logs', 'Verify logs arrive'],
    manualSetup: <div data-test-id="manual-content">Manual steps here</div>,
    product: 'tracing' as const,
    productName: 'Tracing',
    project,
    feedbackSource: 'product-empty-state-test',
  };

  beforeEach(() => {
    jest.clearAllMocks();
    MockApiClient.clearMockResponses();
    class TestClipboardItem {
      constructor(public data: Record<string, Promise<Blob>>) {}
    }
    Object.assign(globalThis, {ClipboardItem: TestClipboardItem});
    write.mockResolvedValue(undefined);
    Object.assign(navigator, {clipboard: {write}});
  });

  afterEach(() => {
    jest.restoreAllMocks();
    Reflect.deleteProperty(navigator, 'clipboard');
    Reflect.deleteProperty(globalThis, 'ClipboardItem');
  });

  it('shows the product name and project in the card header', () => {
    render(<ProductEmptyState {...baseProps} />, {organization});

    expect(screen.getByText(/Set up Tracing for/)).toBeInTheDocument();
    expect(screen.getByText('my-project')).toBeInTheDocument();
  });

  it('fires agent_setup_viewed on mount', () => {
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');

    render(<ProductEmptyState {...baseProps} />, {organization});

    expect(trackAnalytics).toHaveBeenCalledWith(
      'product_empty_state.agent_setup_viewed',
      {
        organization: expect.objectContaining({id: organization.id}),
        platform: 'node',
        product: 'tracing',
        project_id: 'proj-123',
      }
    );
  });

  it('fires agent_setup_viewed once while the same project stays on screen', async () => {
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');

    const {rerender} = render(
      <OrganizationContext value={organization}>
        <ProductEmptyState {...baseProps} />
      </OrganizationContext>
    );

    // A refreshed project or organization object and a mode switch are not new views.
    rerender(
      <OrganizationContext value={{...organization}}>
        <ProductEmptyState {...baseProps} project={{...project}} />
      </OrganizationContext>
    );
    await userEvent.click(screen.getByRole('radio', {name: 'Manually'}));
    await userEvent.click(screen.getByRole('radio', {name: 'Using my coding agent'}));

    expect(countTracked(trackAnalytics, 'product_empty_state.agent_setup_viewed')).toBe(
      1
    );
  });

  it('fires agent_setup_command_copied with handoff_id after copying', async () => {
    const mintHandoff = MockApiClient.addMockResponse({
      url,
      method: 'POST',
      body: {code, handoffId, expiresAt: new Date(Date.now() + 300_000).toISOString()},
    });
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');

    render(<ProductEmptyState {...baseProps} />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));

    await waitFor(() =>
      expect(trackAnalytics).toHaveBeenCalledWith(
        'product_empty_state.agent_setup_command_copied',
        {
          organization: expect.objectContaining({id: organization.id}),
          handoff_id: handoffId,
          platform: 'node',
          product: 'tracing',
          project_id: 'proj-123',
        }
      )
    );
    expect(
      countTracked(trackAnalytics, 'product_empty_state.agent_setup_command_copied')
    ).toBe(1);

    // A second copy is a second event, but it reuses the handoff, so funnels
    // should count distinct handoff_id.
    await userEvent.click(screen.getByRole('button', {name: 'Copied prompt'}));

    await waitFor(() =>
      expect(
        countTracked(trackAnalytics, 'product_empty_state.agent_setup_command_copied')
      ).toBe(2)
    );
    expect(mintHandoff).toHaveBeenCalledTimes(1);
  });

  it('fires agent_setup_mode_selected when switching to manual', async () => {
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');

    render(<ProductEmptyState {...baseProps} />, {organization});

    await userEvent.click(screen.getByRole('radio', {name: 'Manually'}));

    expect(trackAnalytics).toHaveBeenCalledWith(
      'product_empty_state.agent_setup_mode_selected',
      {
        organization: expect.objectContaining({id: organization.id}),
        mode: 'manual',
        product: 'tracing',
        project_id: 'proj-123',
      }
    );

    // Clicking the mode that is already selected is not another switch.
    await userEvent.click(screen.getByRole('radio', {name: 'Manually'}));

    expect(
      countTracked(trackAnalytics, 'product_empty_state.agent_setup_mode_selected')
    ).toBe(1);
  });

  it('"Manually" shows the manual content', async () => {
    render(<ProductEmptyState {...baseProps} />, {organization});

    await userEvent.click(screen.getByRole('radio', {name: 'Manually'}));

    expect(screen.getByTestId('manual-content')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Copy prompt'})).not.toBeInTheDocument();
  });

  it('shows only the manual content when the agent cannot set up the project', () => {
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');

    render(<ProductEmptyState {...baseProps} manualOnly />, {organization});

    expect(screen.getByTestId('manual-content')).toBeInTheDocument();
    expect(screen.queryByRole('radio', {name: 'Manually'})).not.toBeInTheDocument();
    expect(countTracked(trackAnalytics, 'product_empty_state.agent_setup_viewed')).toBe(
      0
    );
  });
});
