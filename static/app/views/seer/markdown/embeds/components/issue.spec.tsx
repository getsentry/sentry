import * as Sentry from '@sentry/react';
import {GroupFixture} from 'sentry-fixture/group';

import {screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {ALL_ACCESS_PROJECTS} from 'sentry/components/pageFilters/constants';
import {preloadSeerEmbeds} from 'sentry/views/seer/markdown/embeds';

import {Issue} from './issue';
import {
  getEmbedLinkHref,
  renderEmbed,
  renderEmbedMarkdown,
} from './resourceEmbedTestUtils';

beforeAll(() => preloadSeerEmbeds());

describe('issue embed', () => {
  it('collapses the issue row behind the short id', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/',
      body: [GroupFixture({shortId: 'JAVASCRIPT-22SP'})],
    });
    MockApiClient.addMockResponse({url: '/organizations/org-slug/users/', body: []});

    renderEmbed({name: 'issue', data: {id: 'JAVASCRIPT-22SP'}});

    const toggle = screen.getByRole('button', {name: 'JAVASCRIPT-22SP'});
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    // The short id is the toggle; navigating out is the separate header link.
    expect(screen.getByRole('link', {name: 'View Issue'})).toHaveAttribute(
      'href',
      '/issues/JAVASCRIPT-22SP/'
    );

    await userEvent.click(toggle);

    expect(toggle).toHaveAttribute('aria-expanded', 'false');
  });

  it('serializes to a markdown link at the markdown level', () => {
    expect(renderEmbedMarkdown(Issue, 'issue', {id: 'JAVASCRIPT-22SP'})).toBe(
      `[JAVASCRIPT-22SP](${window.location.origin}/issues/JAVASCRIPT-22SP/)`
    );
  });

  it('copies as markdown labelled with the short id', () => {
    expect(
      renderEmbedMarkdown(Issue, 'issue', {id: '7716642857', shortId: 'JAVASCRIPT-22SP'})
    ).toBe(`[JAVASCRIPT-22SP](${window.location.origin}/issues/JAVASCRIPT-22SP/)`);
  });

  it('labels the link with the short id and points it at the short id', () => {
    const href = getEmbedLinkHref('issue', 'JAVASCRIPT-22SP', {
      id: '7716642857',
      shortId: 'JAVASCRIPT-22SP',
    });

    expect(href).toBe('/issues/JAVASCRIPT-22SP/');
  });

  it('falls back to the id when Seer has no short id', () => {
    renderEmbed({name: 'issue', data: {id: '7716642857'}, level: 'inline'});

    expect(screen.getByRole('link', {name: '7716642857'})).toHaveAttribute(
      'href',
      '/issues/7716642857/'
    );
  });

  it('reports and shows an error when Seer sends neither id', () => {
    const captureException = jest.spyOn(Sentry, 'captureException');
    const setContext = jest.spyOn(Sentry.Scope.prototype, 'setContext');

    // A misnamed id is the likeliest way to send neither, so the report has to
    // keep the keys that did arrive.
    renderEmbed({name: 'issue', data: {issueId: '7716642857'}});

    expect(
      screen.getByText(
        "You can't see this issue because Seer didn't say which one it meant."
      )
    ).toBeInTheDocument();
    expect(captureException).toHaveBeenCalledWith(
      expect.objectContaining({message: '[Issue] embed has neither an id nor a shortId'})
    );
    expect(setContext).toHaveBeenCalledWith('seer_embed', {received_keys: ['issueId']});
  });

  it('links by the short id when Seer has no group id', () => {
    renderEmbed({name: 'issue', data: {shortId: 'JAVASCRIPT-22SP'}, level: 'inline'});

    expect(screen.getByRole('link', {name: 'JAVASCRIPT-22SP'})).toHaveAttribute(
      'href',
      '/issues/JAVASCRIPT-22SP/'
    );
  });

  describe('block', () => {
    function mockIssuesRequest() {
      MockApiClient.addMockResponse({url: '/organizations/org-slug/users/', body: []});
      return MockApiClient.addMockResponse({
        url: '/organizations/org-slug/issues/',
        body: [GroupFixture({id: '7716642857', shortId: 'JAVASCRIPT-22SP'})],
      });
    }

    async function expectQuery(
      data: Record<string, unknown>,
      query: string
    ): Promise<void> {
      const issuesRequest = mockIssuesRequest();

      renderEmbed({name: 'issue', data});

      await waitFor(
        () =>
          expect(issuesRequest).toHaveBeenCalledWith(
            expect.anything(),
            expect.objectContaining({
              query: expect.objectContaining({query, project: ALL_ACCESS_PROJECTS}),
            })
          ),
        {timeout: 10_000}
      );
    }

    it('prefers the short id, which is what the issue filter resolves', async () => {
      await expectQuery(
        {id: '7716642857', shortId: 'JAVASCRIPT-22SP'},
        'issue:JAVASCRIPT-22SP'
      );
    });

    it('looks a bare numeric group id up with the issue.id filter', async () => {
      await expectQuery({id: '7716642857'}, 'issue.id:7716642857');
    });

    it('looks a bare short id up with the issue filter', async () => {
      await expectQuery({id: 'JAVASCRIPT-22SP'}, 'issue:JAVASCRIPT-22SP');
    });

    it('accepts a group id emitted as a bare number', async () => {
      await expectQuery({id: 7716642857}, 'issue.id:7716642857');
    });

    it('ignores a group id handed over as the short id', async () => {
      await expectQuery({id: '7716642857', shortId: '7716642857'}, 'issue.id:7716642857');
    });

    it('heads the card with the short id and links it to the issue its row shows', () => {
      mockIssuesRequest();

      // The group id disagrees with the short id, as when Seer made one up. The
      // row is looked up by the short id, so the link out has to use it too.
      renderEmbed({name: 'issue', data: {id: '1111111111', shortId: 'JAVASCRIPT-22SP'}});

      expect(screen.getByRole('button', {name: 'JAVASCRIPT-22SP'})).toBeInTheDocument();
      expect(screen.getByRole('link', {name: 'View Issue'})).toHaveAttribute(
        'href',
        '/issues/JAVASCRIPT-22SP/'
      );
    });
  });
});
