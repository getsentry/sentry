import type {ComponentProps} from 'react';
import {Outlet} from 'react-router';
import {ConfigFixture} from 'sentry-fixture/config';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent, within} from 'sentry-test/reactTestingLibrary';

import {TimeRangeSelector} from 'sentry/components/timeRangeSelector';
import {translateSentryRoute} from 'sentry/router/translateSentryRoute';
import {ConfigStore} from 'sentry/stores/configStore';
import * as analytics from 'sentry/utils/analytics';

const organization = OrganizationFixture({features: ['open-membership']});

describe('TimeRangeSelector', () => {
  const onChange = jest.fn();

  function ExampleTimeRangeSelector(
    props: Partial<ComponentProps<typeof TimeRangeSelector>>
  ) {
    return <TimeRangeSelector showAbsolute showRelative onChange={onChange} {...props} />;
  }

  beforeEach(() => {
    ConfigStore.loadInitialData(
      ConfigFixture({
        user: UserFixture({
          options: {...UserFixture().options, timezone: 'America/New_York'},
        }),
      })
    );
    onChange.mockReset();
  });

  it('renders when given relative period', async () => {
    render(<ExampleTimeRangeSelector relative="9d" />);
    expect(await screen.findByRole('button', {name: '9D'})).toBeInTheDocument();
  });

  it('renders when given an invalid relative period', async () => {
    render(<TimeRangeSelector relative="1y" />, {organization});
    expect(
      await screen.findByRole('button', {name: 'Invalid Period'})
    ).toBeInTheDocument();
  });

  it('hides relative options', async () => {
    render(<ExampleTimeRangeSelector showRelative={false} start="0" end="0" />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));

    // Ensure none of the relative options are shown
    expect(screen.queryByRole('option', {name: 'Last 1 hour'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 24 hours'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 7 days'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 14 days'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 30 days'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 90 days'})).not.toBeInTheDocument();

    // Absolute selector is shown
    expect(screen.getByTestId('date-range')).toBeInTheDocument();
  });

  it('hides absolute selector', async () => {
    render(<ExampleTimeRangeSelector showAbsolute={false} />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));

    // Absolute option & selector are shown
    expect(screen.queryByRole('option', {name: 'Absolute date'})).not.toBeInTheDocument();
    expect(screen.queryByTestId('date-range')).not.toBeInTheDocument();
  });

  it('can select an absolute date range', async () => {
    render(<ExampleTimeRangeSelector />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));
    expect(screen.getByTestId('date-range')).toBeInTheDocument();

    expect(
      screen.getAllByRole('button', {
        name: /^Selected Range: Monday, October 2 to Monday, October 16, 2017/,
      })
    ).toHaveLength(2);
    expect(screen.getByRole('group', {name: 'Start time'})).toHaveAccessibleDescription(
      'Selected Time: 10:41 PM'
    );
    expect(screen.getByRole('group', {name: 'End time'})).toHaveAccessibleDescription(
      'Selected Time: 10:41 PM'
    );

    await userEvent.click(
      screen.getByRole('button', {name: /^Tuesday, October 3, 2017/})
    );
    await userEvent.click(
      screen.getByRole('button', {name: /^Wednesday, October 4, 2017/})
    );

    // Selecting new date range resets time inputs to start/end of day
    expect(screen.getByRole('group', {name: 'Start time'})).toHaveAccessibleDescription(
      'Selected Time: 12:00 AM'
    );
    expect(screen.getByRole('group', {name: 'End time'})).toHaveAccessibleDescription(
      'Selected Time: 11:59 PM'
    );

    // onChange is called after clicking Apply
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));
    expect(onChange).toHaveBeenLastCalledWith({
      relative: null,
      start: new Date('2017-10-03T00:00:00'), // local time
      end: new Date('2017-10-04T23:59:59'), // local time
      utc: false,
    });
  });

  it('can select an absolute range with utc enabled', async () => {
    render(<ExampleTimeRangeSelector utc />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));
    expect(await screen.findByTestId('date-range')).toBeInTheDocument();

    expect(
      screen.getAllByRole('button', {
        name: /Selected Range: Tuesday, October 3 to Tuesday, October 17, 2017/,
      })
    ).toHaveLength(2);
    expect(screen.getByRole('group', {name: 'Start time'})).toHaveAccessibleDescription(
      'Selected Time: 02:41 AM'
    );
    expect(screen.getByRole('group', {name: 'End time'})).toHaveAccessibleDescription(
      'Selected Time: 02:41 AM'
    );

    await userEvent.click(
      screen.getByRole('button', {name: /^Wednesday, October 4, 2017/})
    );
    await userEvent.click(
      screen.getByRole('button', {name: /^Thursday, October 5, 2017/})
    );

    // Selecting new date range resets time inputs to start/end of day
    expect(screen.getByRole('group', {name: 'Start time'})).toHaveAccessibleDescription(
      'Selected Time: 12:00 AM'
    );
    expect(screen.getByRole('group', {name: 'End time'})).toHaveAccessibleDescription(
      'Selected Time: 11:59 PM'
    );

    // onChange is called after clicking Apply
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));
    expect(onChange).toHaveBeenLastCalledWith({
      relative: null,
      start: new Date('2017-10-04T00:00:00Z'), // utc time
      end: new Date('2017-10-05T23:59:59Z'), // utc time
      utc: true,
    });
  });

  it('keeps time inputs focused and tracks changes with the route pattern', async () => {
    const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');
    render(<Outlet />, {
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/issues/123/events/abc/'},
        route: '/',
        children: [
          translateSentryRoute({
            path: '/organizations/:orgId/issues/:groupId/',
            children: [
              {
                children: [
                  {path: 'events/:eventId/', component: ExampleTimeRangeSelector},
                ],
              },
            ],
          }),
        ],
      },
    });

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));

    for (const name of ['Start time', 'End time']) {
      const hour = within(screen.getByRole('group', {name})).getByRole('spinbutton', {
        name: /hour/,
      });
      await userEvent.click(hour);
      await userEvent.keyboard('{ArrowDown}');
      expect(hour).toHaveFocus();
    }

    for (const fieldChanged of ['start', 'end']) {
      expect(trackAnalytics).toHaveBeenCalledWith(
        'dateselector.time_changed',
        expect.objectContaining({
          field_changed: fieldChanged,
          path: '/organizations/:orgId/issues/:groupId/events/:eventId/',
        })
      );
    }
  });

  it('switches from relative to absolute and then toggling UTC (starting with UTC)', async () => {
    render(<ExampleTimeRangeSelector relative="7d" utc />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));

    expect(screen.getByRole('group', {name: 'Start time'})).toHaveAccessibleDescription(
      'Selected Time: 02:41 AM'
    );
    expect(screen.getByRole('group', {name: 'End time'})).toHaveAccessibleDescription(
      'Selected Time: 02:41 AM'
    );

    await userEvent.click(screen.getByRole('radio', {name: 'EDT'}));

    // onChange is called after clicking Apply
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));
    expect(onChange).toHaveBeenLastCalledWith({
      relative: null,
      start: new Date('2017-10-10T02:41:20.000Z'),
      end: new Date('2017-10-17T02:41:20.000Z'),
      utc: false,
    });
  });

  it('switches from relative to absolute and then toggling UTC (starting with non-UTC)', async () => {
    render(<ExampleTimeRangeSelector relative="7d" utc={false} />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));

    expect(screen.getByRole('group', {name: 'Start time'})).toHaveAccessibleDescription(
      'Selected Time: 10:41 PM'
    );
    expect(screen.getByRole('group', {name: 'End time'})).toHaveAccessibleDescription(
      'Selected Time: 10:41 PM'
    );

    await userEvent.click(screen.getByRole('radio', {name: 'UTC'}));

    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));
    expect(onChange).toHaveBeenLastCalledWith({
      relative: null,
      start: new Date('2017-10-10T02:41:20.000Z'),
      end: new Date('2017-10-17T02:41:20.000Z'),
      utc: true,
    });
  });

  it('keeps the selected moments when switching between timezones', async () => {
    render(<ExampleTimeRangeSelector utc />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));
    await userEvent.click(
      screen.getByRole('button', {name: /^Wednesday, October 4, 2017/})
    );

    const startTime = screen.getByRole('group', {name: 'Start time'});
    expect(startTime).toHaveAccessibleDescription('Selected Time: 12:00 AM');

    await userEvent.click(screen.getByRole('radio', {name: 'EDT'}));
    expect(startTime).toHaveAccessibleDescription('Selected Time: 08:00 PM');
    expect(
      screen.getAllByRole('button', {
        name: /^Selected Range: Tuesday, October 3 to Wednesday, October 4, 2017/,
      })
    ).toHaveLength(2);

    await userEvent.click(screen.getByRole('radio', {name: 'UTC'}));
    expect(startTime).toHaveAccessibleDescription('Selected Time: 12:00 AM');

    await userEvent.click(screen.getByRole('radio', {name: 'EDT'}));
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));
    expect(onChange).toHaveBeenLastCalledWith({
      relative: null,
      start: new Date('2017-10-04T00:00:00Z'),
      end: new Date('2017-10-04T23:59:59Z'),
      utc: false,
    });
  });

  it('applies a one-day range after selecting a single day', async () => {
    render(<ExampleTimeRangeSelector utc />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));
    await userEvent.click(
      screen.getByRole('button', {name: /^Wednesday, October 4, 2017/})
    );
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

    expect(onChange).toHaveBeenLastCalledWith({
      relative: null,
      start: new Date('2017-10-04T00:00:00Z'),
      end: new Date('2017-10-04T23:59:59Z'),
      utc: true,
    });
  });

  it('can move the start time past the end time before changing the end time', async () => {
    render(
      <ExampleTimeRangeSelector
        utc
        start={new Date('2017-10-10T01:00:00Z')}
        end={new Date('2017-10-10T02:00:00Z')}
      />
    );

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: /Absolute date/}));

    const startTime = screen.getByRole('group', {name: 'Start time'});
    const endTime = screen.getByRole('group', {name: 'End time'});

    await userEvent.click(within(startTime).getByRole('spinbutton', {name: /hour/}));
    await userEvent.keyboard('3');
    expect(startTime).toBeInvalid();
    expect(screen.getByRole('button', {name: 'Apply'})).toBeDisabled();

    await userEvent.click(within(endTime).getByRole('spinbutton', {name: /hour/}));
    await userEvent.keyboard('4');
    expect(startTime).toBeValid();
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

    expect(onChange).toHaveBeenLastCalledWith({
      relative: null,
      start: new Date('2017-10-10T03:00:00Z'),
      end: new Date('2017-10-10T04:00:00Z'),
      utc: true,
    });
  });

  it('keeps the times when dates are typed', async () => {
    render(
      <ExampleTimeRangeSelector
        utc
        start={new Date('2017-10-10T01:00:00Z')}
        end={new Date('2017-10-11T02:00:00Z')}
      />
    );

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: /Absolute date/}));

    const startDate = screen.getByRole('group', {name: 'Start date'});
    const endDate = screen.getByRole('group', {name: 'End date'});

    await userEvent.click(within(startDate).getByRole('spinbutton', {name: /day/}));
    await userEvent.keyboard('12');
    expect(startDate).toBeInvalid();
    expect(screen.getByRole('button', {name: 'Apply'})).toBeDisabled();

    await userEvent.click(within(endDate).getByRole('spinbutton', {name: /day/}));
    await userEvent.keyboard('14');
    expect(startDate).toBeValid();
    expect(
      screen.getAllByRole('button', {
        name: /^Selected Range: Thursday, October 12 to Saturday, October 14, 2017/,
      })
    ).toHaveLength(2);
    await userEvent.click(screen.getByRole('button', {name: 'Apply'}));

    expect(onChange).toHaveBeenLastCalledWith({
      relative: null,
      start: new Date('2017-10-12T01:00:00Z'),
      end: new Date('2017-10-14T02:00:00Z'),
      utc: true,
    });
  });

  it('shows the month of a typed date', async () => {
    render(<ExampleTimeRangeSelector />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));

    const startDate = screen.getByRole('group', {name: 'Start date'});
    await userEvent.click(within(startDate).getByRole('spinbutton', {name: /month/}));
    await userEvent.keyboard('9');
    expect(screen.getByRole('grid', {name: 'September 2017'})).toBeInTheDocument();
  });

  it('cannot apply typed dates that are too far apart', async () => {
    render(<ExampleTimeRangeSelector maxDateRange={14} />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));

    const startDate = screen.getByRole('group', {name: 'Start date'});
    await userEvent.click(within(startDate).getByRole('spinbutton', {name: /month/}));
    await userEvent.keyboard('9');
    expect(startDate).toBeInvalid();
    expect(screen.getByRole('button', {name: 'Apply'})).toBeDisabled();
  });

  it('counts whole days toward the longest range', async () => {
    render(
      <ExampleTimeRangeSelector
        utc
        maxDateRange={3}
        start={new Date('2017-10-10T00:00:00Z')}
        end={new Date('2017-10-11T23:59:59Z')}
      />
    );

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: /Absolute date/}));

    const endDate = screen.getByRole('group', {name: 'End date'});
    await userEvent.click(within(endDate).getByRole('spinbutton', {name: /day/}));
    await userEvent.keyboard('13');
    expect(endDate).toBeInvalid();
    expect(screen.getByRole('button', {name: 'Apply'})).toBeDisabled();

    await userEvent.click(within(endDate).getByRole('spinbutton', {name: /day/}));
    await userEvent.keyboard('12');
    expect(endDate).toBeValid();
    expect(screen.getByRole('button', {name: 'Apply'})).toBeEnabled();
  });

  it('uses the default absolute date', async () => {
    render(
      <ExampleTimeRangeSelector
        defaultAbsolute={{
          start: new Date('2017-10-10T00:00:00.000Z'),
          end: new Date('2017-10-17T23:59:59.000Z'),
        }}
      />
    );

    await userEvent.click(screen.getByRole('button', {expanded: false}));
    await userEvent.click(screen.getByRole('option', {name: 'Absolute date'}));

    // Time inputs show local time
    expect(screen.getByRole('group', {name: 'Start time'})).toHaveAccessibleDescription(
      'Selected Time: 08:00 PM'
    );
    expect(screen.getByRole('group', {name: 'End time'})).toHaveAccessibleDescription(
      'Selected Time: 07:59 PM'
    );
  });

  it('can select arbitrary relative time ranges', async () => {
    render(<ExampleTimeRangeSelector />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));

    const input = screen.getByRole('searchbox');
    await userEvent.type(input, '5');

    // With just the number "5", all unit options should be present
    expect(screen.getByRole('option', {name: 'Last 5 minutes'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Last 5 hours'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Last 5 days'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Last 5 weeks'})).toBeInTheDocument();

    await userEvent.type(input, 'd');

    // With "5d", only "Last 5 days" should be shown
    expect(screen.getByRole('option', {name: 'Last 5 days'})).toBeInTheDocument();
    expect(
      screen.queryByRole('option', {name: 'Last 5 minutes'})
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 5 hours'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 5 weeks'})).not.toBeInTheDocument();

    await userEvent.type(input, 'ays');

    // "5days" Should still show "Last 5 days" option
    expect(screen.getByText('Last 5 days')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('option', {name: 'Last 5 days'}));
    expect(onChange).toHaveBeenLastCalledWith({
      relative: '5d',
      start: undefined,
      end: undefined,
    });
  });

  it('respects maxPickableDays for defaults', async () => {
    render(<ExampleTimeRangeSelector maxPickableDays={30} />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));

    expect(screen.queryByRole('option', {name: 'Last 90 days'})).not.toBeInTheDocument();
  });

  it('respects maxPickableDays for arbitrary time ranges', async () => {
    render(<ExampleTimeRangeSelector maxPickableDays={30} />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));

    const input = screen.getByRole('searchbox');
    await userEvent.type(input, '3');

    // With just the number "3", all unit options should be present
    expect(screen.getByRole('option', {name: 'Last 3 minutes'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Last 3 hours'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Last 3 days'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Last 3 weeks'})).toBeInTheDocument();

    await userEvent.type(input, '1');

    // With "31", days and weeks should not be suggested
    expect(screen.getByRole('option', {name: 'Last 31 minutes'})).toBeInTheDocument();
    expect(screen.getByRole('option', {name: 'Last 31 hours'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 31 days'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 31 weeks'})).not.toBeInTheDocument();

    await userEvent.type(input, 'd');

    // "31d" should return nothing
    expect(screen.getByText('No options found')).toBeInTheDocument();
  });

  it('cannot select arbitrary relative time ranges with disallowArbitraryRelativeRanges', async () => {
    render(<ExampleTimeRangeSelector disallowArbitraryRelativeRanges />);

    await userEvent.click(screen.getByRole('button', {expanded: false}));

    const input = screen.getByRole('searchbox');

    // Search filter still works normally
    await userEvent.type(input, '24');
    expect(screen.getByRole('option', {name: 'Last 24 hours'})).toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 1 hour'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 7 days'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 14 days'})).not.toBeInTheDocument();
    expect(screen.queryByRole('option', {name: 'Last 90 days'})).not.toBeInTheDocument();

    // But no arbitrary relative range will be suggested
    await userEvent.type(input, '5');
    expect(screen.getByText('No options found')).toBeInTheDocument();
  });
});
