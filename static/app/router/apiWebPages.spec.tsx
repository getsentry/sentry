import {matchRoutes} from 'react-router';

import * as constants from 'sentry/constants';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';

import {SENTRY_WEB_PAGES} from '../../packages/api/lib/api-client/web-page-templates';

import {buildRoutes} from './routes';

jest.mock('sentry/constants', () => {
  const originalModule = jest.requireActual('sentry/constants');
  return {
    __esModule: true,
    ...originalModule,
    get USING_CUSTOMER_DOMAIN() {
      return false;
    },
  };
});

const PARAMETER = /\{\w+\}|:\w+/g;

/**
 * `@sentry/api` publishes the paths of these pages, and clients such as the
 * Sentry CLI link to them. When this fails, update web-page-templates.ts, and
 * keep a redirect from the old path for the clients that are already released.
 */
describe('web pages in @sentry/api', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  it.each([false, true])(
    'have a route of their own, with customer domains %s',
    customerDomain => {
      jest
        .spyOn(constants, 'USING_CUSTOMER_DOMAIN', 'get')
        .mockReturnValue(customerDomain);
      const routes = buildRoutes();

      for (const [page, template] of Object.entries(SENTRY_WEB_PAGES)) {
        const path = customerDomain
          ? normalizeUrl(template, {forceCustomerDomain: true})
          : template;
        const matches = matchRoutes(routes, path.replaceAll(PARAMETER, '1')) ?? [];
        // Not a catch-all, or another page that takes the literal as a parameter.
        const route = matches
          .map(match => match.route.path ?? '')
          .join('')
          .replace('//', '/');
        expect({page, route: route.replaceAll(PARAMETER, '*')}).toEqual({
          page,
          route: path.replaceAll(PARAMETER, '*'),
        });
      }
    }
  );
});
