import {act, render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import type * as constants from 'sentry/constants';
import {ConfigStore} from 'sentry/stores/configStore';

import {FrontendVersionProvider, useFrontendVersion} from './frontendVersionContext';

let mockNodeEnv = 'production';
let mockDeployPreviewConfig: typeof constants.DEPLOY_PREVIEW_CONFIG;

jest.mock('sentry/constants', () => ({
  __esModule: true,
  get DEPLOY_PREVIEW_CONFIG() {
    return mockDeployPreviewConfig;
  },
  get NODE_ENV() {
    return mockNodeEnv;
  },
}));

function TestComponent() {
  const {state, deployedVersion, runningVersion} = useFrontendVersion();

  return (
    <div>
      <span data-test-id="state">{state}</span>
      <span data-test-id="deployed-version">{deployedVersion || 'null'}</span>
      <span data-test-id="running-version">{runningVersion || 'null'}</span>
    </div>
  );
}

const ONE_HOUR = 60 * 60 * 1000;

describe('FrontendVersionProvider', () => {
  beforeEach(() => {
    mockNodeEnv = 'production';
    mockDeployPreviewConfig = undefined;
    jest.useFakeTimers();
    MockApiClient.clearMockResponses();
    ConfigStore.set('sentryMode', 'SAAS');
  });

  afterEach(() => {
    jest.restoreAllMocks();
    jest.useRealTimers();
  });

  it('provides state="current" when server version matches current version', async () => {
    const commitSha = 'deadbeefcafebabe1234567890abcdef12345678';
    const releaseVersion = `frontend@${commitSha}`;

    MockApiClient.addMockResponse({
      url: '/internal/frontend-version/',
      body: {version: commitSha},
    });

    render(
      <FrontendVersionProvider releaseVersion={releaseVersion}>
        <TestComponent />
      </FrontendVersionProvider>
    );

    // Advance past the initial delay before version checking starts
    act(() => jest.advanceTimersByTime(ONE_HOUR));

    await waitFor(() => {
      expect(screen.getByTestId('state')).toHaveTextContent('current');
    });
    expect(screen.getByTestId('deployed-version')).toHaveTextContent(commitSha);
    expect(screen.getByTestId('running-version')).toHaveTextContent(commitSha);
  });

  it('provides state="stale" when server version differs from current version', async () => {
    const currentCommitSha = 'feedface123456789abcdef0fedcba9876543210';
    const serverVersion = 'beefdead987654321fedcba0123456789abcdef0';
    const releaseVersion = `frontend@${currentCommitSha}`;

    MockApiClient.addMockResponse({
      url: '/internal/frontend-version/',
      body: {version: serverVersion},
    });

    render(
      <FrontendVersionProvider releaseVersion={releaseVersion}>
        <TestComponent />
      </FrontendVersionProvider>
    );

    // Advance past the initial delay before version checking starts
    act(() => jest.advanceTimersByTime(ONE_HOUR));

    await waitFor(() => {
      expect(screen.getByTestId('state')).toHaveTextContent('stale');
    });
    expect(screen.getByTestId('deployed-version')).toHaveTextContent(serverVersion);
    expect(screen.getByTestId('running-version')).toHaveTextContent(currentCommitSha);
  });

  it('provides state="unknown" when server returns null version', async () => {
    const commitSha = 'c0ffee123456789abcdef0fedcba9876543210ab';
    const releaseVersion = `frontend@${commitSha}`;

    MockApiClient.addMockResponse({
      url: '/internal/frontend-version/',
      body: {version: null},
    });

    render(
      <FrontendVersionProvider releaseVersion={releaseVersion}>
        <TestComponent />
      </FrontendVersionProvider>
    );

    // Advance past the initial delay before version checking starts
    act(() => jest.advanceTimersByTime(ONE_HOUR));

    expect(await screen.findByTestId('state')).toHaveTextContent('unknown');
    expect(await screen.findByTestId('deployed-version')).toHaveTextContent('null');
    expect(await screen.findByTestId('running-version')).toHaveTextContent(commitSha);
  });

  it('provides state="disabled" when sentryMode is not SAAS', async () => {
    MockApiClient.addMockResponse({
      url: '/internal/frontend-version/',
      body: {version: 'server-version'},
    });

    // Mock ConfigStore to simulate non-SAAS environment
    ConfigStore.set('sentryMode', 'SELF_HOSTED');

    render(
      <FrontendVersionProvider releaseVersion="frontend@abc123">
        <TestComponent />
      </FrontendVersionProvider>
    );

    await act(() => jest.advanceTimersByTimeAsync(ONE_HOUR));
    expect(await screen.findByTestId('state')).toHaveTextContent('disabled');
    expect(await screen.findByTestId('deployed-version')).toHaveTextContent('null');
    expect(await screen.findByTestId('running-version')).toHaveTextContent('abc123');
  });

  it('provides state="disabled" when NODE_ENV is not production', async () => {
    mockNodeEnv = 'development';

    MockApiClient.addMockResponse({
      url: '/internal/frontend-version/',
      body: {version: 'server-version'},
    });

    render(
      <FrontendVersionProvider releaseVersion="frontend@abc123">
        <TestComponent />
      </FrontendVersionProvider>
    );

    await act(() => jest.advanceTimersByTimeAsync(ONE_HOUR));
    expect(await screen.findByTestId('state')).toHaveTextContent('disabled');
    expect(await screen.findByTestId('deployed-version')).toHaveTextContent('null');
    expect(await screen.findByTestId('running-version')).toHaveTextContent('abc123');
  });

  it('provides state="disabled" when DEPLOY_PREVIEW_CONFIG is defined', async () => {
    mockDeployPreviewConfig = {
      branch: 'test-branch',
      commitSha: 'abdc',
      githubOrg: 'getsentry',
      githubRepo: 'sentry',
    };

    MockApiClient.addMockResponse({
      url: '/internal/frontend-version/',
      body: {version: 'server-version'},
    });

    render(
      <FrontendVersionProvider releaseVersion="frontend@abc123">
        <TestComponent />
      </FrontendVersionProvider>
    );

    await act(() => jest.advanceTimersByTimeAsync(ONE_HOUR));
    expect(await screen.findByTestId('state')).toHaveTextContent('disabled');
    expect(await screen.findByTestId('deployed-version')).toHaveTextContent('null');
    expect(await screen.findByTestId('running-version')).toHaveTextContent('abc123');
  });
});
