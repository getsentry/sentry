import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {
  renderEmbed,
  renderEmbedMarkdown,
} from 'sentry/views/seer/markdown/embeds/components/resourceEmbedTestUtils';

import {PullRequestDiff} from './pullRequestDiff';

const FILES_URL = '/organizations/org-slug/repos/pull-request-files/';
const PR = {
  repo: 'example-org/example-repo',
  number: 123,
  url: 'https://github.com/example-org/example-repo/pull/123',
};

function makeFile(overrides: Record<string, unknown> = {}) {
  return {
    path: 'src/app.ts',
    patch: '@@ -1,2 +1,3 @@\n keep\n-before\n+after\n+another',
    status: 'modified',
    previousPath: null,
    ...overrides,
  };
}

function mockFiles(files: Array<Record<string, unknown>>) {
  return MockApiClient.addMockResponse({
    url: FILES_URL,
    body: {files, headSha: 'abc123'},
  });
}

describe('pullRequestDiff embed', () => {
  it('renders the diff of every file in the pull request', async () => {
    const request = mockFiles([
      makeFile(),
      makeFile({path: 'src/new.ts', status: 'added', patch: '@@ -0,0 +1 @@\n+created'}),
    ]);

    renderEmbed({name: 'pullRequestDiff', data: PR});

    expect(await screen.findByText('after')).toBeInTheDocument();
    expect(screen.getByText('created')).toBeInTheDocument();
    expect(screen.getByText('src/app.ts')).toBeInTheDocument();
    expect(screen.getByText('src/new.ts')).toBeInTheDocument();
    expect(screen.getByText('2 files')).toBeInTheDocument();
    expect(screen.getByText('+3')).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'example-org/example-repo#123'})
    ).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'View Pull Request'})).toHaveAttribute(
      'href',
      PR.url
    );
    expect(request).toHaveBeenCalledWith(
      FILES_URL,
      expect.objectContaining({query: {repo: PR.repo, number: PR.number}})
    );
  });

  it('starts a large file collapsed and still opens the small ones after it', async () => {
    const largePatch = [
      '@@ -0,0 +1,401 @@',
      ...Array.from({length: 401}, (_, i) => `+large ${i}`),
    ].join('\n');
    mockFiles([
      makeFile({path: 'pnpm-lock.yaml', patch: largePatch}),
      makeFile({patch: '@@ -0,0 +1 @@\n+small'}),
    ]);

    renderEmbed({name: 'pullRequestDiff', data: PR});

    expect(await screen.findByText('small')).toBeInTheDocument();
    expect(screen.getByText('pnpm-lock.yaml')).toBeInTheDocument();
    expect(screen.queryByText('large 0')).not.toBeInTheDocument();
  });

  it('shows the lines of a deleted file', async () => {
    mockFiles([
      makeFile({path: 'src/old.ts', status: 'removed', patch: '@@ -1 +0,0 @@\n-gone'}),
    ]);

    renderEmbed({name: 'pullRequestDiff', data: PR});

    expect(await screen.findByText('gone')).toBeInTheDocument();
    expect(screen.getByText('src/old.ts')).toBeInTheDocument();
  });

  it('names files that come without a patch', async () => {
    mockFiles([
      makeFile({path: 'logo.png', patch: null}),
      makeFile({path: 'new.ts', patch: null, status: 'renamed', previousPath: 'old.ts'}),
    ]);

    renderEmbed({name: 'pullRequestDiff', data: PR});

    expect(await screen.findByText('logo.png')).toBeInTheDocument();
    expect(screen.getByText('No diff available')).toBeInTheDocument();
    expect(screen.getByText('Renamed from old.ts')).toBeInTheDocument();
  });

  it('shows the rest of a long file list on request', async () => {
    mockFiles(Array.from({length: 12}, (_, i) => makeFile({path: `file-${i}.ts`})));

    renderEmbed({name: 'pullRequestDiff', data: PR});

    expect(await screen.findByText('file-9.ts')).toBeInTheDocument();
    expect(screen.queryByText('file-10.ts')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Show 2 more files'}));

    expect(screen.getByText('file-11.ts')).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: /more file/})).not.toBeInTheDocument();
  });

  it.each([
    [404, /Check that example-org\/example-repo is connected/],
    [502, /Couldn't load the diff/],
  ])(
    'explains a %s and keeps the link to the pull request',
    async (statusCode, message) => {
      MockApiClient.addMockResponse({url: FILES_URL, statusCode, body: {detail: 'nope'}});

      renderEmbed({name: 'pullRequestDiff', data: PR});

      expect(await screen.findByText(message)).toBeInTheDocument();
      expect(screen.getByRole('link', {name: 'View Pull Request'})).toBeInTheDocument();
    }
  );

  it('copies as a link to the pull request', () => {
    expect(renderEmbedMarkdown(PullRequestDiff, 'pullRequestDiff', PR)).toBe(
      `[example-org/example-repo#123](${PR.url})`
    );
  });

  it('copies as the pull request name without a URL', () => {
    const {url: _, ...withoutUrl} = PR;
    const {container} = render(
      <PullRequestDiff name="pullRequestDiff" data={withoutUrl} level="markdown" />
    );

    expect(container).toHaveTextContent('example-org/example-repo#123');
  });
});
