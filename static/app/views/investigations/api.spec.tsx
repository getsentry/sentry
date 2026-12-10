import {QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {act, renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {
  getInvestigationDetailQueryOptions,
  investigationListQueryOptions,
  useRenameInvestigationMutation,
} from './api';
import {InvestigationDetailFixture, InvestigationListItemFixture} from './fixtures';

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
    const onError = jest.fn();

    const {result} = renderHookWithProviders(
      () => useRenameInvestigationMutation('org-slug', {onError}),
      {
        organization,
        additionalWrapper: ({children}) => (
          <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
        ),
      }
    );
    await act(async () => {
      await result.current
        .mutateAsync({
          investigation: {id: 'investigation-1', version: 3},
          title: 'Renamed',
        })
        .catch(() => {});
    });

    expect(onError).toHaveBeenCalledWith(
      expect.objectContaining({status: 409}),
      {investigation: {id: 'investigation-1', version: 3}, title: 'Renamed'},
      undefined,
      expect.anything()
    );
    expect(queryClient.getQueryData(listOptions.queryKey)?.json).toEqual([listItem]);
  });
});
