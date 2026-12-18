import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ProjectAvatar} from '@sentry/scraps/avatar';

describe('ProjectAvatar', () => {
  it('shows the platform name on hover', async () => {
    render(<ProjectAvatar project={{slug: 'my-project', platform: 'python-django'}} />);

    await userEvent.hover(screen.getByTestId('platform-icon-python-django'));

    expect(await screen.findByText('Django')).toBeInTheDocument();
  });

  it('shows a tooltip passed by the caller instead of the platform name', async () => {
    render(
      <ProjectAvatar
        project={{slug: 'my-project', platform: 'python-django'}}
        hasTooltip
        tooltip="my-project"
      />
    );

    await userEvent.hover(screen.getByTestId('platform-icon-python-django'));

    expect(await screen.findByText('my-project')).toBeInTheDocument();
    expect(screen.queryByText('Django')).not.toBeInTheDocument();
  });

  it('shows no tooltip when the caller opts out', async () => {
    render(
      <ProjectAvatar
        project={{slug: 'my-project', platform: 'python-django'}}
        hasTooltip={false}
      />
    );

    await userEvent.hover(screen.getByTestId('platform-icon-python-django'));

    expect(screen.queryByText('Django')).not.toBeInTheDocument();
  });
});
