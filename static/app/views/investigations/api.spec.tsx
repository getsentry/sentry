import {QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {act, renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {
  getInvestigationDetailQueryOptions,
  investigationListQueryOptions,
  updateInvestigationCache,
  useRenameInvestigationMutation,
} from './api';
import {InvestigationDetailFixture, InvestigationListItemFixture} from './fixtures';
import type {InvestigationDetail} from './types';

const organization = OrganizationFixture({slug: 'org-slug'});
const detailUrl = '/organizations/org-slug/notebooks/investigation-1/';

describe('useRenameInvestigationMutation', () => {
  it('renames with the caller’s version without the detail cached', async () => {
    const queryClient = makeTestQueryClient();
    const listOptions = investigationListQueryOptions({organizationSlug: 'org-slug'});
    const listItem = InvestigationListItemFixture({id: 'investigation-1', version: 4});
    queryClient.setQueryData(listOptions.queryKey, {headers: {}, json: [listItem]});
    const renameRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: InvestigationDetailFixture({title: 'Renamed', version: 5}),
    });

    const {result} = renderHookWithProviders(
      () => useRenameInvestigationMutation('org-slug'),
      {
        organization,
        additionalWrapper: ({children}) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      }
    );
    await act(() =>
      result.current.mutateAsync({
        investigation: {id: 'investigation-1', version: 4},
        title: 'Renamed',
      })
    );

    expect(renameRequest).toHaveBeenCalledWith(
      detailUrl,
      expect.objectContaining({
        method: 'PUT',
        data: {title: 'Renamed', notebookVersion: 4},
      })
    );
    expect(queryClient.getQueryData(listOptions.queryKey)?.json).toEqual([
      {...listItem, title: 'Renamed', version: 5},
    ]);
    expect(
      queryClient.getQueryData(
        getInvestigationDetailQueryOptions('org-slug', 'investigation-1').queryKey
      )
    ).toBeUndefined();
  });

  it('updates the cached detail and keeps newer block state', async () => {
    const queryClient = makeTestQueryClient();
    const detailOptions = getInvestigationDetailQueryOptions(
      'org-slug',
      'investigation-1'
    );
    const cached = InvestigationDetailFixture({version: 3});
    queryClient.setQueryData(detailOptions.queryKey, {headers: {}, json: cached});
    MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: InvestigationDetailFixture({title: 'Renamed', version: 2, blocks: []}),
    });

    const {result} = renderHookWithProviders(
      () => useRenameInvestigationMutation('org-slug'),
      {
        organization,
        additionalWrapper: ({children}) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      }
    );
    await act(() =>
      result.current.mutateAsync({
        investigation: {id: 'investigation-1', version: 1},
        title: 'Renamed',
      })
    );

    expect(queryClient.getQueryData(detailOptions.queryKey)?.json).toEqual({
      ...cached,
      title: 'Renamed',
      version: 3,
    });
  });

  it('sends the cached detail’s version when it is newer than the one passed in', async () => {
    const queryClient = makeTestQueryClient();
    queryClient.setQueryData(
      getInvestigationDetailQueryOptions('org-slug', 'investigation-1').queryKey,
      {headers: {}, json: InvestigationDetailFixture({version: 6})}
    );
    const renameRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: InvestigationDetailFixture({title: 'Renamed', version: 7}),
    });

    const {result} = renderHookWithProviders(
      () => useRenameInvestigationMutation('org-slug'),
      {
        organization,
        additionalWrapper: ({children}) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      }
    );
    await act(() =>
      result.current.mutateAsync({
        investigation: {id: 'investigation-1', version: 4},
        title: 'Renamed',
      })
    );

    expect(renameRequest).toHaveBeenCalledWith(
      detailUrl,
      expect.objectContaining({data: {title: 'Renamed', notebookVersion: 6}})
    );
  });

  it('leaves the caches alone when the rename fails', async () => {
    const queryClient = makeTestQueryClient();
    const listOptions = investigationListQueryOptions({organizationSlug: 'org-slug'});
    const listItem = InvestigationListItemFixture({id: 'investigation-1'});
    queryClient.setQueryData(listOptions.queryKey, {headers: {}, json: [listItem]});
    MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      statusCode: 409,
      body: {detail: 'Notebook version mismatch.'},
    });

    const {result} = renderHookWithProviders(
      () => useRenameInvestigationMutation('org-slug'),
      {
        organization,
        additionalWrapper: ({children}) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      }
    );
    await act(() =>
      expect(
        result.current.mutateAsync({
          investigation: {id: 'investigation-1', version: 3},
          title: 'Renamed',
        })
      ).rejects.toMatchObject({status: 409})
    );

    expect(queryClient.getQueryData(listOptions.queryKey)?.json).toEqual([listItem]);
  });

  it('refreshes the investigation after a version conflict', async () => {
    const queryClient = makeTestQueryClient();
    const listOptions = investigationListQueryOptions({organizationSlug: 'org-slug'});
    const detailOptions = getInvestigationDetailQueryOptions(
      'org-slug',
      'investigation-1'
    );
    queryClient.setQueryData(listOptions.queryKey, {
      headers: {},
      json: [InvestigationListItemFixture({id: 'investigation-1'})],
    });
    queryClient.setQueryData(detailOptions.queryKey, {
      headers: {},
      json: InvestigationDetailFixture({version: 3}),
    });
    MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      statusCode: 409,
      body: {detail: 'Notebook version mismatch.'},
    });

    const {result} = renderHookWithProviders(
      () => useRenameInvestigationMutation('org-slug'),
      {
        organization,
        additionalWrapper: ({children}) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      }
    );
    await act(() =>
      expect(
        result.current.mutateAsync({
          investigation: {id: 'investigation-1', version: 3},
          title: 'Renamed',
        })
      ).rejects.toMatchObject({status: 409})
    );

    expect(queryClient.getQueryState(detailOptions.queryKey)?.isInvalidated).toBe(true);
    expect(queryClient.getQueryState(listOptions.queryKey)?.isInvalidated).toBe(true);
  });
});

