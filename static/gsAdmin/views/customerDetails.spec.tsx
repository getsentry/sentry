import {ThemeProvider} from '@emotion/react';
import {ConfigFixture} from 'sentry-fixture/config';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ThemeFixture} from 'sentry-fixture/theme';
import {UserFixture} from 'sentry-fixture/user';

import {BillingConfigFixture} from 'getsentry-test/fixtures/billingConfig';
import {BillingHistoryFixture} from 'getsentry-test/fixtures/billingHistory';
import {ChargeFixture} from 'getsentry-test/fixtures/charge';
import {InvoiceFixture} from 'getsentry-test/fixtures/invoice';
import {MetricHistoryFixture} from 'getsentry-test/fixtures/metricHistory';
import {OwnerFixture} from 'getsentry-test/fixtures/owner';
import {PoliciesFixture} from 'getsentry-test/fixtures/policies';
import {ProjectFixture} from 'getsentry-test/fixtures/project';
import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {PlanTier} from 'getsentry-test/planTier';
import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  render,
  renderGlobalModal,
  renderHook,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {ConfigStore} from 'sentry/stores/configStore';
import {DataCategory} from 'sentry/types/core';
import type {Organization} from 'sentry/types/organization';

import {getFreeEventsKey} from 'admin/components/addGiftEventsAction';
import type {StatsGroup} from 'admin/components/customers/customerStats';
import {populateChartData, useSeries} from 'admin/components/customers/customerStats';
import {CustomerDetails} from 'admin/views/customerDetails';
import type {Subscription} from 'getsentry/types';
import {BillingType} from 'getsentry/types';

const theme = ThemeFixture();
type Overwrite<T, U> = Pick<T, Exclude<keyof T, keyof U>> & U;

type MockSubscription = Overwrite<
  Subscription,
  {
    isBillingAdmin?: boolean;
    pendingChanges?: boolean | Subscription['pendingChanges'];
    type?: BillingType;
  }
>;

interface Response {
  end: string;
  groups: StatsGroup[];
  intervals: Array<string | number>;
  start: string;
}

function Stats90DayFixture(): Response {
  return {
    start: '2021-04-21T00:00:00Z',
    end: '2021-07-20T22:18:00Z',
    intervals: [
      '2021-04-21T00:00:00Z',
      '2021-04-22T00:00:00Z',
      '2021-04-23T00:00:00Z',
      '2021-04-24T00:00:00Z',
      '2021-04-25T00:00:00Z',
      '2021-04-26T00:00:00Z',
      '2021-04-27T00:00:00Z',
      '2021-04-28T00:00:00Z',
      '2021-04-29T00:00:00Z',
      '2021-04-30T00:00:00Z',
      '2021-05-01T00:00:00Z',
      '2021-05-02T00:00:00Z',
      '2021-05-03T00:00:00Z',
      '2021-05-04T00:00:00Z',
      '2021-05-05T00:00:00Z',
      '2021-05-06T00:00:00Z',
      '2021-05-07T00:00:00Z',
      '2021-05-08T00:00:00Z',
      '2021-05-09T00:00:00Z',
      '2021-05-10T00:00:00Z',
      '2021-05-11T00:00:00Z',
      '2021-05-12T00:00:00Z',
      '2021-05-13T00:00:00Z',
      '2021-05-14T00:00:00Z',
      '2021-05-15T00:00:00Z',
      '2021-05-16T00:00:00Z',
      '2021-05-17T00:00:00Z',
      '2021-05-18T00:00:00Z',
      '2021-05-19T00:00:00Z',
      '2021-05-20T00:00:00Z',
      '2021-05-21T00:00:00Z',
      '2021-05-22T00:00:00Z',
      '2021-05-23T00:00:00Z',
      '2021-05-24T00:00:00Z',
      '2021-05-25T00:00:00Z',
      '2021-05-26T00:00:00Z',
      '2021-05-27T00:00:00Z',
      '2021-05-28T00:00:00Z',
      '2021-05-29T00:00:00Z',
      '2021-05-30T00:00:00Z',
      '2021-05-31T00:00:00Z',
      '2021-06-01T00:00:00Z',
      '2021-06-02T00:00:00Z',
      '2021-06-03T00:00:00Z',
      '2021-06-04T00:00:00Z',
      '2021-06-05T00:00:00Z',
      '2021-06-06T00:00:00Z',
      '2021-06-07T00:00:00Z',
      '2021-06-08T00:00:00Z',
      '2021-06-09T00:00:00Z',
      '2021-06-10T00:00:00Z',
      '2021-06-11T00:00:00Z',
      '2021-06-12T00:00:00Z',
      '2021-06-13T00:00:00Z',
      '2021-06-14T00:00:00Z',
      '2021-06-15T00:00:00Z',
      '2021-06-16T00:00:00Z',
      '2021-06-17T00:00:00Z',
      '2021-06-18T00:00:00Z',
      '2021-06-19T00:00:00Z',
      '2021-06-20T00:00:00Z',
      '2021-06-21T00:00:00Z',
      '2021-06-22T00:00:00Z',
      '2021-06-23T00:00:00Z',
      '2021-06-24T00:00:00Z',
      '2021-06-25T00:00:00Z',
      '2021-06-26T00:00:00Z',
      '2021-06-27T00:00:00Z',
      '2021-06-28T00:00:00Z',
      '2021-06-29T00:00:00Z',
      '2021-06-30T00:00:00Z',
      '2021-07-01T00:00:00Z',
      '2021-07-02T00:00:00Z',
      '2021-07-03T00:00:00Z',
      '2021-07-04T00:00:00Z',
      '2021-07-05T00:00:00Z',
      '2021-07-06T00:00:00Z',
      '2021-07-07T00:00:00Z',
      '2021-07-08T00:00:00Z',
      '2021-07-09T00:00:00Z',
      '2021-07-10T00:00:00Z',
      '2021-07-11T00:00:00Z',
      '2021-07-12T00:00:00Z',
      '2021-07-13T00:00:00Z',
      '2021-07-14T00:00:00Z',
      '2021-07-15T00:00:00Z',
      '2021-07-16T00:00:00Z',
      '2021-07-17T00:00:00Z',
      '2021-07-18T00:00:00Z',
      '2021-07-19T00:00:00Z',
      '2021-07-20T00:00:00Z',
    ],
    groups: [
      {
        by: {outcome: 'invalid', reason: 'browser-extensions'},
        totals: {'sum(quantity)': 2300000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 300000, 300000, 300000, 300000, 300000, 300000, 300000, 200000, 0,
          ],
        },
      },
      {
        by: {reason: 'cors', outcome: 'invalid'},
        totals: {'sum(quantity)': 2300000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 200000, 300000, 300000, 300000, 300000, 300000, 300000, 300000, 0,
          ],
        },
      },
      {
        by: {reason: 'grace_period', outcome: 'invalid'},
        totals: {'sum(quantity)': 2200000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 200000, 300000, 300000, 300000, 300000, 300000, 300000, 200000, 0,
          ],
        },
      },
      {
        by: {reason: 'usage_exceeded', outcome: 'invalid'},
        totals: {'sum(quantity)': 2200000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 200000, 300000, 300000, 300000, 300000, 300000, 300000, 200000, 0,
          ],
        },
      },
      {
        by: {reason: 'web-crawlers', outcome: 'invalid'},
        totals: {'sum(quantity)': 2300000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 300000, 300000, 300000, 300000, 300000, 300000, 300000, 200000, 0,
          ],
        },
      },
      {
        by: {outcome: 'rate_limited', reason: 'none'},
        totals: {'sum(quantity)': 18000000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 1900000, 2400000, 2400000, 2400000, 2400000, 2400000, 2400000,
            1700000, 0,
          ],
        },
      },
      {
        by: {reason: 'error-message', outcome: 'invalid'},
        totals: {'sum(quantity)': 2200000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 200000, 300000, 300000, 300000, 300000, 300000, 300000, 200000, 0,
          ],
        },
      },
      {
        by: {reason: 'legacy-browsers', outcome: 'invalid'},
        totals: {'sum(quantity)': 2300000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 300000, 300000, 300000, 300000, 300000, 300000, 300000, 200000, 0,
          ],
        },
      },
      {
        by: {reason: 'localhost', outcome: 'invalid'},
        totals: {'sum(quantity)': 2200000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 200000, 300000, 300000, 300000, 300000, 300000, 300000, 200000, 0,
          ],
        },
      },
      {
        by: {outcome: 'filtered', reason: 'none'},
        totals: {'sum(quantity)': 18000000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 1900000, 2400000, 2400000, 2400000, 2400000, 2400000, 2400000,
            1700000, 0,
          ],
        },
      },
      {
        by: {reason: 'none', outcome: 'accepted'},
        totals: {'sum(quantity)': 18000000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 1900000, 2400000, 2400000, 2400000, 2400000, 2400000, 2400000,
            1700000, 0,
          ],
        },
      },
    ],
  };
}

