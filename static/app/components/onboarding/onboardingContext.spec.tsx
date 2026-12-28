import {useState} from 'react';
import {RepositoryFixture} from 'sentry-fixture/repository';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ProductSolution} from './gettingStartedDoc/types';
import {OnboardingContextProvider, useOnboardingContext} from './onboardingContext';

const platform = {
  key: 'javascript-nextjs' as const,
  name: 'Next.js',
  language: 'javascript',
  type: 'framework' as const,
  link: null,
  category: 'browser' as const,
};

function StateConsumer() {
  const {
    createdProject,
    selectedRepository,
    selectedPlatform,
    selectedFeatures,
    setSelectedPlatform,
    resetOnboarding,
  } = useOnboardingContext();
  return (
    <div>
      <div>{selectedRepository ? `repo:${selectedRepository.id}` : 'no-repo'}</div>
      <div>{selectedPlatform ? `platform:${selectedPlatform.key}` : 'no-platform'}</div>
      <div>
        {selectedFeatures ? `features:${selectedFeatures.length}` : 'no-features'}
      </div>
      <div>{createdProject ? `project:${createdProject.slug}` : 'no-project'}</div>
      <button onClick={() => setSelectedPlatform(undefined)}>Clear platform</button>
      <button onClick={() => resetOnboarding()}>Reset onboarding</button>
    </div>
  );
}

function ExitConsumer({onExit}: {onExit: () => void}) {
  const {discardOnboardingSession} = useOnboardingContext();
  return (
    <button
      onClick={() => {
        discardOnboardingSession();
        onExit();
      }}
    >
      Leave flow
    </button>
  );
}

/**
 * Mirrors leaving the onboarding flow: one click both clears the session and
 * unmounts the provider, giving React no render in which to process a pending
 * state update.
 */
function ExitFlowHarness() {
  const [inFlow, setInFlow] = useState(true);

  if (!inFlow) {
    return <div>left the flow</div>;
  }

  return (
    <OnboardingContextProvider>
      <ExitConsumer onExit={() => setInFlow(false)} />
    </OnboardingContextProvider>
  );
}

describe('OnboardingContextProvider', () => {
  afterEach(() => {
    window.sessionStorage.clear();
  });

  it('drops a stale optimistic repository and its derived state on load', async () => {
    // An optimistic repo (empty id) persisted mid-resolution can never fetch
    // detection. Dropping it must also clear the repo-derived platform and
    // features so the platform step doesn't show a platform with no repo.
    render(
      <OnboardingContextProvider
        initialValue={{
          selectedRepository: RepositoryFixture({id: ''}),
          selectedPlatform: platform,
          selectedFeatures: [ProductSolution.ERROR_MONITORING],
        }}
      >
        <StateConsumer />
      </OnboardingContextProvider>
    );

    expect(await screen.findByText('no-repo')).toBeInTheDocument();
    expect(screen.getByText('no-platform')).toBeInTheDocument();
    expect(screen.getByText('no-features')).toBeInTheDocument();
  });

  it('keeps a resolved repository and its derived state on load', () => {
    render(
      <OnboardingContextProvider
        initialValue={{
          selectedRepository: RepositoryFixture({id: '42'}),
          selectedPlatform: platform,
          selectedFeatures: [ProductSolution.ERROR_MONITORING],
        }}
      >
        <StateConsumer />
      </OnboardingContextProvider>
    );

    expect(screen.getByText('repo:42')).toBeInTheDocument();
    expect(screen.getByText('platform:javascript-nextjs')).toBeInTheDocument();
    expect(screen.getByText('features:1')).toBeInTheDocument();
  });

  it('lifts a legacy createdProjectSlug into createdProject on load', async () => {
    // Sessions written before createdProject existed hold only the slug. The
    // legacy key is dropped so the lift runs once.
    sessionStorage.setItem(
      'onboarding',
      JSON.stringify({
        selectedRepository: RepositoryFixture({id: '42'}),
        selectedPlatform: platform,
        createdProjectSlug: 'javascript-nextjs',
      })
    );

    render(
      <OnboardingContextProvider>
        <StateConsumer />
      </OnboardingContextProvider>
    );

    expect(await screen.findByText('project:javascript-nextjs')).toBeInTheDocument();
    expect(screen.getByText('repo:42')).toBeInTheDocument();
    const stored = JSON.parse(sessionStorage.getItem('onboarding') ?? '{}');
    expect(stored.createdProject).toEqual({slug: 'javascript-nextjs'});
    expect(stored).not.toHaveProperty('createdProjectSlug');
  });

  it('does not lift a legacy createdProjectSlug past a stale repository clear', async () => {
    // The stale-repo guard clears repo-derived state, and the created project
    // is derived. The lift is ordered before it so the clear wins.
    sessionStorage.setItem(
      'onboarding',
      JSON.stringify({
        selectedRepository: RepositoryFixture({id: ''}),
        selectedPlatform: platform,
        createdProjectSlug: 'javascript-nextjs',
      })
    );

    render(
      <OnboardingContextProvider>
        <StateConsumer />
      </OnboardingContextProvider>
    );

    expect(await screen.findByText('no-repo')).toBeInTheDocument();
    expect(screen.getByText('no-project')).toBeInTheDocument();
    expect(JSON.parse(sessionStorage.getItem('onboarding') ?? '{}')).not.toHaveProperty(
      'createdProjectSlug'
    );
  });

  it('loads a session written by the retired messaging step', () => {
    // Sessions from the messaging experiment can still hold its keys.
    sessionStorage.setItem(
      'onboarding',
      JSON.stringify({
        selectedRepository: RepositoryFixture({id: '42'}),
        selectedPlatform: platform,
        createdProject: {
          slug: 'javascript-nextjs',
          messagingSelection: {
            provider: 'slack',
            integrationId: '15',
            channel: '#alerts',
          },
        },
        messagingSetup: {
          mode: 'selected',
          providerKey: 'slack',
          integrationId: '15',
          channelId: 'C123',
          channelName: '#alerts',
        },
      })
    );

    render(
      <OnboardingContextProvider>
        <StateConsumer />
      </OnboardingContextProvider>
    );

    expect(screen.getByText('repo:42')).toBeInTheDocument();
    expect(screen.getByText('platform:javascript-nextjs')).toBeInTheDocument();
    expect(screen.getByText('project:javascript-nextjs')).toBeInTheDocument();
  });
});