const cachedInvestigation: InvestigationDetail = {
  blockCount: 1,
  createdBy: '1',
  dateCreated: '2026-08-13T20:00:00Z',
  dateUpdated: '2026-08-13T21:00:00Z',
  id: 'investigation-1',
  isFavorited: false,
  sourceType: 'manual',
  status: 'active',
  summary: null,
  summaryDescription: null,
  title: 'Investigate database latency',
  version: 1,
};

describe('updateInvestigationCache', () => {
  it('immutably updates the response JSON and preserves headers', () => {
    const queryClient = makeTestQueryClient();
    const options = getInvestigationDetailQueryOptions('org-slug', 'investigation-1');
    const cachedResponse = {headers: {Link: 'preserved'}, json: cachedInvestigation};
    queryClient.setQueryData(options.queryKey, cachedResponse);

    updateInvestigationCache(queryClient, 'org-slug', 'investigation-1', current => ({
      ...current,
      isFavorited: true,
    }));

    const updatedResponse = queryClient.getQueryData(options.queryKey);
    expect(updatedResponse).toEqual({
      headers: {Link: 'preserved'},
      json: {...cachedInvestigation, isFavorited: true},
    });
    expect(updatedResponse).not.toBe(cachedResponse);
    expect(updatedResponse?.headers).toBe(cachedResponse.headers);
    expect(updatedResponse?.json).not.toBe(cachedInvestigation);
  });

  it('does not seed a partial investigation when the query is not cached', () => {
    const queryClient = makeTestQueryClient();
    const options = getInvestigationDetailQueryOptions('org-slug', 'investigation-1');
    const update = jest.fn(<T,>(current: T) => current);

    updateInvestigationCache(queryClient, 'org-slug', 'investigation-1', update);

    expect(queryClient.getQueryData(options.queryKey)).toBeUndefined();
    expect(update).not.toHaveBeenCalled();
  });

  it('updates the investigation in every cached list page', () => {
    const queryClient = makeTestQueryClient();
    const other = InvestigationListItemFixture({id: 'investigation-2', title: 'Other'});
    const listItem = InvestigationListItemFixture({
      id: 'investigation-1',
      title: 'Investigate database latency',
    });
    const allOptions = investigationListQueryOptions({organizationSlug: 'org-slug'});
    const searchOptions = investigationListQueryOptions({
      organizationSlug: 'org-slug',
      query: 'latency',
    });
    queryClient.setQueryData(allOptions.queryKey, {
      headers: {Link: 'preserved'},
      json: [listItem, other],
    });
    queryClient.setQueryData(searchOptions.queryKey, {headers: {}, json: [listItem]});

    updateInvestigationCache(queryClient, 'org-slug', 'investigation-1', current => ({
      ...current,
      title: 'Renamed',
    }));

    expect(queryClient.getQueryData(allOptions.queryKey)).toEqual({
      headers: {Link: 'preserved'},
      json: [{...listItem, title: 'Renamed'}, other],
    });
    expect(queryClient.getQueryData(allOptions.queryKey)?.json[1]).toBe(other);
    expect(queryClient.getQueryData(searchOptions.queryKey)?.json).toEqual([
      {...listItem, title: 'Renamed'},
    ]);
  });
});
