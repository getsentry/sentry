import {useState} from 'react';
import {UserFixture} from 'sentry-fixture/user';

import {act, fireEvent, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {DateTimeProvider} from '@sentry/scraps/dateTime';

import {ConfigStore} from 'sentry/stores/configStore';

import type {DateRange} from './types';
import {DatePicker, DateRangePicker, TimeField, TimezoneControl} from '.';

const onChange = jest.fn();

beforeEach(() => {
  onChange.mockReset();
});

describe('DatePicker', () => {
  it('selects a day with the keyboard', async () => {
    render(<DatePicker date={new Date(2017, 9, 17)} onChange={onChange} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Next'}));
    expect(screen.getByRole('grid', {name: 'November 2017'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Previous'}));

    act(() => screen.getByRole('button', {name: 'Sunday, October 1, 2017'}).focus());
    await userEvent.keyboard('{ArrowDown}{ArrowRight}{Enter}');

    expect(onChange).toHaveBeenCalledWith(new Date(2017, 9, 9));
  });

  it('shows the month of a new date', async () => {
    const {rerender} = render(
      <DatePicker date={new Date(2017, 9, 17)} onChange={onChange} />
    );
    expect(await screen.findByRole('grid', {name: 'October 2017'})).toBeInTheDocument();

    rerender(<DatePicker date={new Date(2015, 2, 4)} onChange={onChange} />);
    expect(screen.getByRole('grid', {name: 'March 2015'})).toBeInTheDocument();
  });

  it('only offers months and years between the min and max date', async () => {
    render(
      <DatePicker
        date={new Date(2018, 0, 5)}
        minDate={new Date(2017, 9, 20)}
        maxDate={new Date(2018, 0, 10)}
        onChange={onChange}
      />
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Year: 2018'}));
    expect(screen.getAllByRole('option')).toHaveLength(2);
    await userEvent.click(screen.getByRole('option', {name: '2017'}));

    // The same day in 2017 is before the min date
    expect(screen.getByRole('grid', {name: 'October 2017'})).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Previous'})).toBeDisabled();
    expect(
      screen.getByRole('button', {name: 'Thursday, October 19, 2017'})
    ).toHaveAttribute('aria-disabled', 'true');

    await userEvent.click(screen.getByRole('button', {name: 'Month: October'}));
    expect(screen.getByRole('option', {name: 'September'})).toHaveAttribute(
      'aria-disabled',
      'true'
    );
  });
});

function RangePicker(props: {maxDate?: Date; maxDateRange?: number; range?: DateRange}) {
  const [range, setRange] = useState(
    props.range ?? {startDate: new Date(2017, 9, 10), endDate: new Date(2017, 9, 10)}
  );
  return (
    <DateRangePicker
      {...range}
      maxDate={props.maxDate}
      maxDateRange={props.maxDateRange}
      onChange={newRange => {
        setRange(newRange);
        onChange(newRange);
      }}
    />
  );
}

describe('DateRangePicker', () => {
  it('reports the first day as a one-day range until the last day is selected', async () => {
    render(<RangePicker />);

    await userEvent.click(
      await screen.findByRole('button', {name: 'Friday, October 20, 2017'})
    );
    expect(onChange).toHaveBeenLastCalledWith({
      startDate: new Date(2017, 9, 20),
      endDate: new Date(2017, 9, 20),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Monday, October 16, 2017'}));
    expect(onChange).toHaveBeenLastCalledWith({
      startDate: new Date(2017, 9, 16),
      endDate: new Date(2017, 9, 20),
    });
  });

  it('limits the range only after the first day is selected', async () => {
    render(<RangePicker maxDateRange={3} />);

    // Further than 3 days from the selected range, but it starts a new range
    const firstDay = await screen.findByRole('button', {
      name: 'Friday, October 20, 2017',
    });
    expect(firstDay).not.toHaveAttribute('aria-disabled');
    await userEvent.click(firstDay);

    expect(
      screen.getByRole('button', {name: /^Monday, October 23, 2017/})
    ).not.toHaveAttribute('aria-disabled');
    expect(
      screen.getByRole('button', {name: 'Tuesday, October 24, 2017'})
    ).toHaveAttribute('aria-disabled', 'true');
  });
});

describe('TimeField', () => {
  it('follows the 24-hour clock preference', async () => {
    const user = UserFixture();
    ConfigStore.set('user', {...user, options: {...user.options, clock24Hours: true}});

    render(<TimeField aria-label="Time" value="21:30" onChange={onChange} />);
    expect(await screen.findByRole('group', {name: 'Time'})).toHaveAccessibleDescription(
      'Selected Time: 21:30'
    );

    ConfigStore.set('user', user);
  });

  it('restores the time when an incomplete time loses focus', async () => {
    render(<TimeField aria-label="Time" value="09:30" onChange={onChange} />);

    const hour = await screen.findByRole('spinbutton', {name: /hour/});
    await userEvent.click(hour);
    await userEvent.keyboard('{Backspace}');
    expect(hour).toHaveAttribute('aria-valuetext', 'Empty');

    await userEvent.tab({shift: true});
    expect(hour).toHaveAttribute('aria-valuetext', '9 AM');
    expect(onChange).not.toHaveBeenCalled();
  });
});

describe('TimezoneControl', () => {
  it('names the timezone of the user for the date', async () => {
    const {rerender} = render(
      <DateTimeProvider value={{timezone: 'America/New_York'}}>
        <TimezoneControl
          date={new Date('2017-10-17T00:00:00Z')}
          utc
          onChange={onChange}
        />
      </DateTimeProvider>
    );
    expect(screen.getByRole('radio', {name: 'UTC'})).toBeChecked();
    await userEvent.click(screen.getByRole('radio', {name: 'EDT'}));
    expect(onChange).toHaveBeenCalledWith(false);

    rerender(
      <DateTimeProvider value={{timezone: 'America/New_York'}}>
        <TimezoneControl
          date={new Date('2017-12-17T00:00:00Z')}
          utc
          onChange={onChange}
        />
      </DateTimeProvider>
    );
    expect(screen.getByRole('radio', {name: 'EST'})).toBeInTheDocument();
  });

  it('has nothing to switch when the user uses UTC', () => {
    render(
      <DateTimeProvider value={{timezone: 'UTC'}}>
        <TimezoneControl date={new Date()} utc onChange={onChange} />
      </DateTimeProvider>
    );
    expect(screen.getByText('UTC')).toBeInTheDocument();
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
  });
});

describe('on touch devices', () => {
  const originalMatchMedia = window.matchMedia;

  beforeEach(() => {
    window.matchMedia = (media: string) => ({
      matches: media === '(pointer: coarse)',
      media,
      onchange: null,
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
      addListener: jest.fn(),
      removeListener: jest.fn(),
      dispatchEvent: jest.fn(),
    });
  });

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
  });

  it('uses a native date input', () => {
    render(<DatePicker date={new Date(2017, 9, 17)} onChange={onChange} />);

    const input = screen.getByLabelText('Date');
    expect(input).toHaveAttribute('type', 'date');
    expect(input).toHaveValue('2017-10-17');
    fireEvent.change(input, {target: {value: '2017-10-20'}});
    expect(onChange).toHaveBeenCalledWith(new Date(2017, 9, 20));
  });

  it('keeps the previous value when a native input is cleared', () => {
    render(<TimeField aria-label="Time" value="09:30" onChange={onChange} />);

    const input = screen.getByLabelText('Time');
    expect(input).toHaveAttribute('type', 'time');
    fireEvent.change(input, {target: {value: ''}});
    fireEvent.blur(input);
    expect(input).toHaveValue('09:30');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('keeps the range in order, within the max range, and before the max date', () => {
    render(<RangePicker maxDate={new Date(2017, 9, 25)} maxDateRange={7} />);

    const start = screen.getByLabelText('Start date');
    const end = screen.getByLabelText('End date');

    fireEvent.change(start, {target: {value: '2017-10-15'}});
    fireEvent.blur(start);
    expect(end).toHaveValue('2017-10-15');

    fireEvent.change(end, {target: {value: '2017-10-24'}});
    fireEvent.blur(end);
    expect(start).toHaveValue('2017-10-17');

    // Some platform pickers let people select days after the max date
    fireEvent.change(end, {target: {value: '2017-10-30'}});
    fireEvent.blur(end);
    expect(end).toHaveValue('2017-10-25');
    expect(start).toHaveValue('2017-10-18');
  });
});
