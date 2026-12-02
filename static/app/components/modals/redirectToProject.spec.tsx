import {act, cleanup, renderGlobalModal, screen} from 'sentry-test/reactTestingLibrary';

import {openModal} from '@sentry/scraps/modal';

import {hasProjectBeenRenamed} from 'sentry/api';
import {PROJECT_MOVED} from 'sentry/constants/apiErrorCodes';
import {translateSentryRoute} from 'sentry/router/translateSentryRoute';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';

import {RedirectToProjectModal} from './redirectToProject';

describe('RedirectToProjectModal', () => {
  describe('countdown', () => {
    beforeEach(() => {
      jest.useFakeTimers();
    });

    afterEach(async () => {
      try {
        cleanup();
        await act(() => jest.runOnlyPendingTimersAsync());
      } finally {
        jest.useRealTimers();
      }
    });

    it('assigns the updated project URL after five seconds', () => {
      renderGlobalModal({
        initialRouterConfig: {
          location: {
            pathname:
              '/organizations/old-slug/projects/old-slug/events/a%2Fb/?q=old-slug#old-slug',
          },
          route: '/',
          children: [
            translateSentryRoute({
              path: '/projects/',
              withOrgPath: true,
              children: [{path: ':projectId/events/:eventId/'}],
            }),
          ],
        },
      });

      act(() =>
        openModal(modalProps => (
          <RedirectToProjectModal {...modalProps} slug="new-slug" />
        ))
      );

      const destination =
        '/organizations/old-slug/projects/new-slug/events/a%2Fb/?q=old-slug#old-slug';
      expect(screen.getByRole('button', {name: 'Continue to new-slug'})).toHaveAttribute(
        'href',
        destination
      );

      act(() => jest.advanceTimersByTime(4999));
      expect(screen.getByText(/in 1 seconds/)).toBeInTheDocument();
      expect(testableWindowLocation.assign).not.toHaveBeenCalled();

      act(() => jest.advanceTimersByTime(1));
      expect(testableWindowLocation.assign).toHaveBeenCalledTimes(1);
      expect(testableWindowLocation.assign).toHaveBeenCalledWith(destination);
    });
  });

  it('keeps an encoded project subpath when the API reports a moved project', async () => {
    renderGlobalModal({
      initialRouterConfig: {
        location: {
          pathname: '/projects/old-slug/docs/foo%3Fbar/baz%23qux/?q=old-slug#install',
        },
        route: '/',
        children: [
          translateSentryRoute({
            path: 'projects/:projectId/',
            children: [{path: 'docs/*'}],
          }),
        ],
      },
    });

    act(() => {
      expect(
        hasProjectBeenRenamed({
          getResponseHeader: () => null,
          responseJSON: {detail: {code: PROJECT_MOVED, extra: {slug: 'new-slug'}}},
          responseText: '',
          status: 302,
          statusText: 'Found',
        })
      ).toBe(true);
    });

    expect(
      await screen.findByRole('button', {name: 'Continue to new-slug'})
    ).toHaveAttribute(
      'href',
      '/projects/new-slug/docs/foo%3Fbar/baz%23qux/?q=old-slug#install'
    );
  });
});
