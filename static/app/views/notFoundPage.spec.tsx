import {render, screen} from 'sentry-test/reactTestingLibrary';

import {SettingsBreadcrumbsContext} from './settings/components/settingsBreadcrumb/context';
import {NotFoundPage} from './notFoundPage';

describe('NotFoundPage', () => {
  it('names the missing page and links to its parent', () => {
    render(
      <NotFoundPage
        title="Unknown Replay"
        parent="Replays"
        returnTo={{label: 'Go to replays', to: '/replays/'}}
      />
    );

    expect(
      screen.getByRole('heading', {name: 'Unknown Replay', level: 1})
    ).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Replays'})).toHaveAttribute(
      'href',
      '/replays/'
    );
  });

  it('uses the settings parents when none is given', () => {
    render(
      <SettingsBreadcrumbsContext
        value={[{type: 'link', label: 'Teams', to: '/settings/org-slug/teams/'}]}
      >
        <NotFoundPage title="Unknown Team" />
      </SettingsBreadcrumbsContext>
    );

    expect(screen.getByRole('link', {name: 'Teams'})).toHaveAttribute(
      'href',
      '/settings/org-slug/teams/'
    );
  });
});