function StatsBillingPeriodFixture(): Response {
  return {
    start: '2021-06-29T00:00:00Z',
    end: '2021-07-20T20:12:00Z',
    intervals: [
      '2021-06-29T00:00:00Z',
      '2021-06-30T00:00:00Z',
      '2021-07-01T00:00:00Z',
      '2021-07-02T00:00:00Z',
      '2021-07-03T00:00:00Z',
      '2021-07-04T00:00:00Z',
      '2021-07-05T00:00:00Z',
      '2021-07-06T00:00:00Z',
      '2021-07-07T00:00:00Z',
      '2021-07-08T00:00:00Z',
      '2021-07-09T00:00:00Z',
      '2021-07-10T00:00:00Z',
      '2021-07-11T00:00:00Z',
      '2021-07-12T00:00:00Z',
      '2021-07-13T00:00:00Z',
      '2021-07-14T00:00:00Z',
      '2021-07-15T00:00:00Z',
      '2021-07-16T00:00:00Z',
      '2021-07-17T00:00:00Z',
      '2021-07-18T00:00:00Z',
      '2021-07-19T00:00:00Z',
      '2021-07-20T00:00:00Z',
    ],
    groups: [
      {
        by: {outcome: 'filtered', reason: 'none'},
        totals: {'sum(quantity)': 4000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 500, 500, 500, 500, 500, 500, 500, 500,
            0,
          ],
        },
      },
      {
        by: {outcome: 'filtered', reason: 'browser-extensions'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {outcome: 'filtered', reason: 'Sampled:3'},
        totals: {'sum(quantity)': 3558},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 3558, 0,
          ],
        },
      },
      {
        by: {outcome: 'filtered', reason: 'Sampled:4'},
        totals: {'sum(quantity)': 1404},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1404, 0,
          ],
        },
      },
      {
        by: {outcome: 'rate_limited', reason: 'grace_period'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {outcome: 'rate_limited', reason: 'browser-extensions'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {outcome: 'invalid', reason: 'legacy-browsers'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {reason: 'error-message', outcome: 'invalid'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {outcome: 'invalid', reason: 'cors'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {reason: 'project_abuse_limit', outcome: 'rate_limited'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {reason: 'localhost', outcome: 'invalid'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {outcome: 'accepted', reason: 'none'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {outcome: 'rate_limited', reason: 'usage_exceeded'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
      {
        by: {reason: 'web-crawlers', outcome: 'invalid'},
        totals: {'sum(quantity)': 8000},
        series: {
          'sum(quantity)': [
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1000, 1000, 1000, 1000, 1000, 1000,
            1000, 1000, 0,
          ],
        },
      },
    ],
  };
}

function setUpMocks(
  organization: Organization,
  subscription?: Partial<MockSubscription>
) {
  MockApiClient.addMockResponse({
    url: `/_admin/customers/${organization.slug}/pauses/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/`,
    body: organization,
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/`,
    body: {
      organization,
      ...SubscriptionFixture({organization, plan: 'am1_f'}),
      ...subscription,
    },
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/billing-config/`,
    body: BillingConfigFixture(PlanTier.ALL),
    match: [MockApiClient.matchQuery({tier: 'all'})],
  });
  MockApiClient.addMockResponse({
    url: `/_admin/customers/${organization.slug}/stripe-environment/`,
    body: {environment: 'live'},
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/billing-config/?tier=am1`,
    body: BillingConfigFixture(PlanTier.AM1),
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/billing-config/?tier=am2`,
    body: BillingConfigFixture(PlanTier.AM2),
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/billing-config/?tier=am3`,
    body: BillingConfigFixture(PlanTier.AM3),
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/stats_v2/`,
    body: StatsBillingPeriodFixture(),
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/stats_v2/?start=1619037805.962&end=1626813805.962`,
    body: Stats90DayFixture(),
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/members/`,
    body: [OwnerFixture()],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/projects/`,
    body: [{...ProjectFixture({}), stats: []}],
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/history/`,
    body: [BillingHistoryFixture()],
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/policies/`,
    body: PoliciesFixture(),
  });
  MockApiClient.addMockResponse({
    url: `/_admin/customers/${organization.slug}/contracts/`,
    body: [],
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/invoices/`,
    body: [InvoiceFixture()],
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/charges/`,
    body: [ChargeFixture({})],
  });
  MockApiClient.addMockResponse({
    url: `/organizations/${organization.slug}/`,
    body: organization,
  });
  MockApiClient.addMockResponse({
    url: `/customers/${organization.slug}/integrations/`,
    body: [],
  });
  MockApiClient.addMockResponse({url: `/audit-logs/`, body: {rows: [], filters: {}}});
}

async function openCustomerActions() {
  await screen.findByRole('heading', {name: 'Customers'});
  await userEvent.click(screen.getAllByRole('button', {name: 'Customers Actions'})[0]!);
}

describe('Customer Details', () => {
  const {organization} = initializeOrg();

  const mockUser = UserFixture({permissions: new Set()});
  ConfigStore.loadInitialData(ConfigFixture({user: mockUser}));

  beforeEach(() => {
    ConfigStore.set('user', mockUser);
    MockApiClient.addMockResponse({
      url: `/_admin/customers/${organization.slug}/pauses/`,
      body: [],
    });
  });

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('populates chart data', () => {
    setUpMocks(organization);

    const data = StatsBillingPeriodFixture();

    const {result: chartData} = renderHook(
      () => {
        const series = useSeries();
        return populateChartData(data.intervals, data.groups, series);
      },
      {
        wrapper: ({children}) => {
          return <ThemeProvider theme={theme}>{children}</ThemeProvider>;
        },
      }
    );

    expect(chartData.current).toEqual([
      {
        seriesName: 'Accepted',
        data: [
          {name: '2021-06-29T00:00:00Z', value: 0},
          {name: '2021-06-30T00:00:00Z', value: 0},
          {name: '2021-07-01T00:00:00Z', value: 0},
          {name: '2021-07-02T00:00:00Z', value: 0},
          {name: '2021-07-03T00:00:00Z', value: 0},
          {name: '2021-07-04T00:00:00Z', value: 0},
          {name: '2021-07-05T00:00:00Z', value: 0},
          {name: '2021-07-06T00:00:00Z', value: 0},
          {name: '2021-07-07T00:00:00Z', value: 0},
          {name: '2021-07-08T00:00:00Z', value: 0},
          {name: '2021-07-09T00:00:00Z', value: 0},
          {name: '2021-07-10T00:00:00Z', value: 0},
          {name: '2021-07-11T00:00:00Z', value: 0},
          {name: '2021-07-12T00:00:00Z', value: 1000},
          {name: '2021-07-13T00:00:00Z', value: 1000},
          {name: '2021-07-14T00:00:00Z', value: 1000},
          {name: '2021-07-15T00:00:00Z', value: 1000},
          {name: '2021-07-16T00:00:00Z', value: 1000},
          {name: '2021-07-17T00:00:00Z', value: 1000},
          {name: '2021-07-18T00:00:00Z', value: 1000},
          {name: '2021-07-19T00:00:00Z', value: 1000},
          {name: '2021-07-20T00:00:00Z', value: 0},
        ],
        color: theme.tokens.graphics.accent.vibrant,
      },
      {
        seriesName: 'Filtered (Server)',
        data: [
          {name: '2021-06-29T00:00:00Z', value: 0},
          {name: '2021-06-30T00:00:00Z', value: 0},
          {name: '2021-07-01T00:00:00Z', value: 0},
          {name: '2021-07-02T00:00:00Z', value: 0},
          {name: '2021-07-03T00:00:00Z', value: 0},
          {name: '2021-07-04T00:00:00Z', value: 0},
          {name: '2021-07-05T00:00:00Z', value: 0},
          {name: '2021-07-06T00:00:00Z', value: 0},
          {name: '2021-07-07T00:00:00Z', value: 0},
          {name: '2021-07-08T00:00:00Z', value: 0},
          {name: '2021-07-09T00:00:00Z', value: 0},
          {name: '2021-07-10T00:00:00Z', value: 0},
          {name: '2021-07-11T00:00:00Z', value: 0},
          {name: '2021-07-12T00:00:00Z', value: 1500},
          {name: '2021-07-13T00:00:00Z', value: 1500},
          {name: '2021-07-14T00:00:00Z', value: 1500},
          {name: '2021-07-15T00:00:00Z', value: 1500},
          {name: '2021-07-16T00:00:00Z', value: 1500},
          {name: '2021-07-17T00:00:00Z', value: 1500},
          {name: '2021-07-18T00:00:00Z', value: 1500},
          {name: '2021-07-19T00:00:00Z', value: 6462},
          {name: '2021-07-20T00:00:00Z', value: 0},
        ],
        subSeries: [
          {
            seriesName: 'None',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 500},
              {name: '2021-07-13T00:00:00Z', value: 500},
              {name: '2021-07-14T00:00:00Z', value: 500},
              {name: '2021-07-15T00:00:00Z', value: 500},
              {name: '2021-07-16T00:00:00Z', value: 500},
              {name: '2021-07-17T00:00:00Z', value: 500},
              {name: '2021-07-18T00:00:00Z', value: 500},
              {name: '2021-07-19T00:00:00Z', value: 500},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
          {
            seriesName: 'Browser Extensions',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 1000},
              {name: '2021-07-13T00:00:00Z', value: 1000},
              {name: '2021-07-14T00:00:00Z', value: 1000},
              {name: '2021-07-15T00:00:00Z', value: 1000},
              {name: '2021-07-16T00:00:00Z', value: 1000},
              {name: '2021-07-17T00:00:00Z', value: 1000},
              {name: '2021-07-18T00:00:00Z', value: 1000},
              {name: '2021-07-19T00:00:00Z', value: 1000},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
          {
            seriesName: 'Dynamic Sampling',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 0},
              {name: '2021-07-13T00:00:00Z', value: 0},
              {name: '2021-07-14T00:00:00Z', value: 0},
              {name: '2021-07-15T00:00:00Z', value: 0},
              {name: '2021-07-16T00:00:00Z', value: 0},
              {name: '2021-07-17T00:00:00Z', value: 0},
              {name: '2021-07-18T00:00:00Z', value: 0},
              {name: '2021-07-19T00:00:00Z', value: 4962},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
        ],
        color: theme.tokens.graphics.accent.moderate,
      },
      {
        seriesName: 'Over Quota',
        data: [
          {name: '2021-06-29T00:00:00Z', value: 0},
          {name: '2021-06-30T00:00:00Z', value: 0},
          {name: '2021-07-01T00:00:00Z', value: 0},
          {name: '2021-07-02T00:00:00Z', value: 0},
          {name: '2021-07-03T00:00:00Z', value: 0},
          {name: '2021-07-04T00:00:00Z', value: 0},
          {name: '2021-07-05T00:00:00Z', value: 0},
          {name: '2021-07-06T00:00:00Z', value: 0},
          {name: '2021-07-07T00:00:00Z', value: 0},
          {name: '2021-07-08T00:00:00Z', value: 0},
          {name: '2021-07-09T00:00:00Z', value: 0},
          {name: '2021-07-10T00:00:00Z', value: 0},
          {name: '2021-07-11T00:00:00Z', value: 0},
          {name: '2021-07-12T00:00:00Z', value: 2000},
          {name: '2021-07-13T00:00:00Z', value: 2000},
          {name: '2021-07-14T00:00:00Z', value: 2000},
          {name: '2021-07-15T00:00:00Z', value: 2000},
          {name: '2021-07-16T00:00:00Z', value: 2000},
          {name: '2021-07-17T00:00:00Z', value: 2000},
          {name: '2021-07-18T00:00:00Z', value: 2000},
          {name: '2021-07-19T00:00:00Z', value: 2000},
          {name: '2021-07-20T00:00:00Z', value: 0},
        ],
        color: theme.tokens.graphics.promotion.moderate,
      },
      {
        seriesName: 'Discarded (Client)',
        data: [],
        color: theme.tokens.graphics.warning.vibrant,
      },
      {
        seriesName: 'Dropped (Server)',
        data: [
          {name: '2021-06-29T00:00:00Z', value: 0},
          {name: '2021-06-30T00:00:00Z', value: 0},
          {name: '2021-07-01T00:00:00Z', value: 0},
          {name: '2021-07-02T00:00:00Z', value: 0},
          {name: '2021-07-03T00:00:00Z', value: 0},
          {name: '2021-07-04T00:00:00Z', value: 0},
          {name: '2021-07-05T00:00:00Z', value: 0},
          {name: '2021-07-06T00:00:00Z', value: 0},
          {name: '2021-07-07T00:00:00Z', value: 0},
          {name: '2021-07-08T00:00:00Z', value: 0},
          {name: '2021-07-09T00:00:00Z', value: 0},
          {name: '2021-07-10T00:00:00Z', value: 0},
          {name: '2021-07-11T00:00:00Z', value: 0},
          {name: '2021-07-12T00:00:00Z', value: 7000},
          {name: '2021-07-13T00:00:00Z', value: 7000},
          {name: '2021-07-14T00:00:00Z', value: 7000},
          {name: '2021-07-15T00:00:00Z', value: 7000},
          {name: '2021-07-16T00:00:00Z', value: 7000},
          {name: '2021-07-17T00:00:00Z', value: 7000},
          {name: '2021-07-18T00:00:00Z', value: 7000},
          {name: '2021-07-19T00:00:00Z', value: 7000},
          {name: '2021-07-20T00:00:00Z', value: 0},
        ],
        subSeries: [
          {
            seriesName: 'Browser Extensions',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 1000},
              {name: '2021-07-13T00:00:00Z', value: 1000},
              {name: '2021-07-14T00:00:00Z', value: 1000},
              {name: '2021-07-15T00:00:00Z', value: 1000},
              {name: '2021-07-16T00:00:00Z', value: 1000},
              {name: '2021-07-17T00:00:00Z', value: 1000},
              {name: '2021-07-18T00:00:00Z', value: 1000},
              {name: '2021-07-19T00:00:00Z', value: 1000},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
          {
            seriesName: 'Legacy Browsers',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 1000},
              {name: '2021-07-13T00:00:00Z', value: 1000},
              {name: '2021-07-14T00:00:00Z', value: 1000},
              {name: '2021-07-15T00:00:00Z', value: 1000},
              {name: '2021-07-16T00:00:00Z', value: 1000},
              {name: '2021-07-17T00:00:00Z', value: 1000},
              {name: '2021-07-18T00:00:00Z', value: 1000},
              {name: '2021-07-19T00:00:00Z', value: 1000},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
          {
            seriesName: 'Error Message',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 1000},
              {name: '2021-07-13T00:00:00Z', value: 1000},
              {name: '2021-07-14T00:00:00Z', value: 1000},
              {name: '2021-07-15T00:00:00Z', value: 1000},
              {name: '2021-07-16T00:00:00Z', value: 1000},
              {name: '2021-07-17T00:00:00Z', value: 1000},
              {name: '2021-07-18T00:00:00Z', value: 1000},
              {name: '2021-07-19T00:00:00Z', value: 1000},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
          {
            seriesName: 'Cors',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 1000},
              {name: '2021-07-13T00:00:00Z', value: 1000},
              {name: '2021-07-14T00:00:00Z', value: 1000},
              {name: '2021-07-15T00:00:00Z', value: 1000},
              {name: '2021-07-16T00:00:00Z', value: 1000},
              {name: '2021-07-17T00:00:00Z', value: 1000},
              {name: '2021-07-18T00:00:00Z', value: 1000},
              {name: '2021-07-19T00:00:00Z', value: 1000},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
          {
            seriesName: 'Project Abuse Limit',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 1000},
              {name: '2021-07-13T00:00:00Z', value: 1000},
              {name: '2021-07-14T00:00:00Z', value: 1000},
              {name: '2021-07-15T00:00:00Z', value: 1000},
              {name: '2021-07-16T00:00:00Z', value: 1000},
              {name: '2021-07-17T00:00:00Z', value: 1000},
              {name: '2021-07-18T00:00:00Z', value: 1000},
              {name: '2021-07-19T00:00:00Z', value: 1000},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
          {
            seriesName: 'Localhost',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 1000},
              {name: '2021-07-13T00:00:00Z', value: 1000},
              {name: '2021-07-14T00:00:00Z', value: 1000},
              {name: '2021-07-15T00:00:00Z', value: 1000},
              {name: '2021-07-16T00:00:00Z', value: 1000},
              {name: '2021-07-17T00:00:00Z', value: 1000},
              {name: '2021-07-18T00:00:00Z', value: 1000},
              {name: '2021-07-19T00:00:00Z', value: 1000},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
          {
            seriesName: 'Web Crawlers',
            data: [
              {name: '2021-06-29T00:00:00Z', value: 0},
              {name: '2021-06-30T00:00:00Z', value: 0},
              {name: '2021-07-01T00:00:00Z', value: 0},
              {name: '2021-07-02T00:00:00Z', value: 0},
              {name: '2021-07-03T00:00:00Z', value: 0},
              {name: '2021-07-04T00:00:00Z', value: 0},
              {name: '2021-07-05T00:00:00Z', value: 0},
              {name: '2021-07-06T00:00:00Z', value: 0},
              {name: '2021-07-07T00:00:00Z', value: 0},
              {name: '2021-07-08T00:00:00Z', value: 0},
              {name: '2021-07-09T00:00:00Z', value: 0},
              {name: '2021-07-10T00:00:00Z', value: 0},
              {name: '2021-07-11T00:00:00Z', value: 0},
              {name: '2021-07-12T00:00:00Z', value: 1000},
              {name: '2021-07-13T00:00:00Z', value: 1000},
              {name: '2021-07-14T00:00:00Z', value: 1000},
              {name: '2021-07-15T00:00:00Z', value: 1000},
              {name: '2021-07-16T00:00:00Z', value: 1000},
              {name: '2021-07-17T00:00:00Z', value: 1000},
              {name: '2021-07-18T00:00:00Z', value: 1000},
              {name: '2021-07-19T00:00:00Z', value: 1000},
              {name: '2021-07-20T00:00:00Z', value: 0},
            ],
          },
        ],
        color: theme.tokens.graphics.danger.vibrant,
      },
    ]);
  });

  it('renders correct dropdown options', async () => {
    setUpMocks(organization);
    render(<CustomerDetails />, {
      initialRouterConfig: {
        location: {pathname: `/customers/${organization.slug}`},
        route: '/customers/:orgId',
      },
      organization,
    });

    expect(await screen.findByText('Legacy Billing')).toBeInTheDocument();
    expect(
      within(screen.getByRole('banner')).queryByText('Billing Platform')
    ).not.toBeInTheDocument();

    await openCustomerActions();

    expect(screen.getByRole('option', {name: /Start Trial/})).toBeInTheDocument();
    expect(
      screen.getByRole('option', {name: /Convert to Sponsored/})
    ).toBeInTheDocument();
    expect(screen.getByRole('option', {name: /Gift errors/})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: /Gift transactions/})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: /Gift attachments/})).toBeInTheDocument();
    expect(
      screen.queryByRole('option', {name: /Gift to reserved budget/})
    ).not.toBeInTheDocument();
    expect(screen.queryByText('Clear Pending Changes')).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: /Allow Trial/})).not.toBeInTheDocument();
    expect(screen.getByTestId('endTrialEarly')).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByRole('option', {name: /Change Plan/})).toBeInTheDocument();
    expect(
      screen.getByRole('option', {name: /Start Enterprise Trial/})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('option', {name: /Change Google Domain/})
    ).toBeInTheDocument();
    expect(screen.getByRole('option', {name: /Suspend Account/})).toBeInTheDocument();
    expect(
      screen.getByRole('option', {name: /Generate Spike Projections/})
    ).toBeInTheDocument();
  });

  it('shows limited events help text for free plan enterprise trial', async () => {
    setUpMocks(organization, {plan: 'am1_f', isFree: true});

    render(<CustomerDetails />, {
      initialRouterConfig: {
        location: {pathname: `/customers/${organization.slug}`},
        route: '/customers/:orgId',
      },
      organization,
    });

    await openCustomerActions();

    expect(
      screen.getByRole('option', {name: /Start Enterprise Trial/})
    ).toBeInTheDocument();
    expect(screen.getByText(/capped event limits/)).toBeInTheDocument();
  });

  it('hides Start Enterprise Trial for paid plans', async () => {
    setUpMocks(organization, {plan: 'am3_business', isFree: false});

    render(<CustomerDetails />, {
      initialRouterConfig: {
        location: {pathname: `/customers/${organization.slug}`},
        route: '/customers/:orgId',
      },
      organization,
    });

    await openCustomerActions();

    expect(
      screen.queryByRole('option', {name: /Start Enterprise Trial/})
    ).not.toBeInTheDocument();
  });

  // Tests run at 2017-10-17T02:41:20Z (resetMockDate in tests/js/setup.ts).
  describe('billing platform trials', () => {
    function renderTrialOrg(trialEnd: string, overrides: Partial<MockSubscription> = {}) {
      setUpMocks(organization, {
        plan: 'am1_f',
        isFree: true,
        trialPlan: 'am1_t',
        trialEnd,
        hasMigratedToBillingPlatform: true,
        ...overrides,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });
    }

    async function expectDisabledReason(key: string, name: string, reason: string) {
      expect(screen.getByTestId(key)).toHaveAttribute('aria-disabled', 'true');
      await userEvent.hover(within(screen.getByTestId(key)).getByText(name));
      expect(await screen.findByText(reason)).toBeInTheDocument();
    }

    it('explains that ending a platform trial early takes effect at 00:00 UTC', async () => {
      renderTrialOrg('2017-10-20T00:00:00Z');

      await openCustomerActions();

      expect(screen.getByTestId('endTrialEarly')).not.toHaveAttribute(
        'aria-disabled',
        'true'
      );
      expect(
        screen.getByText(
          'End the current trial at the next 00:00 UTC. Billing platform trials cannot end sooner.'
        )
      ).toBeInTheDocument();
      await expectDisabledReason(
        'startEnterpriseTrial',
        'Start Enterprise Trial',
        'Another trial runs until Oct 20, 2017 00:00 UTC, in 2 days 21 hours 19 minutes. End it early, then start the enterprise trial after the next 00:00 UTC.'
      );
    });

    it('disables ending a platform trial that already stops tonight', async () => {
      renderTrialOrg('2017-10-18T00:00:00Z');

      await openCustomerActions();

      await expectDisabledReason(
        'endTrialEarly',
        'End Trial Tomorrow',
        'This trial already stops at Oct 18, 2017 00:00 UTC, in 21 hours 19 minutes.'
      );
      await expectDisabledReason(
        'startEnterpriseTrial',
        'Start Enterprise Trial',
        'Available once the current trial stops at Oct 18, 2017 00:00 UTC, in 21 hours 19 minutes.'
      );
    });

    it('asks for a reload when the platform trial stopped after the page loaded', async () => {
      renderTrialOrg('2017-10-17T00:00:00Z');

      await openCustomerActions();

      await expectDisabledReason(
        'endTrialEarly',
        'End Trial Tomorrow',
        'This trial stopped at Oct 17, 2017 00:00 UTC. Reload the page.'
      );
      await expectDisabledReason(
        'startEnterpriseTrial',
        'Start Enterprise Trial',
        'The current trial stopped at Oct 17, 2017 00:00 UTC. Reload the page to start the enterprise trial.'
      );
    });

    it('lets staff end a platform trial whose last day is tomorrow', async () => {
      renderTrialOrg('2017-10-19T00:00:00Z');

      await openCustomerActions();

      expect(screen.getByTestId('endTrialEarly')).not.toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('says a platform enterprise trial is already an enterprise trial', async () => {
      renderTrialOrg('2017-10-20T00:00:00Z', {isEnterpriseTrial: true});

      await openCustomerActions();

      await expectDisabledReason(
        'startEnterpriseTrial',
        'Start Enterprise Trial',
        'Already on an enterprise trial.'
      );
    });

    it('names the third party before the running platform trial', async () => {
      renderTrialOrg('2017-10-20T00:00:00Z', {isPartner: true});

      await openCustomerActions();

      await expectDisabledReason(
        'startEnterpriseTrial',
        'Start Enterprise Trial',
        'This account is managed by a third-party.'
      );
    });

    it('keeps legacy trials ending immediately', async () => {
      renderTrialOrg('2017-10-20T02:41:20Z', {hasMigratedToBillingPlatform: false});

      await openCustomerActions();

      expect(screen.getByText('End the current trial immediately.')).toBeInTheDocument();
      expect(screen.getByTestId('startEnterpriseTrial')).not.toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });
  });

  describe('clear pending changes', () => {
    const pendingChangesOrg = OrganizationFixture();

    it('renders in the dropdown when there are pending changes', async () => {
      setUpMocks(pendingChangesOrg, {pendingChanges: true});

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${pendingChangesOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: pendingChangesOrg,
      });

      await openCustomerActions();

      expect(screen.getByText('Clear Pending Changes')).toBeInTheDocument();
    });
  });

  describe('clear pending pay-as-you-go', () => {
    const pendingPaygOrg = OrganizationFixture();

    it('renders disabled without billing.admin permissions', async () => {
      ConfigStore.set('user', mockUser);
      setUpMocks(pendingPaygOrg, {pendingChanges: true});

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${pendingPaygOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: pendingPaygOrg,
      });

      await openCustomerActions();

      expect(screen.getByTestId('clearPendingPayg')).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });

    it('clears pending pay-as-you-go', async () => {
      ConfigStore.set('user', UserFixture({permissions: new Set(['billing.admin'])}));
      setUpMocks(pendingPaygOrg, {pendingChanges: true});

      const updateMock = MockApiClient.addMockResponse({
        url: `/customers/${pendingPaygOrg.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${pendingPaygOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: pendingPaygOrg,
      });

      await openCustomerActions();

      await userEvent.click(screen.getByText('Clear Pending Pay-as-you-go'));

      renderGlobalModal();
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() => {
        expect(updateMock).toHaveBeenCalledWith(
          `/customers/${pendingPaygOrg.slug}/`,
          expect.objectContaining({method: 'PUT', data: {clearPendingPayg: true}})
        );
      });
    });
  });

  describe('allow trial', () => {
    const cannotTrialOrg = OrganizationFixture({slug: 'cannot-trial-org'});

    it('allows an org to trial', async () => {
      const trialMock = MockApiClient.addMockResponse({
        url: `/customers/${cannotTrialOrg.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      setUpMocks(cannotTrialOrg, {canTrial: false, trialPlan: null});

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${cannotTrialOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: cannotTrialOrg,
      });

      await openCustomerActions();

      renderGlobalModal();

      await userEvent.click(screen.getByRole('option', {name: /Allow Trial/}));

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() => {
        expect(trialMock).toHaveBeenCalledWith(
          `/customers/${cannotTrialOrg.slug}/`,
          expect.objectContaining({method: 'PUT', data: {canTrial: true}})
        );
      });
    });
  });

  describe('terminate contract', () => {
    const terminateOrg = OrganizationFixture();

    it('renders dropdown disabled without billing.admin permissions', async () => {
      ConfigStore.set('user', mockUser);

      setUpMocks(terminateOrg, {
        billingInterval: 'annual',
        canCancel: true,
        isBillingAdmin: false,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${terminateOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: terminateOrg,
      });

      await openCustomerActions();

      expect(screen.getByTestId('terminateContract')).toHaveAttribute(
        'aria-disabled',
        'true'
      );

      await userEvent.hover(
        within(screen.getByTestId('terminateContract')).getByText('Terminate Contract')
      );

      expect(
        await screen.findByText('Requires billing admin permissions.')
      ).toBeInTheDocument();
    });

    it("terminates an organization's contract", async () => {
      const mockBillingAdminUser = UserFixture({permissions: new Set(['billing.admin'])});

      ConfigStore.set('user', mockBillingAdminUser);

      setUpMocks(terminateOrg, {
        billingInterval: 'annual',
        canCancel: true,
        isBillingAdmin: false,
      });

      const updateMock = MockApiClient.addMockResponse({
        url: `/customers/${terminateOrg.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${terminateOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: terminateOrg,
      });

      await openCustomerActions();

      await userEvent.click(screen.getByText('Terminate Contract'));

      renderGlobalModal();
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() => {
        expect(updateMock).toHaveBeenCalledWith(
          `/customers/${terminateOrg.slug}/`,
          expect.objectContaining({method: 'PUT', data: {terminateContract: true}})
        );
      });
    });
  });

  describe('recreate billing platform models', () => {
    const recreateOrg = OrganizationFixture();

    it('recreates billing platform models', async () => {
      setUpMocks(recreateOrg, {isBillingAdmin: false});

      const updateMock = MockApiClient.addMockResponse({
        url: `/customers/${recreateOrg.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${recreateOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: recreateOrg,
      });

      await openCustomerActions();

      await userEvent.click(screen.getByText('Recreate Billing Platform Models'));

      renderGlobalModal();
      await userEvent.click(
        screen.getByRole('button', {name: 'Recreate Billing Platform Models'})
      );

      await waitFor(() => {
        expect(updateMock).toHaveBeenCalledWith(
          `/customers/${recreateOrg.slug}/`,
          expect.objectContaining({
            method: 'PUT',
            data: {recreateBillingPlatformModels: true},
          })
        );
      });
    });
  });

  describe('stripe environment', () => {
    const testOrg = OrganizationFixture();
    async function openActions() {
      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${testOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: testOrg,
      });
      await screen.findByRole('heading', {name: 'Customers'});
      await userEvent.click(
        screen.getAllByRole('button', {name: 'Customers Actions'})[0]!
      );
    }

    function mockEnvironment(environment: 'live' | 'test') {
      MockApiClient.addMockResponse({
        url: `/_admin/customers/${testOrg.slug}/stripe-environment/`,
        body: {environment},
      });
    }

    beforeEach(() => {
      ConfigStore.set('user', UserFixture({permissions: new Set()}));
    });

    it('moves a billing platform organization to test Stripe', async () => {
      setUpMocks(testOrg, {isTest: true, hasMigratedToBillingPlatform: true});
      const update = MockApiClient.addMockResponse({
        url: `/_admin/customers/${testOrg.slug}/stripe-environment/`,
        method: 'PUT',
        body: {environment: 'test'},
      });
      await openActions();
      await userEvent.click(
        await screen.findByRole('option', {name: 'Bill through test Stripe'})
      );
      renderGlobalModal();
      await userEvent.type(screen.getByRole('textbox', {name: 'Notes'}), 'QA checkout');
      mockEnvironment('test');
      await userEvent.click(
        screen.getByRole('button', {name: 'Bill through test Stripe'})
      );

      await waitFor(() => {
        expect(update).toHaveBeenCalledWith(
          `/_admin/customers/${testOrg.slug}/stripe-environment/`,
          expect.objectContaining({
            method: 'PUT',
            data: {environment: 'test', notes: 'QA checkout'},
          })
        );
      });
      expect(await screen.findByText('Test Stripe Billing')).toBeInTheDocument();
    });

    it('moves an organization back to live Stripe', async () => {
      setUpMocks(testOrg, {isTest: true, hasMigratedToBillingPlatform: true});
      mockEnvironment('test');
      const update = MockApiClient.addMockResponse({
        url: `/_admin/customers/${testOrg.slug}/stripe-environment/`,
        method: 'PUT',
        body: {environment: 'live'},
      });
      await openActions();
      await userEvent.click(
        await screen.findByRole('option', {name: 'Bill through live Stripe'})
      );
      renderGlobalModal();
      await userEvent.click(
        screen.getByRole('button', {name: 'Bill through live Stripe'})
      );

      await waitFor(() => {
        expect(update).toHaveBeenCalledWith(
          `/_admin/customers/${testOrg.slug}/stripe-environment/`,
          expect.objectContaining({data: {environment: 'live', notes: undefined}})
        );
      });
    });

    it('is hidden for organizations on legacy billing', async () => {
      setUpMocks(testOrg, {isTest: true, hasMigratedToBillingPlatform: false});
      await openActions();

      expect(
        screen.queryByRole('option', {name: 'Bill through test Stripe'})
      ).not.toBeInTheDocument();
    });
  });

  describe('test organization flag', () => {
    const testOrg = OrganizationFixture();
    async function openActions() {
      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${testOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: testOrg,
      });
      await screen.findByRole('heading', {name: 'Customers'});
      await userEvent.click(
        screen.getAllByRole('button', {name: 'Customers Actions'})[0]!
      );
    }

    beforeEach(() => {
      ConfigStore.set('user', UserFixture({permissions: new Set()}));
    });

    it.each([false, true])(
      'changes isTest from %s and refreshes the badge',
      async isTest => {
        setUpMocks(testOrg, {isTest});
        const update = MockApiClient.addMockResponse({
          url: `/_admin/customers/${testOrg.slug}/test-flag/`,
          method: 'PUT',
          body: {isTest: !isTest},
        });
        await openActions();
        await userEvent.click(
          screen.getByRole('option', {
            name: isTest ? 'Remove test organization flag' : 'Mark as test organization',
          })
        );
        renderGlobalModal();
        await userEvent.type(
          screen.getByRole('textbox', {name: 'Notes'}),
          'Internal testing'
        );
        setUpMocks(testOrg, {isTest: !isTest});
        await userEvent.click(
          screen.getByRole('button', {name: isTest ? 'Remove test flag' : 'Mark as test'})
        );
        await waitFor(() => {
          expect(update).toHaveBeenCalledWith(
            `/_admin/customers/${testOrg.slug}/test-flag/`,
            expect.objectContaining({
              method: 'PUT',
              data: {isTest: !isTest, notes: 'Internal testing'},
            })
          );
          expect(!!screen.queryByText('Test Organization')).toBe(!isTest);
        });
      }
    );

    it('does not ask for a ticket URL', async () => {
      setUpMocks(testOrg, {isTest: false});
      await openActions();
      await userEvent.click(
        screen.getByRole('option', {name: 'Mark as test organization'})
      );
      renderGlobalModal();
      expect(await screen.findByRole('textbox', {name: 'Notes'})).toBeInTheDocument();
      expect(screen.queryByRole('textbox', {name: 'TicketURL'})).not.toBeInTheDocument();
    });

    it('does not require billing admin permissions', async () => {
      setUpMocks(testOrg, {isTest: false});
      await openActions();
      expect(
        screen.getByRole('option', {name: 'Mark as test organization'})
      ).not.toHaveAttribute('aria-disabled', 'true');
    });

    it('disables the action when the backend does not expose the flag', async () => {
      setUpMocks(testOrg, {isTest: undefined});
      await openActions();
      expect(
        screen.getByRole('option', {name: 'Mark as test organization'})
      ).toHaveAttribute('aria-disabled', 'true');
    });

    it('does not update on cancel', async () => {
      setUpMocks(testOrg, {isTest: false});
      const update = MockApiClient.addMockResponse({
        url: `/_admin/customers/${testOrg.slug}/test-flag/`,
        method: 'PUT',
      });
      await openActions();
      await userEvent.click(
        screen.getByRole('option', {name: 'Mark as test organization'})
      );
      renderGlobalModal();
      await userEvent.click(screen.getByRole('button', {name: 'Cancel'}));
      expect(update).not.toHaveBeenCalled();
      expect(screen.queryByText('Test Organization')).not.toBeInTheDocument();
    });

    it('keeps the current flag when saving fails', async () => {
      setUpMocks(testOrg, {isTest: false});
      const update = MockApiClient.addMockResponse({
        url: `/_admin/customers/${testOrg.slug}/test-flag/`,
        method: 'PUT',
        statusCode: 500,
        body: {detail: 'Internal Error'},
      });
      await openActions();
      await userEvent.click(
        screen.getByRole('option', {name: 'Mark as test organization'})
      );
      renderGlobalModal();
      await userEvent.click(screen.getByRole('button', {name: 'Mark as test'}));
      await waitFor(() => expect(update).toHaveBeenCalled());
      expect(screen.queryByText('Test Organization')).not.toBeInTheDocument();
    });
  });

  describe('enable restricted members', () => {
    const restrictedOrg = OrganizationFixture({slug: 'restricted-members-org'});

    function renderCustomerDetails() {
      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${restrictedOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: restrictedOrg,
      });
    }

    it('enables restricted members', async () => {
      ConfigStore.set('user', UserFixture({permissions: new Set(['billing.admin'])}));
      setUpMocks(restrictedOrg);
      const enableMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${restrictedOrg.slug}/members/enable-restricted/`,
        method: 'POST',
        statusCode: 204,
      });

      renderCustomerDetails();
      await openCustomerActions();
      await userEvent.click(
        screen.getByRole('option', {name: /Enable Restricted Members/})
      );
      renderGlobalModal();
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Notes'}),
        'Trial workaround'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Enable Members'}));

      await waitFor(() => {
        expect(enableMock).toHaveBeenCalledWith(
          `/_admin/customers/${restrictedOrg.slug}/members/enable-restricted/`,
          expect.objectContaining({method: 'POST', data: {notes: 'Trial workaround'}})
        );
      });
    });

    it('requires billing admin permissions', async () => {
      ConfigStore.set('user', UserFixture({permissions: new Set()}));
      setUpMocks(restrictedOrg);

      renderCustomerDetails();
      await openCustomerActions();

      expect(screen.getByTestId('enableRestrictedMembers')).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });
  });

  describe('billing platform migration', () => {
    const migrationOrg = OrganizationFixture();

    async function openMigrationAction(name: string) {
      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${migrationOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: migrationOrg,
      });

      await screen.findByRole('heading', {name: 'Customers'});

      const isMigrated = name.includes('Unmigrate');
      const header = within(screen.getByRole('banner'));
      expect(
        header.getByText(isMigrated ? 'Billing Platform' : 'Legacy Billing')
      ).toBeInTheDocument();
      expect(
        header.queryByText(isMigrated ? 'Legacy Billing' : 'Billing Platform')
      ).not.toBeInTheDocument();

      await userEvent.click(
        screen.getAllByRole('button', {name: 'Customers Actions'})[0]!
      );

      await userEvent.click(screen.getByText(name));

      renderGlobalModal();
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    }

    it('migrates an org to the billing platform', async () => {
      setUpMocks(migrationOrg, {hasMigratedToBillingPlatform: false});

      const migrateMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${migrationOrg.slug}/billing-platform-migration/`,
        method: 'POST',
      });

      await openMigrationAction('[Do Not Use] Migrate to Billing Platform');

      await waitFor(() => {
        expect(migrateMock).toHaveBeenCalledWith(
          `/_admin/customers/${migrationOrg.slug}/billing-platform-migration/`,
          expect.objectContaining({method: 'POST', data: {migrated: true}})
        );
      });
    });

    it('unmigrates an org from the billing platform', async () => {
      setUpMocks(migrationOrg, {hasMigratedToBillingPlatform: true});

      const unmigrateMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${migrationOrg.slug}/billing-platform-migration/`,
        method: 'POST',
      });

      await openMigrationAction('[Do Not Use] Unmigrate from Billing Platform');

      await waitFor(() => {
        expect(unmigrateMock).toHaveBeenCalledWith(
          `/_admin/customers/${migrationOrg.slug}/billing-platform-migration/`,
          expect.objectContaining({method: 'POST', data: {migrated: false}})
        );
      });
    });
  });

  describe('set contract package', () => {
    const packageOrg = OrganizationFixture({slug: 'package-org'});
    const packageUid = 'c2fa2600-1075-4855-99a2-f11e35baffde';

    function renderPackageOrg() {
      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${packageOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: packageOrg,
      });
    }

    it('is hidden for orgs on legacy billing', async () => {
      ConfigStore.set('user', UserFixture({permissions: new Set(['billing.admin'])}));
      setUpMocks(packageOrg, {hasMigratedToBillingPlatform: false});
      renderPackageOrg();

      await openCustomerActions();

      expect(screen.queryByText('Set Contract Package')).not.toBeInTheDocument();
    });

    it('posts the package uid and refreshes the contracts table', async () => {
      ConfigStore.set('user', UserFixture({permissions: new Set(['billing.admin'])}));
      setUpMocks(packageOrg, {hasMigratedToBillingPlatform: true});
      const contractsMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${packageOrg.slug}/contracts/`,
        body: [],
      });
      const setPackageMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${packageOrg.slug}/contract/package/`,
        method: 'POST',
      });
      renderPackageOrg();

      await waitFor(() => expect(contractsMock).toHaveBeenCalledTimes(1));
      await openCustomerActions();
      renderGlobalModal();
      await userEvent.click(screen.getByText('Set Contract Package'));

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
      expect(await screen.findByText('Enter a package UID')).toBeInTheDocument();
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Package UID'}),
        ` ${packageUid} `
      );
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() =>
        expect(setPackageMock).toHaveBeenCalledWith(
          `/_admin/customers/${packageOrg.slug}/contract/package/`,
          expect.objectContaining({method: 'POST', data: {packageUid}})
        )
      );
      await waitFor(() => expect(contractsMock).toHaveBeenCalledTimes(2));
    });
  });

  describe('set billing day', () => {
    const billingDayOrg = OrganizationFixture({slug: 'billing-day-org'});

    function renderBillingDayOrg() {
      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${billingDayOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: billingDayOrg,
      });
    }

    it('is hidden for orgs on legacy billing', async () => {
      ConfigStore.set('user', UserFixture({permissions: new Set(['billing.admin'])}));
      setUpMocks(billingDayOrg, {hasMigratedToBillingPlatform: false});
      renderBillingDayOrg();

      await openCustomerActions();

      expect(screen.queryByText('Set Billing Day')).not.toBeInTheDocument();
    });

    it('posts the billing day and reports the new period ends', async () => {
      ConfigStore.set('user', UserFixture({permissions: new Set(['billing.admin'])}));
      setUpMocks(billingDayOrg, {hasMigratedToBillingPlatform: true});
      MockApiClient.addMockResponse({
        url: `/_admin/customers/${billingDayOrg.slug}/contracts/`,
        body: [],
      });
      const setBillingDayMock = MockApiClient.addMockResponse({
        url: `/_admin/customers/${billingDayOrg.slug}/contract/billing-day/`,
        method: 'POST',
        body: {onDemandPeriodEnd: '2026-12-31', billingPeriodEnd: '2027-11-30'},
      });
      const successMessage = jest.spyOn(toast, 'success');
      renderBillingDayOrg();

      await openCustomerActions();
      renderGlobalModal();
      await userEvent.click(screen.getByText('Set Billing Day'));

      const billingDayInput = screen.getByRole('spinbutton', {
        name: 'Billing day of month',
      });
      await userEvent.type(billingDayInput, '32');
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
      expect(
        await screen.findByText('Enter a whole number from 1 to 31')
      ).toBeInTheDocument();
      expect(setBillingDayMock).not.toHaveBeenCalled();
      await userEvent.clear(billingDayInput);
      await userEvent.type(billingDayInput, '1');
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() =>
        expect(setBillingDayMock).toHaveBeenCalledWith(
          `/_admin/customers/${billingDayOrg.slug}/contract/billing-day/`,
          expect.objectContaining({method: 'POST', data: {billingDayOfMonth: 1}})
        )
      );
      await waitFor(() =>
        expect(successMessage).toHaveBeenCalledWith(
          'Set the billing day to 1. The on-demand period now ends Dec 31, 2026 and the billing period ends Nov 30, 2027.'
        )
      );
    });
  });

  describe('close account', () => {
    it('closes an account', async () => {
      setUpMocks(organization);

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      renderGlobalModal();

      await userEvent.click(screen.getByText('Close Account'));

      expect(
        screen.getByText(
          'Are you sure you wish to continue? Once the process begins it is NOT REVERSIBLE.'
        )
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Close Account'}));

      await waitFor(() =>
        expect(apiMock).toHaveBeenCalledWith(
          `/customers/${organization.slug}/`,
          expect.objectContaining({method: 'PUT', data: {orgClose: true}})
        )
      );
    });
  });

  describe('test vercel api endpoints', () => {
    it('calls api with extra data for refund', async () => {
      organization.features.push('vc-marketplace-active-customer');
      const subscription = SubscriptionFixture({
        organization,
        isSelfServePartner: true,
        partner: {
          externalId: '123',
          name: 'test',
          partnership: {id: 'XX', displayName: 'XX', supportNote: ''},
          isActive: true,
        },
      });
      setUpMocks(organization, subscription);

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      renderGlobalModal();

      await userEvent.click(screen.getByText('Vercel Refund'));

      expect(
        screen.getByText(
          'Send request to Vercel to initiate a refund for a given invoice.'
        )
      ).toBeInTheDocument();

      await userEvent.type(screen.getByRole('textbox', {name: 'Invoice GUID'}), '123');
      await userEvent.type(screen.getByRole('textbox', {name: 'Reason'}), 'test');

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/refund-vercel/`,
        method: 'POST',
        body: {},
      });

      await userEvent.click(screen.getByRole('button', {name: 'Send Request'}));

      await waitFor(() =>
        expect(apiMock).toHaveBeenCalledWith(
          `/customers/${organization.slug}/refund-vercel/`,
          expect.objectContaining({method: 'POST', data: {guid: '123', reason: 'test'}})
        )
      );
    });

    it('does not render if subscription is not self serve partner', async () => {
      organization.features.push('vc-marketplace-active-customer');
      const subscription = SubscriptionFixture({
        organization,
        isSelfServePartner: false,
        partner: {
          externalId: '123',
          name: 'test',
          partnership: {id: 'XX', displayName: 'XX', supportNote: ''},
          isActive: true,
        },
      });
      setUpMocks(organization, subscription);

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      renderGlobalModal();

      expect(screen.queryByText('Vercel Refund')).not.toBeInTheDocument();
    });

    it('does not render without vc-marketplace-active-customer feature', async () => {
      organization.features = [];
      const subscription = SubscriptionFixture({
        organization,
        isSelfServePartner: true,
        partner: {
          externalId: '123',
          name: 'test',
          partnership: {id: 'XX', displayName: 'XX', supportNote: ''},
          isActive: true,
        },
      });
      setUpMocks(organization, subscription);

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      renderGlobalModal();

      expect(screen.queryByText('Vercel Refund')).not.toBeInTheDocument();
    });
  });

  describe('fork customer', () => {
    beforeEach(() => {
      ConfigStore.set('localities', [
        {name: 'foo', url: 'https://foo.example.com/api/0/'},
        {name: 'bar', url: 'https://bar.example.com/api/0/'},
      ]);
    });

    it('forks a customer', async () => {
      const successMessage = jest.spyOn(toast, 'success');
      setUpMocks(organization);

      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });
      const forkingMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/fork/`,
        method: 'POST',
        body: {
          dateAdded: '2023-12-18T01:02:03:45.678Z',
          dateUpdated: '2023-12-18T02:02:03:45.678Z',
          uuid: 'd39f84fc-554a-4d7d-95b7-78f983bcba73',
          creator: {email: 'alice@example.com', id: '2', username: 'alice'},
          owner: {email: 'alice@example.com', id: '2', username: 'alice'},
          status: 'IN_PROGRESS',
          step: 'IMPORTING',
          provenanve: 'SAAS_TO_SAAS',
          failureReason: 'A failure reason',
          scheduledPauseAtStep: null,
          scheduledCancelAtStep: null,
          provenance: 'SELF_HOSTED',
          wantOrgSlugs: ['foo'],
          wantUsernames: ['alice', 'david'],
        },
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      const {router} = renderGlobalModal();

      await userEvent.click(screen.getByText('Fork Customer'));
      await selectEvent.openMenu(
        screen.getByRole('combobox', {name: 'Duplicate into Region'})
      );
      ['foo', 'bar'].forEach(step => expect(screen.getByText(step)).toBeInTheDocument());
      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Duplicate into Region'}),
        'bar'
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Fork Customer into Another Region'})
      );

      await waitFor(() =>
        expect(forkingMock).toHaveBeenCalledWith(
          `/organizations/${organization.slug}/fork/`,
          expect.objectContaining({
            method: 'POST',
            host: 'https://bar.example.com/api/0/',
          })
        )
      );
      await waitFor(() =>
        expect(router.location.pathname).toBe(
          '/_admin/relocations/bar/d39f84fc-554a-4d7d-95b7-78f983bcba73/'
        )
      );
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
      expect(successMessage).toHaveBeenCalledWith('The relocation job has started!');
    });

    it('shows an error when no region is selected', async () => {
      setUpMocks(organization);

      const forkingMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/fork/`,
        method: 'POST',
        body: {uuid: 'd39f84fc-554a-4d7d-95b7-78f983bcba73'},
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();
      renderGlobalModal();
      await userEvent.click(screen.getByText('Fork Customer'));

      const confirmButton = screen.getByRole('button', {
        name: 'Fork Customer into Another Region',
      });
      expect(confirmButton).toBeEnabled();
      await userEvent.click(confirmButton);

      expect(await screen.findByText('Region is required')).toBeInTheDocument();
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(forkingMock).not.toHaveBeenCalled();
    });

    it.each([
      {
        name: 'with a detail message',
        body: {detail: 'This organization is already being forked'},
        message: 'This organization is already being forked',
      },
      {
        name: 'without a JSON body',
        body: '',
        message: 'Unable to update the customer account',
      },
    ])('keeps the modal open when the request fails $name', async ({body, message}) => {
      const errorMessage = jest.spyOn(toast, 'error');
      setUpMocks(organization);

      const forkingMock = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/fork/`,
        method: 'POST',
        statusCode: 500,
        body,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();
      const {router} = renderGlobalModal();
      const initialPathname = router.location.pathname;
      await userEvent.click(screen.getByText('Fork Customer'));
      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Duplicate into Region'}),
        'bar'
      );
      await userEvent.click(
        screen.getByRole('button', {name: 'Fork Customer into Another Region'})
      );

      await waitFor(() => expect(errorMessage).toHaveBeenCalledWith(message));
      expect(forkingMock).toHaveBeenCalledTimes(1);
      expect(within(screen.getByRole('dialog')).getByText('bar')).toBeInTheDocument();
      expect(router.location.pathname).toBe(initialPathname);
    });
  });

  describe('cancel subscription', () => {
    const cancelSubOrg = OrganizationFixture();

    it('cancels a subscription', async () => {
      setUpMocks(cancelSubOrg);
      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${cancelSubOrg.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${cancelSubOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: cancelSubOrg,
      });

      await openCustomerActions();

      await userEvent.click(screen.getByText('Cancel Subscription'));

      renderGlobalModal();

      expect(screen.getByText('End the subscription immediately.')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Cancel Subscription'}));

      await waitFor(() => {
        expect(apiMock).toHaveBeenCalledWith(
          `/customers/${cancelSubOrg.slug}/`,
          expect.objectContaining({
            method: 'PUT',
            data: {cancel: true, cancelAtPeriodEnd: true, applyBalance: true},
          })
        );
      });
    });
  });

  describe('change plan', () => {
    const sub = SubscriptionFixture({organization, plan: 'mm2_b_500k'});

    it('is enabled for NT customers', async () => {
      const Subscription = SubscriptionFixture({
        organization,
        plan: 'am2_business',
        partner: {
          externalId: '123',
          name: 'test',
          partnership: {id: 'NT', displayName: 'NT', supportNote: ''},
          isActive: true,
        },
        sponsoredType: 'NT',
      });

      setUpMocks(organization, Subscription);
      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: Subscription,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      renderGlobalModal();

      await screen.findByRole('heading', {name: 'Customers'});
      await userEvent.click(
        screen.getAllByRole('button', {name: 'Customers Actions'})[0]!
      );
      expect(screen.getByTestId('changePlan')).toBeEnabled();
    });

    it('is enabled for deactivated partner account', async () => {
      const partnerSubscription = SubscriptionFixture({
        organization,
        plan: 'am2_business',
        partner: {
          externalId: '123',
          name: 'test',
          partnership: {id: 'XX', displayName: 'XX', supportNote: ''},
          isActive: false,
        },
        sponsoredType: 'XX',
      });

      setUpMocks(organization, partnerSubscription);
      MockApiClient.addMockResponse({
        url: `/customers/${partnerSubscription.slug}/`,
        method: 'PUT',
        body: partnerSubscription,
      });

      MockApiClient.addMockResponse({url: `/customers/${sub.slug}/`, body: sub});

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      renderGlobalModal();

      await screen.findByRole('heading', {name: 'Customers'});
      await userEvent.click(
        screen.getAllByRole('button', {name: 'Customers Actions'})[0]!
      );
      expect(screen.getByTestId('changePlan')).toBeEnabled();
    });

    it('is disabled for active, non-XX partner account', async () => {
      const partnerSubscription = SubscriptionFixture({
        organization,
        plan: 'am2_business',
        partner: {
          externalId: '123',
          name: 'test',
          partnership: {id: 'XX', displayName: 'XX', supportNote: ''},
          isActive: true,
        },
        sponsoredType: 'XX',
      });

      setUpMocks(organization, partnerSubscription);

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await screen.findByRole('heading', {name: 'Customers'});
      await userEvent.click(
        screen.getAllByRole('button', {name: 'Customers Actions'})[0]!
      );

      expect(screen.getByTestId('changePlan')).toHaveAttribute('aria-disabled', 'true');
    });
  });

  describe('early end', () => {
    it('can end trial tomorrow', async () => {
      const trialOrg = OrganizationFixture();

      setUpMocks(trialOrg, {trialPlan: 'am1_t'});

      const updateMock = MockApiClient.addMockResponse({
        url: `/customers/${trialOrg.slug}/`,
        method: 'PUT',
        body: trialOrg,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${trialOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: trialOrg,
      });

      await openCustomerActions();

      expect(screen.queryByRole('option', {name: /Allow Trial/})).not.toBeInTheDocument();

      renderGlobalModal();

      await userEvent.click(screen.getByText('End Trial Tomorrow'));

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() => {
        expect(updateMock).toHaveBeenCalledWith(
          `/customers/${trialOrg.slug}/`,
          expect.objectContaining({method: 'PUT', data: {endTrialEarly: true}})
        );
      });
    });
  });

  describe('on demand invoices', () => {
    const invoicedOrg = OrganizationFixture({slug: 'invoiced'});
    const onDemandInvoicedOrg = OrganizationFixture({slug: 'ondemand-invoiced'});

    const mockBillingAdminUser = UserFixture({permissions: new Set(['billing.admin'])});

    it('does not render on-demand invoices actions when manually invoiced on-demand flag is True', async () => {
      ConfigStore.set('user', mockBillingAdminUser);

      setUpMocks(onDemandInvoicedOrg, {
        onDemandInvoiced: false,
        onDemandInvoicedManual: true,
        type: BillingType.INVOICED,
        paymentSource: {
          last4: '4242',
          zipCode: '12345',
          countryCode: 'US',
          expMonth: 12,
          expYear: 2028,
          brand: 'Visa',
        },
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${onDemandInvoicedOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: onDemandInvoicedOrg,
      });

      await openCustomerActions();

      expect(screen.queryByText('Enable On Demand Billing')).not.toBeInTheDocument();
    });

    it('enables on demand invoices when disabled', async () => {
      ConfigStore.set('user', mockBillingAdminUser);

      setUpMocks(invoicedOrg, {
        onDemandInvoiced: false,
        type: BillingType.INVOICED,
        paymentSource: {
          last4: '4242',
          zipCode: '12345',
          countryCode: 'US',
          expMonth: 12,
          expYear: 2028,
          brand: 'Visa',
        },
      });

      const updateMock = MockApiClient.addMockResponse({
        url: `/customers/${invoicedOrg.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${invoicedOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: invoicedOrg,
      });

      await openCustomerActions();

      renderGlobalModal();

      await userEvent.click(screen.getByText('Enable On Demand Billing'));

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() =>
        expect(updateMock).toHaveBeenCalledWith(
          `/customers/${invoicedOrg.slug}/`,
          expect.objectContaining({method: 'PUT', data: {onDemandInvoiced: true}})
        )
      );
    });

    it('disables on demand invoices when enabled', async () => {
      ConfigStore.set('user', mockBillingAdminUser);

      setUpMocks(onDemandInvoicedOrg, {
        onDemandInvoiced: true,
        type: BillingType.INVOICED,
        paymentSource: {
          last4: '4242',
          zipCode: '12345',
          countryCode: 'US',
          expMonth: 12,
          expYear: 2028,
          brand: 'Visa',
        },
      });

      const updateMock = MockApiClient.addMockResponse({
        url: `/customers/${onDemandInvoicedOrg.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${onDemandInvoicedOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: onDemandInvoicedOrg,
      });

      await openCustomerActions();

      renderGlobalModal();

      await userEvent.click(screen.getByText('Disable On Demand Billing'));

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() =>
        expect(updateMock).toHaveBeenCalledWith(
          `/customers/${onDemandInvoicedOrg.slug}/`,
          expect.objectContaining({method: 'PUT', data: {onDemandInvoiced: false}})
        )
      );
    });
  });

  describe('converting to sponsored', () => {
    it('can convert subscription with active partner account to sponsored', async () => {
      const partnerSubscription = SubscriptionFixture({
        organization,
        plan: 'am2_business',
        partner: {
          externalId: '123',
          name: 'test',
          partnership: {id: 'XX', displayName: 'XX', supportNote: ''},
          isActive: true,
        },
        sponsoredType: 'XX',
      });
      setUpMocks(organization, partnerSubscription);

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      await userEvent.click(screen.getByText('Convert to Sponsored'));

      renderGlobalModal();

      const selectSponsoredType = await screen.findByRole('combobox', {
        name: 'Sponsored Type',
      });
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
      expect(await screen.findByText('Select a sponsored type')).toBeInTheDocument();
      expect(apiMock).not.toHaveBeenCalled();

      // Click for dropdown
      await userEvent.click(selectSponsoredType);
      await userEvent.click(screen.getByTestId('open_source'));

      await userEvent.type(
        screen.getByRole('textbox', {name: 'TicketURL'}),
        'https://example.com/ticket/1'
      );
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Notes'}),
        'Open source project'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() =>
        expect(apiMock).toHaveBeenCalledWith(
          `/customers/${organization.slug}/`,
          expect.objectContaining({
            method: 'PUT',
            data: {
              sponsoredType: 'open_source',
              ticketURL: 'https://example.com/ticket/1',
              notes: 'Open source project',
            },
          })
        )
      );
    });

    it('can remove sponsorship', async () => {
      const sponsoredSubscription = SubscriptionFixture({
        organization,
        isSponsored: true,
        sponsoredType: 'open_source',
      });
      setUpMocks(organization, sponsoredSubscription);

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: OrganizationFixture(),
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      await userEvent.click(screen.getByText('Change Sponsorship'));

      renderGlobalModal();

      await userEvent.click(
        await screen.findByRole('combobox', {name: 'Sponsored Type'})
      );
      await userEvent.click(screen.getByTestId('remove'));

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() =>
        expect(apiMock).toHaveBeenCalledWith(
          `/customers/${organization.slug}/`,
          expect.objectContaining({method: 'PUT', data: {sponsoredType: null}})
        )
      );
    });

    it('cannot convert partner-type subscription to sponsored', async () => {
      const partnerSubscription = SubscriptionFixture({organization, isPartner: true});
      setUpMocks(organization, partnerSubscription);

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      expect(screen.getByTestId('convertToSponsored')).toHaveAttribute(
        'aria-disabled',
        'true'
      );
    });
  });

  describe('AddGiftEventsAction', () => {
    it('gifts error and transaction events', async () => {
      const subscription = SubscriptionFixture({organization});
      setUpMocks(organization, subscription);
      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });
      renderGlobalModal();

      for (const dataCategory of [DataCategory.ERRORS, DataCategory.TRANSACTIONS]) {
        await openCustomerActions();

        const freeEventsKey = getFreeEventsKey(dataCategory);
        const updateMock = MockApiClient.addMockResponse({
          url: `/customers/${organization.slug}/`,
          method: 'PUT',
          body: {...subscription, [freeEventsKey]: 26000},
        });

        await userEvent.click(screen.getByTestId(`gift-${dataCategory}`));
        expect(screen.getByText('Total: 0')).toBeInTheDocument();

        const input = await screen.findByRole('textbox', {
          name: `How many ${dataCategory} in multiples of 1,000s? (50 is 50,000 ${dataCategory})`,
        });
        await userEvent.type(input, '26');

        expect(screen.getByText('Total: 26,000')).toBeInTheDocument();
        await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

        await waitFor(() =>
          expect(updateMock).toHaveBeenCalledWith(
            `/customers/${organization.slug}/`,
            expect.objectContaining({method: 'PUT', data: {[freeEventsKey]: 26000}})
          )
        );
      }
    });
  });

  it('can gift events - REPLAYS', async () => {
    const am2Sub = SubscriptionFixture({organization, plan: 'am2_f'});
    setUpMocks(organization, am2Sub);

    render(<CustomerDetails />, {
      initialRouterConfig: {
        location: {pathname: `/customers/${organization.slug}`},
        route: '/customers/:orgId',
      },
      organization,
    });

    await screen.findByRole('heading', {name: 'Customers'});

    renderGlobalModal();

    await userEvent.click(screen.getAllByRole('button', {name: 'Customers Actions'})[0]!);

    const freeEventsKey = getFreeEventsKey(DataCategory.REPLAYS);
    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      method: 'PUT',
      body: {...organization, [freeEventsKey]: 50},
    });

    await userEvent.click(screen.getByTestId(`gift-${DataCategory.REPLAYS}`));

    expect(screen.getByText('Total: 0')).toBeInTheDocument();

    // enter a number of events to gift
    const input = await screen.findByRole('textbox', {
      name: 'How many replays? (50 is 50 replays)',
    });

    await userEvent.type(input, '50');

    expect(screen.getByText('Total: 50')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        `/customers/${organization.slug}/`,
        expect.objectContaining({method: 'PUT', data: {[freeEventsKey]: 50}})
      )
    );
  });

  it('can gift events - SPANS', async () => {
    const am3Sub = SubscriptionFixture({organization, plan: 'am3_f'});
    setUpMocks(organization, am3Sub);

    render(<CustomerDetails />, {
      initialRouterConfig: {
        location: {pathname: `/customers/${organization.slug}`},
        route: '/customers/:orgId',
      },
      organization,
    });

    await screen.findByRole('heading', {name: 'Customers'});

    renderGlobalModal();

    await userEvent.click(screen.getAllByRole('button', {name: 'Customers Actions'})[0]!);

    const freeEventsKey = getFreeEventsKey(DataCategory.SPANS);
    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      method: 'PUT',
      body: {...organization, [freeEventsKey]: 50},
    });

    await userEvent.click(screen.getByTestId(`gift-${DataCategory.SPANS}`));

    expect(screen.getByText('Total: 0')).toBeInTheDocument();

    // enter a number of events to gift
    const input = await screen.findByRole('textbox', {
      name: 'How many spans in multiples of 100,000s? (50 is 5,000,000 spans)',
    });

    await userEvent.type(input, '50');

    expect(screen.getByText('Total: 5,000,000')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        `/customers/${organization.slug}/`,
        expect.objectContaining({method: 'PUT', data: {[freeEventsKey]: 5_000_000}})
      )
    );
  });
  it('cannot gift events without checkout category - SPANS_INDEXED', async () => {
    const am3Sub = SubscriptionFixture({organization, plan: 'am3_team'});
    setUpMocks(organization, am3Sub);

    render(<CustomerDetails />, {
      initialRouterConfig: {
        location: {pathname: `/customers/${organization.slug}`},
        route: '/customers/:orgId',
      },
      organization,
    });

    await screen.findByRole('heading', {name: 'Customers'});

    renderGlobalModal();

    await userEvent.click(screen.getAllByRole('button', {name: 'Customers Actions'})[0]!);

    const item = screen.queryByTestId(`gift-${DataCategory.SPANS_INDEXED}`);
    expect(item).not.toBeInTheDocument();
  });

  it('can gift events - MONITOR SEATS', async () => {
    const am2Sub = SubscriptionFixture({organization, plan: 'am2_f'});
    setUpMocks(organization, am2Sub);

    render(<CustomerDetails />, {
      initialRouterConfig: {
        location: {pathname: `/customers/${organization.slug}`},
        route: '/customers/:orgId',
      },
      organization,
    });

    await screen.findByRole('heading', {name: 'Customers'});

    renderGlobalModal();

    await userEvent.click(screen.getAllByRole('button', {name: 'Customers Actions'})[0]!);

    const freeEventsKey = getFreeEventsKey(DataCategory.MONITOR_SEATS);
    const updateMock = MockApiClient.addMockResponse({
      url: `/customers/${organization.slug}/`,
      method: 'PUT',
      body: {...organization, [freeEventsKey]: 50},
    });

    await userEvent.click(screen.getByTestId(`gift-${DataCategory.MONITOR_SEATS}`));

    expect(screen.getByText('Total: 0')).toBeInTheDocument();

    // enter a number of events to gift
    const input = await screen.findByRole('textbox', {
      name: 'How many cron monitors? (50 is 50 cron monitors)',
    });

    await userEvent.type(input, '50');

    expect(screen.getByText('Total: 50')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

    await waitFor(() =>
      expect(updateMock).toHaveBeenCalledWith(
        `/customers/${organization.slug}/`,
        expect.objectContaining({method: 'PUT', data: {[freeEventsKey]: 50}})
      )
    );
  });

  describe('adjust contract end dates', () => {
    const mockBillingAdminUser = UserFixture({permissions: new Set(['billing.admin'])});

    beforeEach(() => {
      ConfigStore.set('user', mockBillingAdminUser);
    });

    it('ChangeContractEndDateAction not rendered for monthly contract interval', async () => {
      const invoicedOrg = OrganizationFixture();

      setUpMocks(invoicedOrg, {billingInterval: 'monthly', type: BillingType.INVOICED});

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${invoicedOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: invoicedOrg,
      });

      await openCustomerActions();

      expect(
        screen.queryByRole('button', {name: 'Oct 24, 2018'})
      ).not.toBeInTheDocument();
    });

    it('ChangeContractEndDateAction rendered for annual contract interval', async () => {
      const invoicedOrg = OrganizationFixture();

      setUpMocks(invoicedOrg, {billingInterval: 'annual', type: BillingType.INVOICED});

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${invoicedOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: invoicedOrg,
      });

      await openCustomerActions();

      expect(screen.getByRole('button', {name: 'Oct 24, 2018'})).toBeInTheDocument();
    });
  });

  describe('unsuspend organization', () => {
    const suspendedOrg = OrganizationFixture({slug: 'suspended'});

    it('unsuspends an organization', async () => {
      setUpMocks(suspendedOrg, {isSuspended: true});

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${suspendedOrg.slug}/`,
        method: 'PUT',
        body: suspendedOrg,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${suspendedOrg.slug}`},
          route: '/customers/:orgId',
        },
        organization: suspendedOrg,
      });

      await openCustomerActions();

      expect(screen.queryByText('Suspend Account')).not.toBeInTheDocument();

      renderGlobalModal();

      await userEvent.click(screen.getByText('Unsuspend Account'));

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

      await waitFor(() =>
        expect(apiMock).toHaveBeenCalledWith(
          `/customers/${suspendedOrg.slug}/`,
          expect.objectContaining({method: 'PUT', data: {suspended: false}})
        )
      );
    });

    it('suspends an organization', async () => {
      setUpMocks(organization, {isSuspended: false});

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: organization,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      renderGlobalModal();

      await userEvent.click(screen.getByText('Suspend Account'));

      expect(
        screen.getByText('This account was reported as fraudulent')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('radio', {name: /^Fraudulent/}));
      await userEvent.type(
        screen.getByRole('textbox', {name: 'Notes'}),
        'Chargeback reported'
      );

      await userEvent.click(screen.getByRole('button', {name: 'Suspend Account'}));

      await waitFor(() => {
        // make sure onUpdate has been called with the correct arguments to update
        // the plan to be suspended, and that the mock response has been used
        expect(apiMock).toHaveBeenCalledWith(
          `/customers/${organization.slug}/`,
          expect.objectContaining({
            method: 'PUT',
            data: {
              suspended: true,
              suspensionReason: 'fraud',
              notes: 'Chargeback reported',
            },
          })
        );
      });
    });

    it('suspends an organization for security/abuse', async () => {
      setUpMocks(organization, {isSuspended: false});

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: organization,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();

      renderGlobalModal();

      await userEvent.click(screen.getByText('Suspend Account'));

      expect(
        screen.getByText('This account has been suspended for security or abuse reasons')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('radio', {name: /^Security\/Abuse/}));

      await userEvent.click(screen.getByRole('button', {name: 'Suspend Account'}));

      await waitFor(() => {
        expect(apiMock).toHaveBeenCalledWith(
          `/customers/${organization.slug}/`,
          expect.objectContaining({
            method: 'PUT',
            data: {suspended: true, suspensionReason: 'security_abuse'},
          })
        );
      });
    });
  });

  describe('suspend account validation', () => {
    it('prevents duplicate submissions and closes after a successful suspension', async () => {
      setUpMocks(organization, {isSuspended: false});

      const response = Promise.withResolvers<void>();
      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: organization,
        asyncDelay: response.promise,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();
      renderGlobalModal();
      await userEvent.click(screen.getByText('Suspend Account'));
      await userEvent.click(screen.getByRole('radio', {name: /^Fraudulent/}));

      const submitButton = screen.getByRole('button', {name: 'Suspend Account'});
      await userEvent.click(submitButton);

      expect(submitButton).toBeDisabled();
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      await userEvent.click(submitButton);
      expect(apiMock).toHaveBeenCalledTimes(1);

      response.resolve();
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
      expect(apiMock).toHaveBeenCalledTimes(1);
    });

    it('keeps the modal open after a failed suspension and allows retrying', async () => {
      setUpMocks(organization, {isSuspended: false});

      const errorMessage = jest.spyOn(toast, 'error');
      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        statusCode: 400,
        body: {detail: 'Unable to suspend account'},
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();
      renderGlobalModal();
      await userEvent.click(screen.getByText('Suspend Account'));
      await userEvent.click(screen.getByRole('radio', {name: /^Fraudulent/}));
      await userEvent.click(screen.getByRole('button', {name: 'Suspend Account'}));

      await waitFor(() =>
        expect(errorMessage).toHaveBeenCalledWith('Unable to suspend account')
      );
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByRole('radio', {name: /^Fraudulent/})).toBeChecked();
      expect(screen.getByRole('button', {name: 'Suspend Account'})).toBeEnabled();

      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: organization,
      });
      await userEvent.click(screen.getByRole('button', {name: 'Suspend Account'}));
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    });

    it('shows an error when no reason is selected', async () => {
      setUpMocks(organization, {isSuspended: false});

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: organization,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();
      renderGlobalModal();
      await userEvent.click(screen.getByText('Suspend Account'));

      const confirmButton = screen.getByRole('button', {name: 'Suspend Account'});
      expect(confirmButton).toBeEnabled();
      await userEvent.click(confirmButton);

      expect(await screen.findByText('Select a suspension reason')).toBeInTheDocument();
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(apiMock).not.toHaveBeenCalled();
    });

    it('does not suspend while the ticket URL is invalid', async () => {
      setUpMocks(organization, {isSuspended: false});

      const apiMock = MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        method: 'PUT',
        body: organization,
      });

      render(<CustomerDetails />, {
        initialRouterConfig: {
          location: {pathname: `/customers/${organization.slug}`},
          route: '/customers/:orgId',
        },
        organization,
      });

      await openCustomerActions();
      renderGlobalModal();
      await userEvent.click(screen.getByText('Suspend Account'));

      await userEvent.click(screen.getByRole('radio', {name: /^Fraudulent/}));
      await userEvent.type(screen.getByRole('textbox', {name: 'TicketURL'}), 'abc');
      await userEvent.click(screen.getByRole('button', {name: 'Suspend Account'}));

      expect(await screen.findByText('Invalid ticket URL')).toBeInTheDocument();
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(apiMock).not.toHaveBeenCalled();
    });
  });
});

