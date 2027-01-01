import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {ReplayListRecord} from 'sentry/types/replay';
import {RequestError} from 'sentry/utils/requestError/requestError';

import {DeleteReplays} from './deleteReplays';

const mockFetchMutation = jest.fn().mockResolvedValue({});

jest.mock('sentry/utils/queryClient', () => ({
  ...jest.requireActual('sentry/utils/queryClient'),
  get fetchMutation() {
    return mockFetchMutation;
  },
}));

function createReplay(overrides?: Partial<ReplayListRecord>): ReplayListRecord {
  return {
    id: 'a1',
    project_id: '2',
    has_viewed: false,
    is_archived: false,
    ...overrides,
  } as ReplayListRecord;
}

function rejectWith(responseJSON: Record<string, unknown>) {
  mockFetchMutation.mockRejectedValue(
    new RequestError('POST', '/delete/', new Error('Bad Request'), {
      getResponseHeader: () => null,
      responseJSON,
      responseText: JSON.stringify(responseJSON),
      status: 400,
      statusText: 'Bad Request',
    })
  );
}

function ExampleDeleteReplays({replay}: {replay: ReplayListRecord}) {
  return (
    <DeleteReplays
      queryOptions={{query: {statsPeriod: '90d'}}}
      replays={[replay]}
      selectedIds={[replay.id]}
    />
  );
}

describe('DeleteReplays', () => {
  const organization = OrganizationFixture({access: ['project:write']});
  const replay = createReplay();

  beforeEach(() => {
    jest.spyOn(toast, 'success').mockClear();
    jest.spyOn(toast, 'error').mockClear();
    ProjectsStore.reset();
    ProjectsStore.loadInitialData([ProjectFixture({id: '2', slug: 'proj-a'})]);
    mockFetchMutation.mockReset().mockResolvedValue({});
  });

  it('shows the returned range error when the request exceeds the 30 day limit', async () => {
    rejectWith({
      data: {non_field_errors: ['you cannot delete more than 30 days of data at a time']},
    });

    render(<ExampleDeleteReplays replay={replay} />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'Failed to delete replay: you cannot delete more than 30 days of data at a time'
      );
    });
  });

  it('shows the generic error when the response has no readable message', async () => {
    rejectWith({});

    render(<ExampleDeleteReplays replay={replay} />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('Failed to delete replay');
    });
  });
});
