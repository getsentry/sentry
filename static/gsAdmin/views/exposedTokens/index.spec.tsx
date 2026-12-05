import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {ExposedTokens} from 'admin/views/exposedTokens';

const REVOKE_URL = '/internal/security/exposed-tokens/revoke/';
const NOTICES_URL = '/internal/security/exposed-tokens/notices/';
const PLAINTEXT = 'sntrys_eyJ0ZXN0IjoxfQ==_secret';

describe('ExposedTokens', () => {
  it('dry runs, revokes and notifies without sending plaintext', async () => {
    const revoke = MockApiClient.addMockResponse({
      url: REVOKE_URL,
      method: 'POST',
      body: {
        results: [
          {outcome: 'revoked', tokenType: 'sntrys_', organizationId: 1, cell: 'us'},
        ],
      },
    });
    const notices = MockApiClient.addMockResponse({
      url: NOTICES_URL,
      method: 'POST',
      body: {sent: 1, noRecipients: 0, failed: 0},
    });

    render(<ExposedTokens />);
    renderGlobalModal();

    await userEvent.type(screen.getByLabelText('Reference (ticket key)'), 'SEC-1');
    await userEvent.upload(
      screen.getByLabelText('Token file'),
      new File([`${PLAINTEXT}\n`], 'tokens.txt', {type: 'text/plain'})
    );
    expect(
      await screen.findByText('tokens.txt: 1 unique token(s) found')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Revoke'})).toBeDisabled();

    await userEvent.click(screen.getByRole('button', {name: 'Dry run'}));
    expect(
      await screen.findByText('Dry run: 1 of 1 token(s) processed')
    ).toBeInTheDocument();
    expect(revoke).toHaveBeenLastCalledWith(
      REVOKE_URL,
      expect.objectContaining({
        data: expect.objectContaining({reference: 'SEC-1', dry_run: true}),
      })
    );
    expect(JSON.stringify(revoke.mock.calls)).not.toContain('secret');

    await userEvent.click(screen.getByRole('button', {name: 'Revoke'}));
    await userEvent.click(await screen.findByTestId('confirm-button'));
    await waitFor(() =>
      expect(revoke).toHaveBeenLastCalledWith(
        REVOKE_URL,
        expect.objectContaining({data: expect.objectContaining({dry_run: false})})
      )
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Send notices'}));
    await userEvent.click(await screen.findByTestId('confirm-button'));
    expect(await screen.findByText(/Sent 1 notice\(s\)/)).toBeInTheDocument();
    expect(notices).toHaveBeenCalledWith(
      NOTICES_URL,
      expect.objectContaining({data: {reference: 'SEC-1', dry_run: false}})
    );
  });
});
