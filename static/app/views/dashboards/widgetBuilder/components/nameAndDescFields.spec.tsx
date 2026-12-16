import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {setWindowLocation} from 'sentry-test/utils';

import {WidgetBuilderProvider} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';

import {WidgetBuilderNameAndDescription} from './nameAndDescFields';

describe('WidgetBuilder', () => {
  it('edits name and description', async () => {
    setWindowLocation('http://localhost/organizations/org-slug/dashboard/1/?project=-1');

    const {router} = render(
      <WidgetBuilderProvider>
        <WidgetBuilderNameAndDescription />
      </WidgetBuilderProvider>
    );

    await userEvent.type(await screen.findByRole('textbox', {name: 'Name'}), 'some name');

    // trigger blur
    await userEvent.tab();
    expect(router.location).toEqual(
      expect.objectContaining({query: expect.objectContaining({title: 'some name'})})
    );

    await userEvent.click(screen.getByRole('button', {name: 'Add Description'}));

    await userEvent.type(
      await screen.findByPlaceholderText('Description'),
      'some description'
    );

    // trigger blur
    await userEvent.tab();
    expect(router.location).toEqual(
      expect.objectContaining({
        query: expect.objectContaining({description: 'some description'}),
      })
    );
  });

  it('displays error', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderNameAndDescription
          error={{title: 'Title is required during creation.'}}
        />
      </WidgetBuilderProvider>
    );

    expect(
      await screen.findByText('Title is required during creation.')
    ).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'Name'})).toBeInvalid();
  });

  it('does not show the add description button for text widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderNameAndDescription />
      </WidgetBuilderProvider>,
      {
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {displayType: 'text'},
          },
        },
      }
    );

    expect(await screen.findByRole('textbox', {name: 'Name'})).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Add Description'})
    ).not.toBeInTheDocument();
  });
});
