import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {DataCategory} from 'sentry/types/core';

import {SubscriptionStore} from 'getsentry/stores/subscriptionStore';

import {useMaxPickableDays} from './useMaxPickableDays';

describe('useMaxPickableDays', () => {
  describe('before the subscription loads', () => {
    beforeEach(() => {
      SubscriptionStore.init();
      MockApiClient.addMockResponse({
        url: `/customers/${OrganizationFixture().slug}/`,
        body: {},
        // Keep the request pending so the subscription stays unloaded.
        asyncDelay: new Promise(() => {}),
      });
    });

    afterEach(() => {
      jest.useRealTimers();
    });

    it('returns 90/90 for transactions', () => {
      const {result} = renderHookWithProviders(() =>
        useMaxPickableDays({dataCategories: [DataCategory.TRANSACTIONS]})
      );

      expect(result.current).toEqual({
        isLoading: true,
        maxPickableDays: 90,
        maxUpgradableDays: 90,
      });
    });

    it('returns 90/90 for replays', () => {
      const {result} = renderHookWithProviders(() =>
        useMaxPickableDays({dataCategories: [DataCategory.REPLAYS]})
      );

      expect(result.current).toEqual({
        isLoading: true,
        maxPickableDays: 90,
        maxUpgradableDays: 90,
      });
    });

    it('returns 30/90 for spans', () => {
      jest.useFakeTimers().setSystemTime(new Date(2026, 0, 1));
      const {result} = renderHookWithProviders(() =>
        useMaxPickableDays({dataCategories: [DataCategory.SPANS]})
      );

      expect(result.current).toEqual({
        isLoading: true,
        maxPickableDays: 30,
        maxUpgradableDays: 90,
        upsellFooter: expect.any(Object),
      });
    });

    it('returns 30/30 for tracemetrics', () => {
      const {result} = renderHookWithProviders(() =>
        useMaxPickableDays({dataCategories: [DataCategory.TRACE_METRICS]})
      );

      expect(result.current).toEqual({
        isLoading: true,
        defaultPeriod: '24h',
        maxPickableDays: 30,
        maxUpgradableDays: 30,
      });
    });

    it('returns 90/90 for tracemetrics with the 90-day range flag', () => {
      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.TRACE_METRICS]}),
        {organization: OrganizationFixture({features: ['tracemetrics-90-day-range']})}
      );

      expect(result.current).toEqual({
        isLoading: true,
        defaultPeriod: '24h',
        maxPickableDays: 90,
        maxUpgradableDays: 90,
      });
    });

    it('returns 30/30 days for logs', () => {
      const {result} = renderHookWithProviders(() =>
        useMaxPickableDays({
          dataCategories: [DataCategory.LOG_BYTE, DataCategory.LOG_ITEM],
        })
      );

      expect(result.current).toEqual({
        isLoading: true,
        defaultPeriod: '24h',
        maxPickableDays: 30,
        maxUpgradableDays: 30,
      });
    });

    it('returns 30/90 for many', () => {
      jest.useFakeTimers().setSystemTime(new Date(2026, 0, 1));
      const {result} = renderHookWithProviders(() =>
        useMaxPickableDays({
          dataCategories: [
            DataCategory.SPANS,
            DataCategory.SPANS_INDEXED,
            DataCategory.TRACE_METRICS,
            DataCategory.LOG_BYTE,
            DataCategory.LOG_ITEM,
          ],
        })
      );

      expect(result.current).toEqual({
        isLoading: true,
        maxPickableDays: 30,
        maxUpgradableDays: 90,
        upsellFooter: expect.any(Object),
      });
    });

    it('returns 30/30 for profiles', () => {
      const {result} = renderHookWithProviders(() =>
        useMaxPickableDays({
          dataCategories: [
            DataCategory.PROFILE_CHUNKS,
            DataCategory.PROFILE_CHUNKS_UI,
            DataCategory.PROFILE_DURATION,
            DataCategory.PROFILE_DURATION_UI,
          ],
        })
      );

      expect(result.current).toEqual({
        isLoading: true,
        maxPickableDays: 30,
        maxUpgradableDays: 30,
        defaultPeriod: '24h',
      });
    });

    it('stops loading once the subscription loads', () => {
      const organization = OrganizationFixture();
      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.TRANSACTIONS]}),
        {organization}
      );

      expect(result.current.isLoading).toBe(true);

      act(() =>
        SubscriptionStore.set(organization.slug, SubscriptionFixture({organization}))
      );

      expect(result.current).toEqual({
        isLoading: false,
        maxPickableDays: 30,
        maxUpgradableDays: 90,
      });
    });

    it('stops loading when the subscription request fails', async () => {
      const organization = OrganizationFixture();
      MockApiClient.addMockResponse({
        url: `/customers/${organization.slug}/`,
        statusCode: 500,
        body: {},
      });

      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.TRANSACTIONS]}),
        {organization}
      );

      expect(result.current.isLoading).toBe(true);
      await waitFor(() =>
        expect(result.current).toEqual({
          isLoading: false,
          maxPickableDays: 90,
          maxUpgradableDays: 90,
        })
      );
    });
  });

  describe('with subscription effective retentions', () => {
    const organization = OrganizationFixture();

    const subscription = SubscriptionFixture({
      organization,
      effectiveRetentions: {
        span: {standard: 90, downsampled: 396},
        traceMetric: {standard: 90, downsampled: 396},
      },
    });

    beforeEach(() => {
      SubscriptionStore.set(organization.slug, subscription);
    });

    afterEach(() => {
      jest.clearAllTimers();
    });

    it('returns 30/90 for transactions', () => {
      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.TRANSACTIONS]}),
        {organization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        maxPickableDays: 30,
        maxUpgradableDays: 90,
      });
    });

    it('returns 30/90 for replays', () => {
      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.REPLAYS]}),
        {organization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        maxPickableDays: 30,
        maxUpgradableDays: 90,
      });
    });

    it('returns 121/121 for spans on 2025/12/31', () => {
      jest.useFakeTimers().setSystemTime(new Date(2025, 11, 31));
      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.SPANS]}),
        {organization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        maxPickableDays: 121,
        maxUpgradableDays: 121,
        upsellFooter: expect.any(Object),
      });
    });

    it('returns 396/396 for spans on 2027/01/01', () => {
      jest.useFakeTimers().setSystemTime(new Date(2027, 0, 1));
      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.SPANS]}),
        {organization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        maxPickableDays: 396,
        maxUpgradableDays: 396,
        upsellFooter: expect.any(Object),
      });
    });

    it('returns 396/396 days for tracemetrics', () => {
      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.TRACE_METRICS]}),
        {organization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        defaultPeriod: '24h',
        maxPickableDays: 396,
        maxUpgradableDays: 396,
      });
    });

    it('returns 396/396 for tracemetrics with the 90-day range flag', () => {
      const flaggedOrganization = OrganizationFixture({
        features: ['tracemetrics-90-day-range'],
      });
      SubscriptionStore.set(
        flaggedOrganization.slug,
        SubscriptionFixture({...subscription, organization: flaggedOrganization})
      );

      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.TRACE_METRICS]}),
        {organization: flaggedOrganization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        defaultPeriod: '24h',
        maxPickableDays: 396,
        maxUpgradableDays: 396,
      });
    });

    it('returns 30/30 days for logs', () => {
      const {result} = renderHookWithProviders(
        () =>
          useMaxPickableDays({
            dataCategories: [DataCategory.LOG_BYTE, DataCategory.LOG_ITEM],
          }),
        {organization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        defaultPeriod: '24h',
        maxPickableDays: 30,
        maxUpgradableDays: 30,
      });
    });

    it('returns 396/396 for many without flag', () => {
      jest.useFakeTimers().setSystemTime(new Date(2027, 0, 1));
      const {result} = renderHookWithProviders(
        () =>
          useMaxPickableDays({
            dataCategories: [
              DataCategory.SPANS,
              DataCategory.SPANS_INDEXED,
              DataCategory.TRACE_METRICS,
              DataCategory.LOG_BYTE,
              DataCategory.LOG_ITEM,
            ],
          }),
        {organization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        maxPickableDays: 396,
        maxUpgradableDays: 396,
        upsellFooter: expect.any(Object),
      });
    });

    it('returns 90/90 for tracemetrics with the 90-day range flag and shorter retention', () => {
      const flaggedOrganization = OrganizationFixture({
        features: ['tracemetrics-90-day-range'],
      });
      SubscriptionStore.set(
        flaggedOrganization.slug,
        SubscriptionFixture({
          organization: flaggedOrganization,
          effectiveRetentions: {traceMetric: {standard: 30, downsampled: 30}},
        })
      );

      const {result} = renderHookWithProviders(
        () => useMaxPickableDays({dataCategories: [DataCategory.TRACE_METRICS]}),
        {organization: flaggedOrganization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        defaultPeriod: '24h',
        maxPickableDays: 90,
        maxUpgradableDays: 90,
      });
    });

    it('returns 30/90 for profiles', () => {
      const {result} = renderHookWithProviders(
        () =>
          useMaxPickableDays({
            dataCategories: [
              DataCategory.PROFILE_CHUNKS,
              DataCategory.PROFILE_CHUNKS_UI,
              DataCategory.PROFILE_DURATION,
              DataCategory.PROFILE_DURATION_UI,
            ],
          }),
        {organization}
      );

      expect(result.current).toEqual({
        isLoading: false,
        maxPickableDays: 30,
        maxUpgradableDays: 30,
        defaultPeriod: '24h',
      });
    });
  });
});