describe('Gift Categories Availability', () => {
  const {organization} = initializeOrg();
  const customSubscription = SubscriptionFixture({
    organization,
    planDetails: {
      ...SubscriptionFixture({organization}).planDetails,
      onDemandCategories: [
        DataCategory.ERRORS,
        DataCategory.PROFILE_DURATION,
        DataCategory.SEER_AUTOFIX,
        DataCategory.SEER_SCANNER,
      ],
      categories: [
        DataCategory.ERRORS,
        DataCategory.REPLAYS,
        DataCategory.PROFILE_DURATION,
        DataCategory.SPANS,
        DataCategory.SEER_AUTOFIX,
        DataCategory.SEER_SCANNER,
      ],
    },
    categories: {
      errors: MetricHistoryFixture({
        category: DataCategory.ERRORS,
        reserved: 50000,
        order: 1,
      }),
      replays: MetricHistoryFixture({
        category: DataCategory.REPLAYS,
        reserved: 50,
        order: 2,
      }),
      profileDuration: MetricHistoryFixture({
        category: DataCategory.PROFILE_DURATION,
        reserved: 0,
        order: 3,
      }),
      spans: MetricHistoryFixture({
        category: DataCategory.SPANS,
        reserved: -1, // Unlimited
        order: 4,
      }),
      seerAutofix: MetricHistoryFixture({
        category: DataCategory.SEER_AUTOFIX,
        reserved: 0,
        order: 5,
      }),
      seerScanner: MetricHistoryFixture({
        category: DataCategory.SEER_SCANNER,
        reserved: 0,
        order: 6,
      }),
    },
  });

  it('sets availability for every gift category', async () => {
    setUpMocks(organization, customSubscription);
    render(<CustomerDetails />, {
      initialRouterConfig: {
        location: {pathname: `/customers/${organization.slug}`},
        route: '/customers/:orgId',
      },
      organization,
    });
    await openCustomerActions();

    expect(screen.getByTestId(`gift-${DataCategory.REPLAYS}`)).not.toHaveAttribute(
      'aria-disabled'
    );
    expect(
      screen.getByTestId(`gift-${DataCategory.PROFILE_DURATION}`)
    ).not.toHaveAttribute('aria-disabled');
    expect(screen.getByTestId(`gift-${DataCategory.ERRORS}`)).not.toHaveAttribute(
      'aria-disabled'
    );
    expect(screen.getByTestId(`gift-${DataCategory.SPANS}`)).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(
      screen.queryByTestId(`gift-${DataCategory.PROFILE_DURATION_UI}`)
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId(`gift-${DataCategory.SEER_AUTOFIX}`)
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId(`gift-${DataCategory.SEER_SCANNER}`)
    ).not.toBeInTheDocument();
  });
});
