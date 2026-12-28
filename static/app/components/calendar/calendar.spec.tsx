import {type ComponentProps, useState} from 'react';
import {Temporal} from '@js-temporal/polyfill';

import {
  act,
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {DateTimeProvider} from '@sentry/scraps/dateTime';

import {TimePicker} from './timePicker';
import type {DateRange} from './types';
import {DateField, DatePicker, DateRangePicker, TimeField, TimezoneControl} from '.';

const day = (date: string) => Temporal.PlainDate.from(date);

const onChange = jest.fn();
// Jest treats all Temporal objects as equal, so compare strings
const reportDay = (date: Temporal.PlainDate) => onChange(date.toString());
const navigatorLanguage = jest.spyOn(navigator, 'language', 'get');

beforeEach(() => {
  navigatorLanguage.mockReturnValue('en-US');
  onChange.mockReset();
});

describe('DatePicker', () => {
  it('selects a day with the keyboard', async () => {
    render(<DatePicker date={day('2017-10-17')} onChange={reportDay} />);

    await userEvent.click(await screen.findByRole('button', {name: 'Next'}));
    expect(screen.getByRole('grid', {name: 'November 2017'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Previous'}));

    act(() => screen.getByRole('button', {name: 'Sunday, October 1, 2017'}).focus());
    await userEvent.keyboard('{ArrowDown}{ArrowRight}{Enter}');

    expect(onChange).toHaveBeenCalledWith('2017-10-09');
  });

  it('shows the month of a new date', async () => {
    const {rerender} = render(
      <DatePicker date={day('2017-10-17')} onChange={reportDay} />
    );
    expect(await screen.findByRole('grid', {name: 'October 2017'})).toBeInTheDocument();

    rerender(<DatePicker date={day('2015-03-04')} onChange={reportDay} />);
    expect(screen.getByRole('grid', {name: 'March 2015'})).toBeInTheDocument();
  });

  it('only offers months and years between the min and max date', async () => {
    render(
      <DatePicker
        date={day('2018-01-05')}
        minDate={day('2017-10-20')}
        maxDate={day('2018-01-10')}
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

function RangePicker(props: {
  maxDate?: Temporal.PlainDate;
  maxDateRange?: number;
  range?: DateRange;
}) {
  const [range, setRange] = useState(
    props.range ?? {startDate: day('2017-10-10'), endDate: day('2017-10-10')}
  );
  return (
    <DateRangePicker
      {...range}
      maxDate={props.maxDate}
      maxDateRange={props.maxDateRange}
      onChange={newRange => {
        setRange(newRange);
        onChange(`${newRange.startDate}/${newRange.endDate}`);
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
    expect(onChange).toHaveBeenLastCalledWith('2017-10-20/2017-10-20');

    await userEvent.click(screen.getByRole('button', {name: 'Monday, October 16, 2017'}));
    expect(onChange).toHaveBeenLastCalledWith('2017-10-16/2017-10-20');
  });

  it('limits the range only after the first day is selected', async () => {
    render(<RangePicker maxDateRange={3} />);

    // Outside of the 3 days around the selected range, but it starts a new range
    const firstDay = await screen.findByRole('button', {
      name: 'Friday, October 20, 2017',
    });
    expect(firstDay).not.toHaveAttribute('aria-disabled');
    await userEvent.click(firstDay);

    expect(
      screen.getByRole('button', {name: /^Sunday, October 22, 2017/})
    ).not.toHaveAttribute('aria-disabled');
    expect(
      screen.getByRole('button', {name: 'Monday, October 23, 2017'})
    ).toHaveAttribute('aria-disabled', 'true');
  });
});

describe('TimeField', () => {
  it.each([
    {clock: '12', language: 'de-DE', description: '09:30 pm'},
    {clock: '24', language: 'en-US', description: '21:30'},
  ] as const)(
    'follows the $clock-hour clock preference with the locale $language',
    async ({clock, language, description}) => {
      navigatorLanguage.mockReturnValue(language);
      render(
        <DateTimeProvider value={{clock}}>
          <TimeField aria-label="Time" value="21:30" onChange={onChange} />
        </DateTimeProvider>
      );
      const field = await screen.findByRole('group', {name: 'Time'});
      expect(field).toHaveAccessibleDescription(`Selected Time: ${description}`);
    }
  );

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

describe('TimePicker', () => {
  function Picker({
    clock = '12',
    value = '21:30',
  }: {
    clock?: '12' | '24';
    value?: string;
  }) {
    const [time, setTime] = useState(value);
    return (
      <DateTimeProvider value={{clock}}>
        <TimePicker aria-label="Time" value={time} onChange={setTime} />
      </DateTimeProvider>
    );
  }

  it('selects a time with the pointer', async () => {
    render(<Picker />);
    await userEvent.click(screen.getByRole('button', {name: 'Select a time'}));

    const hours = within(screen.getByRole('listbox', {name: 'Hour'}));
    const minutes = within(screen.getByRole('listbox', {name: 'Minute'}));
    expect(hours.getByRole('option', {name: '09', selected: true})).toBeInTheDocument();
    await userEvent.click(hours.getByRole('option', {name: '12'}));
    await userEvent.click(minutes.getByRole('option', {name: '45'}));
    expect(screen.getByRole('group', {name: 'Time'})).toHaveAccessibleDescription(
      'Selected Time: 12:45 PM'
    );

    await userEvent.click(screen.getByRole('option', {name: 'AM'}));
    expect(screen.getByRole('group', {name: 'Time'})).toHaveAccessibleDescription(
      'Selected Time: 12:45 AM'
    );
  });

  it('selects a time with the keyboard', async () => {
    render(<Picker clock="24" />);
    const button = screen.getByRole('button', {name: 'Select a time'});
    await userEvent.click(button);

    expect(screen.getByRole('option', {name: '21'})).toHaveFocus();
    await userEvent.keyboard('{ArrowDown}{ArrowRight}{ArrowUp}{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await waitFor(() => expect(button).toHaveFocus());
    expect(screen.getByRole('group', {name: 'Time'})).toHaveAccessibleDescription(
      'Selected Time: 22:25'
    );
  });

  it('offers a minute between the steps when it is selected', async () => {
    render(<Picker value="09:07" />);
    await userEvent.click(screen.getByRole('button', {name: 'Select a time'}));

    const minutes = within(screen.getByRole('listbox', {name: 'Minute'}));
    expect(minutes.getAllByRole('option')).toHaveLength(13);
    expect(minutes.getByRole('option', {name: '07', selected: true})).toBeInTheDocument();
  });
});

describe('DateField', () => {
  function Field(props: Partial<ComponentProps<typeof DateField>>) {
    const [date, setDate] = useState(day('2017-10-17'));
    return (
      <DateField
        aria-label="Date"
        date={date}
        {...props}
        onChange={newDate => {
          setDate(newDate);
          reportDay(newDate);
        }}
      />
    );
  }

  it.each([
    ['en-US', '10/17/2017'],
    ['en-GB', '17/10/2017'],
    ['de-DE', '17/10/2017'],
    ['ja-JP', '2017/10/17'],
  ])('uses the date format of the region in %s', async (language, text) => {
    navigatorLanguage.mockReturnValue(language);
    render(<Field />);
    expect(await screen.findByRole('group', {name: 'Date'})).toHaveTextContent(text);
  });

  it('ignores the years that typing goes through', async () => {
    render(<Field minDate={day('2016-01-01')} maxDate={day('2017-12-31')} />);

    const year = await screen.findByRole('spinbutton', {name: /year/});
    await userEvent.click(year);
    await userEvent.keyboard('201');
    expect(onChange).not.toHaveBeenCalled();
    await userEvent.keyboard('6');
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange).toHaveBeenCalledWith('2016-10-17');
  });

  it('uses the nearest day when a day outside of the limits loses focus', async () => {
    render(<Field maxDate={day('2017-10-20')} />);

    const field = await screen.findByRole('group', {name: 'Date'});
    await userEvent.click(screen.getByRole('spinbutton', {name: /day/}));
    await userEvent.keyboard('25');
    expect(field).toBeInvalid();

    await userEvent.click(document.body);
    expect(field).toBeValid();
    expect(field).toHaveTextContent('10/20/2017');
    expect(onChange).not.toHaveBeenCalledWith('2017-10-25');
    expect(onChange).toHaveBeenLastCalledWith('2017-10-20');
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
    render(<DatePicker date={day('2017-10-17')} onChange={reportDay} />);

    const input = screen.getByLabelText('Date');
    expect(input).toHaveAttribute('type', 'date');
    expect(input).toHaveValue('2017-10-17');
    fireEvent.change(input, {target: {value: '2017-10-20'}});
    expect(onChange).toHaveBeenCalledWith('2017-10-20');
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

  it('leaves selecting a range to the date fields', () => {
    const {container} = render(<RangePicker />);
    expect(container).toBeEmptyDOMElement();
  });
});