describe('OnboardingContextProvider session semantics', () => {
  afterEach(() => {
    window.sessionStorage.clear();
  });

  it('keeps the rest of the session when clearing the selected platform', async () => {
    render(
      <OnboardingContextProvider
        initialValue={{
          selectedRepository: RepositoryFixture({id: '42'}),
          selectedPlatform: platform,
        }}
      >
        <StateConsumer />
      </OnboardingContextProvider>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Clear platform'}));

    // Clearing one field must stay local to that field. This previously routed
    // through removeOnboarding and wiped the whole session, taking the connected
    // repository with it.
    expect(screen.getByText('no-platform')).toBeInTheDocument();
    expect(screen.getByText('repo:42')).toBeInTheDocument();
    expect(JSON.parse(sessionStorage.getItem('onboarding') ?? '{}')).toMatchObject({
      selectedRepository: {id: '42'},
    });
  });

  it('clears persisted session state on resetOnboarding', async () => {
    // Seeded through sessionStorage rather than the initialValue prop:
    // useSessionStorage's removeItem resets in-memory state back to
    // initialValue, so a seeded prop would be restored rather than cleared.
    // The real provider passes no initialValue, so removal is total there.
    sessionStorage.setItem(
      'onboarding',
      JSON.stringify({
        selectedRepository: RepositoryFixture({id: '42'}),
        selectedPlatform: platform,
      })
    );

    render(
      <OnboardingContextProvider>
        <StateConsumer />
      </OnboardingContextProvider>
    );
    expect(screen.getByText('platform:javascript-nextjs')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Reset onboarding'}));

    expect(screen.getByText('no-platform')).toBeInTheDocument();
    expect(screen.getByText('no-repo')).toBeInTheDocument();
    expect(sessionStorage.getItem('onboarding')).toBeNull();
  });

  it('clears persisted session state when the provider unmounts in the same commit', async () => {
    // Leaving the flow clears the session and navigates away in one click, so
    // the provider unmounts in that same commit. resetOnboarding cannot be used
    // for this: useSessionStorage's removeItem performs the storage removal
    // inside a setState updater, and React drops the update — and the removal
    // with it — when the owning subtree unmounts before the queue is processed.
    // Verified in a browser: skipping from scm-platform-features left the
    // session behind, so the next /onboarding visit silently resumed from it.
    sessionStorage.setItem(
      'onboarding',
      JSON.stringify({
        selectedRepository: RepositoryFixture({id: '42'}),
        selectedPlatform: platform,
      })
    );

    render(<ExitFlowHarness />);

    await userEvent.click(screen.getByRole('button', {name: 'Leave flow'}));

    expect(screen.getByText('left the flow')).toBeInTheDocument();
    expect(sessionStorage.getItem('onboarding')).toBeNull();
  });

  it('clears the feature selection when the platform changes', async () => {
    render(
      <OnboardingContextProvider
        initialValue={{
          selectedPlatform: platform,
          selectedFeatures: [ProductSolution.ERROR_MONITORING],
        }}
      >
        <StateConsumer />
      </OnboardingContextProvider>
    );
    expect(screen.getByText('features:1')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Clear platform'}));

    expect(screen.getByText('no-features')).toBeInTheDocument();
  });
});
