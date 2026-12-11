import fetchMock from 'jest-fetch-mock';
import {ConfigFixture} from 'sentry-fixture/config';
import {EventFixture} from 'sentry-fixture/event';
import {EventAttachmentFixture} from 'sentry-fixture/eventAttachment';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';

import {EventAttachments} from './eventAttachments';

describe('EventAttachments', () => {
  const {organization, project} = initializeOrg({
    organization: {
      features: ['event-attachments'],
      orgRole: 'member',
      attachmentsRole: 'member',
    },
  });
  const event = EventFixture({metadata: {stripped_crash: false}});

  const props = {group: undefined, project, event};

  const attachmentsUrl = `/projects/${organization.slug}/${project.slug}/events/${event.id}/attachments/`;

  beforeEach(() => {
    ConfigStore.loadInitialData(ConfigFixture());
    ProjectsStore.loadInitialData([project]);
    MockApiClient.clearMockResponses();
    fetchMock.resetMocks();
  });

  it('shows attachments limit reached notice with stripped_crash: true', async () => {
    MockApiClient.addMockResponse({url: attachmentsUrl, body: []});
    const strippedCrashEvent = {...event, metadata: {stripped_crash: true}};
    render(<EventAttachments {...props} event={strippedCrashEvent} />, {organization});

    expect(await screen.findByText('Attachments (0)')).toBeInTheDocument();

    expect(await screen.findByRole('link', {name: 'View crashes'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/issues/1/attachments/?attachmentFilter=onlyCrash'
    );

    expect(screen.getByRole('link', {name: 'configure limit'})).toHaveAttribute(
      'href',
      `/settings/org-slug/projects/${project.slug}/security-and-privacy/`
    );

    expect(
      screen.getByText(
        'Your limit of stored crash reports has been reached for this issue.',
        {exact: false}
      )
    ).toBeInTheDocument();
  });

  describe('attachments quota exceeded', () => {
    const quotaOrganization = {
      ...organization,
      features: [...organization.features, 'attachments-quota-exceeded-notice'],
    };
    const rateLimitedEvent = (reasonCode: string) => ({
      ...event,
      contexts: {
        ...event.contexts,
        attachments: {
          type: 'attachments' as const,
          rate_limited: [{type: 'event.minidump', reason_code: reasonCode}],
        },
      },
    });
    const quotaExceededEvent = rateLimitedEvent('attachment_usage_exceeded');

    it.each([
      'attachment_usage_exceeded',
      'project_quota_attachment_usage_exceeded',
      'usage_exceeded',
    ])('explains that no attachments were stored (%s)', async reasonCode => {
      MockApiClient.addMockResponse({url: attachmentsUrl, body: []});

      render(<EventAttachments {...props} event={rateLimitedEvent(reasonCode)} />, {
        organization: quotaOrganization,
      });

      expect(await screen.findByText('Attachments (0)')).toBeInTheDocument();
      expect(
        screen.getByText(
          "This event had attachments, but they weren't stored because your attachment quota was exceeded at the time the event was ingested.",
          {exact: false}
        )
      ).toBeInTheDocument();
      expect(
        screen.getByRole('link', {name: 'View your attachment usage'})
      ).toHaveAttribute(
        'href',
        `/settings/org-slug/stats/?dataCategory=attachments&project=${project.id}`
      );
    });

    it('explains that some attachments were not stored', async () => {
      MockApiClient.addMockResponse({
        url: attachmentsUrl,
        body: [EventAttachmentFixture()],
      });

      render(<EventAttachments {...props} event={quotaExceededEvent} />, {
        organization: quotaOrganization,
      });

      expect(await screen.findByText('Attachments (1)')).toBeInTheDocument();
      expect(
        screen.getByText(
          "Some of this event's attachments weren't stored because your attachment quota was exceeded at the time the event was ingested.",
          {exact: false}
        )
      ).toBeInTheDocument();
    });

    it.each(['smart_rate_limit', 'error_usage_exceeded'])(
      'ignores attachments dropped by other rate limits (%s)',
      async reasonCode => {
        MockApiClient.addMockResponse({url: attachmentsUrl, body: []});

        const {container} = render(
          <EventAttachments {...props} event={rateLimitedEvent(reasonCode)} />,
          {organization: quotaOrganization}
        );

        await tick();

        expect(container).toBeEmptyDOMElement();
      }
    );

    it('does not render without the feature flag', async () => {
      MockApiClient.addMockResponse({url: attachmentsUrl, body: []});

      const {container} = render(
        <EventAttachments {...props} event={quotaExceededEvent} />,
        {organization}
      );

      await tick();

      expect(container).toBeEmptyDOMElement();
    });
  });

  it('does not render anything if no attachments (nor stripped) are available', async () => {
    MockApiClient.addMockResponse({url: attachmentsUrl, body: []});
    const {container} = render(
      <EventAttachments
        {...props}
        event={{...event, metadata: {stripped_crash: false}}}
      />,
      {organization}
    );

    // No loading state to wait for
    await tick();

    expect(container).toBeEmptyDOMElement();
  });

  it('displays message when user lacks permission to preview an attachment', async () => {
    const {organization: orgWithWrongAttachmentRole} = initializeOrg({
      organization: {features: ['event-attachments'], orgRole: 'member', access: []},
    });
    const attachment = EventAttachmentFixture({
      name: 'some_file.txt',
      headers: {'Content-Type': 'text/plain'},
      mimetype: 'text/plain',
      size: 100,
    });
    MockApiClient.addMockResponse({url: attachmentsUrl, body: [attachment]});

    render(<EventAttachments {...props} />, {organization: orgWithWrongAttachmentRole});

    expect(await screen.findByText('Attachments (1)')).toBeInTheDocument();

    expect(screen.getByRole('button', {name: /preview/i})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    await userEvent.hover(screen.getByRole('button', {name: /preview/i}));

    await screen.findByText(/insufficient permissions to preview attachments/i);
  });

  it('can open attachment previews', async () => {
    const attachment = EventAttachmentFixture({
      name: 'some_file.txt',
      headers: {'Content-Type': 'text/plain'},
      mimetype: 'text/plain',
      size: 100,
    });
    MockApiClient.addMockResponse({url: attachmentsUrl, body: [attachment]});

    const previewUrl = `/api/0/projects/${organization.slug}/${project.slug}/events/${event.id}/attachments/${attachment.id}/?download`;
    fetchMock.route(previewUrl, 'file contents');

    render(<EventAttachments {...props} />, {organization});

    expect(await screen.findByText('Attachments (1)')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: /preview/i}));

    expect(await screen.findByText('file contents')).toBeInTheDocument();
  });

  it('points the download link at the region URL', async () => {
    ConfigStore.loadInitialData(
      ConfigFixture({
        features: new Set(['system:multi-region']),
        links: {
          organizationUrl: 'https://org-slug.sentry.io',
          sentryUrl: 'https://sentry.io',
          regionUrl: 'https://us.sentry.io',
        },
      })
    );
    const attachment = EventAttachmentFixture();
    MockApiClient.addMockResponse({url: attachmentsUrl, body: [attachment]});

    render(<EventAttachments {...props} />, {organization});

    expect(await screen.findByRole('button', {name: 'Download'})).toHaveAttribute(
      'href',
      `https://us.sentry.io/api/0/projects/${organization.slug}/${project.slug}/events/${attachment.event_id}/attachments/${attachment.id}/?download=1`
    );
  });

  it('can delete attachments', async () => {
    const attachment1 = EventAttachmentFixture({id: '1', name: 'pic_1.png'});
    const attachment2 = EventAttachmentFixture({id: '2', name: 'pic_2.png'});
    MockApiClient.addMockResponse({
      url: attachmentsUrl,
      body: [attachment1, attachment2],
    });
    const deleteMock = MockApiClient.addMockResponse({
      url: '/projects/org-slug/project-slug/events/1/attachments/1/',
      method: 'DELETE',
    });

    render(<EventAttachments {...props} />, {organization});
    renderGlobalModal();

    expect(await screen.findByText('Attachments (2)')).toBeInTheDocument();

    await userEvent.click(screen.getAllByRole('button', {name: 'Delete'})[0]!);
    await userEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', {name: /delete/i})
    );

    // Should make the delete request and remove the attachment optimistically
    await waitFor(() => {
      expect(deleteMock).toHaveBeenCalled();
    });
    expect(screen.queryByTestId('pic_1.png')).not.toBeInTheDocument();
  });

  it('disables delete without attachment:write', async () => {
    const {organization: orgWithoutWrite} = initializeOrg({
      organization: {features: ['event-attachments'], access: ['attachment:read']},
    });
    MockApiClient.addMockResponse({
      url: attachmentsUrl,
      body: [EventAttachmentFixture({id: '1', name: 'pic_1.png'})],
    });

    render(<EventAttachments {...props} />, {organization: orgWithoutWrite});

    expect(await screen.findByText('Attachments (1)')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Delete'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(screen.getByRole('button', {name: 'Download'})).toBeEnabled();
  });

  it('enables delete with attachment:write on the project', async () => {
    const {organization: orgWithRead} = initializeOrg({
      organization: {features: ['event-attachments'], access: ['attachment:read']},
    });
    ProjectsStore.loadInitialData([{...project, access: ['attachment:write']}]);
    MockApiClient.addMockResponse({
      url: attachmentsUrl,
      body: [EventAttachmentFixture({id: '1', name: 'pic_1.png'})],
    });

    render(<EventAttachments {...props} />, {organization: orgWithRead});

    expect(await screen.findByText('Attachments (1)')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Delete'})).not.toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });

  it('disables delete without attachment:read', async () => {
    const {organization: orgWithWrite} = initializeOrg({
      organization: {features: ['event-attachments'], access: ['attachment:write']},
    });
    MockApiClient.addMockResponse({
      url: attachmentsUrl,
      body: [EventAttachmentFixture({id: '1', name: 'pic_1.png'})],
    });

    render(<EventAttachments {...props} />, {organization: orgWithWrite});

    expect(await screen.findByText('Attachments (1)')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Delete'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });
});
