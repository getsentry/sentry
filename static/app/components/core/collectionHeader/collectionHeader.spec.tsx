import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {CollectionHeader} from '@sentry/scraps/collectionHeader';

describe('CollectionHeader', () => {
  it('renders route tabs and a primary action without search or filters', () => {
    render(
      <CollectionHeader
        label="Automation controls"
        tabs={{
          type: 'links',
          activeKey: 'automations',
          items: [
            {key: 'automations', label: 'Automations', to: '/seer/automations/'},
            {key: 'runs', label: 'Runs', to: '/seer/automations/runs/'},
          ],
        }}
        primaryAction={{
          type: 'link',
          label: 'Create automation',
          to: '/seer/automations/new/',
        }}
      />
    );

    const header = within(screen.getByRole('region', {name: 'Automation controls'}));
    expect(header.getByRole('tab', {name: 'Automations'})).toHaveAttribute(
      'aria-selected',
      'true'
    );
    expect(header.getByRole('tab', {name: 'Runs'})).toHaveAttribute(
      'href',
      '/seer/automations/runs/'
    );
    expect(header.getByRole('button', {name: 'Create automation'})).toHaveAttribute(
      'href',
      '/seer/automations/new/'
    );
  });

  it('submits the entered text and dispatches the primary action', async () => {
    const onSearch = jest.fn();
    const onPress = jest.fn();

    render(
      <CollectionHeader
        label="Collection controls"
        search={{type: 'text', query: '', placeholder: 'Search items', onSearch}}
        primaryAction={{type: 'button', label: 'Create item', onPress}}
      />
    );

    const header = within(screen.getByRole('region', {name: 'Collection controls'}));
    await userEvent.type(
      header.getByRole('textbox', {name: 'Search items'}),
      'test{Enter}'
    );
    expect(onSearch).toHaveBeenCalledWith('test');

    await userEvent.click(header.getByRole('button', {name: 'Create item'}));
    expect(onPress).toHaveBeenCalledTimes(1);
  });
});
