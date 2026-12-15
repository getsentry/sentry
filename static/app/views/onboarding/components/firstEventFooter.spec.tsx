import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {OnboardingContextProvider} from 'sentry/components/onboarding/onboardingContext';
import type {PlatformKey} from 'sentry/types/platform';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';

import {FirstEventFooter} from './firstEventFooter';

describe('FirstEventFooter', () => {
  const organization = OrganizationFixture();

  it('links to the issue whose firstSeen is nearest to the first event', async () => {
    const project = ProjectFixture({firstEvent: '2026-04-21T00:00:00.123456Z'});
    MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/issues/`,
      body: [
        GroupFixture({id: '10', firstSeen: '2026-04-21T00:05:00Z'}),
        GroupFixture({id: '20', firstSeen: '2026-04-21T00:00:00Z'}),
      ],
    });

    render(
      <FirstEventFooter
        organization={organization}
        project={project}
        onClickSetupLater={jest.fn()}
      />,
      {organization}
    );

    const button = await screen.findByRole('button', {name: 'Take me to my error'});
    await waitFor(() =>
      expect(button).toHaveAttribute(
        'href',
        `/organizations/${organization.slug}/issues/20/?referrer=onboarding-first-event-footer`
      )
    );
    expect(screen.queryByRole('button', {name: 'Set up later'})).not.toBeInTheDocument();
  });

  it('falls back to the project issue list when the project has no issues', async () => {
    const project = ProjectFixture({firstEvent: '2026-04-21T00:00:00Z'});
    const issuesRequest = MockApiClient.addMockResponse({
      url: `/projects/${organization.slug}/${project.slug}/issues/`,
      body: [],
    });

    render(
      <FirstEventFooter
        organization={organization}
        project={project}
        onClickSetupLater={jest.fn()}
      />,
      {organization}
    );

    const button = await screen.findByRole('button', {name: 'Take me to my error'});
    await waitFor(() => expect(issuesRequest).toHaveBeenCalled());
    expect(button).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/issues/?project=${project.id}&referrer=onboarding-first-event-footer`
    );
  });

  describe('while waiting for the first event', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      try {
        cleanup();
        jest.runOnlyPendingTimers();
      } finally {
        jest.useRealTimers();
      }
    });

    async function hoverTroubleshootingTip(platform: PlatformKey) {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      const project = ProjectFixture({firstEvent: null, platform});

      render(
        <FirstEventFooter
          organization={organization}
          project={project}
          onClickSetupLater={jest.fn()}
        />,
        {organization}
      );

      expect(screen.getByText('Waiting for error')).toBeInTheDocument();
      expect(
        screen.queryByRole('img', {name: 'More information'})
      ).not.toBeInTheDocument();

      act(() => jest.advanceTimersByTime(2 * 60 * 1000));

      expect(screen.getByText('Still waiting for error')).toBeInTheDocument();
      await user.hover(screen.getByRole('img', {name: 'More information'}));
      act(() => jest.advanceTimersByTime(1000));
    }

    it('offers browser troubleshooting help for browser SDKs', async () => {
      await hoverTroubleshootingTip('javascript-react');

      expect(screen.getByText(/Ad blockers and privacy extensions/)).toBeInTheDocument();
    });

    it('offers general troubleshooting help for server SDKs', async () => {
      await hoverTroubleshootingTip('python');

      expect(
        screen.getByText(/initialized with the DSN shown above/)
      ).toBeInTheDocument();
      expect(screen.queryByText(/Ad blockers/)).not.toBeInTheDocument();
    });

    it('drops the troubleshooting help once the first event arrives', () => {
      const project = ProjectFixture({firstEvent: null});
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/issues/`,
        body: [],
      });

      const {rerender} = render(
        <FirstEventFooter
          organization={organization}
          project={project}
          onClickSetupLater={jest.fn()}
        />,
        {organization}
      );

      act(() => jest.advanceTimersByTime(2 * 60 * 1000));
      expect(screen.getByRole('img', {name: 'More information'})).toBeInTheDocument();

      rerender(
        <FirstEventFooter
          organization={organization}
          project={{...project, firstEvent: '2026-04-21T00:00:00Z'}}
          onClickSetupLater={jest.fn()}
        />
      );

      expect(screen.getByText('Error Received')).toBeInTheDocument();
      expect(
        screen.queryByRole('img', {name: 'More information'})
      ).not.toBeInTheDocument();
    });
  });

  describe('when the project cannot be loaded', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(() => {
      try {
        cleanup();
        jest.runOnlyPendingTimers();
      } finally {
        jest.useRealTimers();
      }
    });

    it('explains that Sentry stopped checking and offers a reload', async () => {
      const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
      const project = ProjectFixture({firstEvent: null, platform: 'python'});

      render(
        <FirstEventFooter
          organization={organization}
          project={project}
          isProjectUnavailable
          onClickSetupLater={jest.fn()}
        />,
        {organization}
      );

      expect(screen.getByText("Can't check for errors")).toBeInTheDocument();
      expect(screen.queryByText('Waiting for error')).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Reload'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Set up later'})).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'View Sample Error'})
      ).not.toBeInTheDocument();

      await user.hover(screen.getByRole('img', {name: 'More information'}));
      act(() => jest.advanceTimersByTime(1000));
      expect(
        await screen.findByText(/may have been deleted, or you may no longer have access/)
      ).toBeInTheDocument();
    });

    it('does not show the waiting troubleshooting help', () => {
      const project = ProjectFixture({firstEvent: null, platform: 'python'});

      render(
        <FirstEventFooter
          organization={organization}
          project={project}
          isProjectUnavailable
          onClickSetupLater={jest.fn()}
        />,
        {organization}
      );

      act(() => jest.advanceTimersByTime(2 * 60 * 1000));

      expect(screen.queryByText('Still waiting for error')).not.toBeInTheDocument();
      expect(screen.getByText("Can't check for errors")).toBeInTheDocument();
    });
  });

  describe('onboarding session', () => {
    function setUpOnboardingSession() {
      const project = ProjectFixture({firstEvent: '2026-04-21T00:00:00Z'});
      MockApiClient.addMockResponse({
        url: `/projects/${organization.slug}/${project.slug}/issues/`,
        body: [GroupFixture({id: '20', firstSeen: '2026-04-21T00:00:00Z'})],
      });
      sessionStorageWrapper.setItem(
        'onboarding',
        JSON.stringify({selectedPlatform: {key: project.platform}})
      );
      return project;
    }

    it('clears the session when the user goes to their error', async () => {
      const project = setUpOnboardingSession();

      render(
        <OnboardingContextProvider>
          <FirstEventFooter
            organization={organization}
            project={project}
            onClickSetupLater={jest.fn()}
          />
        </OnboardingContextProvider>,
        {organization}
      );

      await userEvent.click(
        await screen.findByRole('button', {name: 'Take me to my error'})
      );

      expect(sessionStorageWrapper.getItem('onboarding')).toBeNull();
    });

    it('keeps the session when the error opens in a new tab', async () => {
      const project = setUpOnboardingSession();

      render(
        <OnboardingContextProvider>
          <FirstEventFooter
            organization={organization}
            project={project}
            onClickSetupLater={jest.fn()}
          />
        </OnboardingContextProvider>,
        {organization}
      );

      fireEvent.click(await screen.findByRole('button', {name: 'Take me to my error'}), {
        metaKey: true,
      });

      expect(sessionStorageWrapper.getItem('onboarding')).not.toBeNull();
    });
  });
});
