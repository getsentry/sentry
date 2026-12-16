import {ApiTokenFixture} from 'sentry-fixture/apiToken';

import {act, renderGlobalModal, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {displayNewToken} from './newTokenHandler';

describe('displayNewToken', () => {
  it('renders', async () => {
    renderGlobalModal();

    const callback = jest.fn();
    const token = ApiTokenFixture();

    act(() => displayNewToken(token.token, callback));

    expect(screen.getByRole('dialog', {name: 'New token'})).toBeInTheDocument();
    expect(screen.getByLabelText('Generated token')).toHaveValue(token.token);
    await userEvent.click(screen.getByRole('button', {name: "I've saved it"}));
    expect(callback).toHaveBeenCalled();
  });
});
