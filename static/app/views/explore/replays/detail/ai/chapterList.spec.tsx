import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {ChapterList} from './chapterList';

it('links to the chapter time without losing the playlist', async () => {
  const query = {
    project: ['1', '2'],
    environment: ['prod', 'test'],
    referrer: 'issueReplays',
    playlistStart: '2026-01-01T00:00:00',
    playlistEnd: '2026-01-02T00:00:00',
    t: '12',
    t_main: 'ai',
  };
  render(
    <ChapterList
      timeRanges={[{period_title: 'First chapter', period_start: 2000, period_end: 3000}]}
    />,
    {initialRouterConfig: {location: {pathname: '/replays/id/', query}}}
  );

  await userEvent.click(screen.getByText('First chapter'));
  for (const tab of ['console', 'network']) {
    const {href} = screen.getByRole<HTMLAnchorElement>('link', {name: new RegExp(tab)});
    const {searchParams} = new URL(href);
    expect(searchParams.get('t_main')).toBe(tab);
    expect(searchParams.get('t')).toBe('2');
    expect(searchParams.getAll('project')).toEqual(query.project);
    expect(searchParams.getAll('environment')).toEqual(query.environment);
    expect(searchParams.get('referrer')).toBe(query.referrer);
    expect(searchParams.get('playlistStart')).toBe(query.playlistStart);
    expect(searchParams.get('playlistEnd')).toBe(query.playlistEnd);
  }
});
