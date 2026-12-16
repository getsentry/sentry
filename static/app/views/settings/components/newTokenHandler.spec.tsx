import {ApiTokenFixture} from 'sentry-fixture/apiToken';

import {act, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {displayNewToken} from './newTokenHandler';

describe('displayNewToken', () => {
  it('renders', async () => {
    renderGlobalModal();

    const callback = jest.fn();
    const token = ApiTokenFixture();

    act(() => displayNewToken(token.token, callback));

    expect(screen.getByLabelText('Generated token')).toHaveValue(token.token);
    await userEvent.click(screen.getByRole('button', {name: "I've saved it"}));
    expect(callback).toHaveBeenCalled();
  });
});
