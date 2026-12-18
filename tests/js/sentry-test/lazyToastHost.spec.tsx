import {act, render, screen} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

describe('LazyToastHost', () => {
  it('mounts the toast provider when the first toast is shown', async () => {
    render(<div />);
    const toasterBeforeToast = screen.queryByRole('region', {name: /Notifications/});

    act(() => void toast.success('Saved'));

    expect(toasterBeforeToast).not.toBeInTheDocument();
    expect(await screen.findByText('Saved')).toBeInTheDocument();
  });
});
