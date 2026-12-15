import {OrganizationFixture} from 'sentry-fixture/organization';
import {ReplayListFixture} from 'sentry-fixture/replayList';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {replayListApiOptions} from 'sentry/utils/replays/replayListApiOptions';
import {useProjectSdkNeedsUpdate} from 'sentry/utils/useProjectSdkNeedsUpdate';
import {useAllMobileProj} from 'sentry/views/explore/replays/detail/useAllMobileProj';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';

import {ReplayIndexTable} from './replayIndexTable';

jest.mock('sentry/utils/useProjectSdkNeedsUpdate');
jest.mock('sentry/views/explore/replays/detail/useAllMobileProj');

describe('ReplayIndexTable', () => {
  const organization = OrganizationFixture();

  beforeEach(() => {
    jest
      .mocked(useProjectSdkNeedsUpdate)
      .mockReturnValue({isError: false, isFetching: false, needsUpdate: false, data: []});
    jest.mocked(useAllMobileProj).mockReturnValue({allMobileProj: false});
  });

  it('tells Seer which replays are selected', async () => {
    const replays = ReplayListFixture();
    let getLLMContext: ReturnType<typeof useLLMContext>['getLLMContext'] | undefined;
    function Component() {
      ({getLLMContext} = useLLMContext());
      return (
        <ReplayIndexTable
          error={null}
          hasMoreResults={false}
          isPending={false}
          queryKey={
            replayListApiOptions({
              options: {query: {}},
              organization,
              queryReferrer: 'replayList',
            }).queryKey
          }
          replays={replays}
          showDeadRageClickCards={false}
          showDeadRageClickCardsPlaceholder={false}
          widgetIsOpen={false}
        />
      );
    }
    const readSelection = () =>
      getLLMContext!().nodes.find(node => node.nodeType === 'selection')?.data;

    render(<Component />, {organization});
    expect(readSelection()).toBeUndefined();

    // The first checkbox is the header's select-all.
    await userEvent.click(screen.getAllByRole('checkbox')[1]!);

    await waitFor(() =>
      expect(readSelection()).toEqual(
        expect.objectContaining({
          itemType: 'replay',
          selectedCount: 1,
          allSelected: false,
          selectedItems: [expect.objectContaining({id: replays[0]!.id})],
        })
      )
    );
  });
});
