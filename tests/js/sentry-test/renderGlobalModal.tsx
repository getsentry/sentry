import {GlobalModal} from '@sentry/scraps/modal';

import {render, screen, waitFor, type RenderOptions} from './reactTestingLibrary';

export function renderGlobalModal(options?: RenderOptions) {
  const result = render(<GlobalModal />, options);

  /**
   * Helper that waits for the modal to be removed from the DOM. You may need to
   * wait for the modal to be removed to avoid any act warnings.
   */
  function waitForModalToHide() {
    return waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  }

  return {...result, waitForModalToHide};
}
