import {act, screen} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {openModal} from '@sentry/scraps/modal';

import {CreateNewIntegrationModal} from './createNewIntegrationModal';

describe('CreateNewIntegrationModal', () => {
  it('offers starting from scratch', () => {
    renderGlobalModal();

    act(() => openModal(modalProps => <CreateNewIntegrationModal {...modalProps} />));

    expect(screen.getByText('Internal Integration')).toBeInTheDocument();
    expect(screen.getByText('Public Integration')).toBeInTheDocument();

    const buttons = screen.getAllByRole('button', {name: 'Get started'});
    expect(buttons[0]).toHaveAttribute(
      'href',
      '/settings/org-slug/developer-settings/new-internal/'
    );
    expect(buttons[1]).toHaveAttribute(
      'href',
      '/settings/org-slug/developer-settings/new-public/'
    );
  });

  it('offers visible creation templates', () => {
    renderGlobalModal();

    act(() => openModal(modalProps => <CreateNewIntegrationModal {...modalProps} />));

    expect(screen.getByText('Templates')).toBeInTheDocument();
    expect(screen.getByText('Trigger a Claude routine')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Use template'})).toHaveAttribute(
      'href',
      '/settings/org-slug/developer-settings/new-internal/?template=claude-routine&referrer=new_integration_modal'
    );
  });
});
