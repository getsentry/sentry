import {GroupFixture} from 'sentry-fixture/group';

import {act, cleanup, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {makeClosableHeader, ModalBody, ModalFooter} from '@sentry/scraps/modal';

import {MergeIssueModal} from './mergeIssueModal';

jest.unmock('@tanstack/react-pacer');

describe('MergeIssueModal', () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });

  afterEach(() => {
    try {
      cleanup();
      jest.runOnlyPendingTimers();
    } finally {
      jest.useRealTimers();
    }
  });

  it('disables merging as soon as the input changes, before the next lookup', async () => {
    const user = userEvent.setup({advanceTimers: jest.advanceTimersByTime});
    const closeModal = jest.fn();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/shortids/42/',
      body: {group: GroupFixture({id: '42', shortId: 'WEB-2'})},
    });
    const nextLookup = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/shortids/420/',
      statusCode: 404,
    });

    render(
      <MergeIssueModal
        Header={makeClosableHeader(closeModal)}
        Body={ModalBody}
        Footer={ModalFooter}
        closeModal={closeModal}
        issue={GroupFixture({id: '1', shortId: 'WEB-1'})}
        onMerge={jest.fn()}
      />
    );

    const input = screen.getByRole('textbox', {name: 'Merge with'});
    const merge = screen.getByRole('button', {name: 'Merge'});
    await user.click(input);
    await user.paste('https://org-slug.sentry.io/issues/42');
    await act(() => jest.advanceTimersByTimeAsync(250));
    expect(await screen.findByText('WEB-2')).toBeInTheDocument();
    expect(merge).not.toHaveAttribute('aria-disabled', 'true');

    await user.type(input, '0');
    expect(screen.queryByText('WEB-2')).not.toBeInTheDocument();
    expect(merge).toHaveAttribute('aria-disabled', 'true');
    expect(nextLookup).not.toHaveBeenCalled();

    await act(() => jest.advanceTimersByTimeAsync(250));
    expect(await screen.findByText(/Could not find this issue/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', {name: 'Cancel'}));
    expect(closeModal).toHaveBeenCalled();
  });
});
