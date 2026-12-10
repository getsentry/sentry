import {act, cleanup, render, screen} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {formatTimezone} from '@sentry/scraps/dateTime';
import {getDuration} from '@sentry/scraps/duration';
import {getRelativeDate, useRelativeTimeFormatter} from '@sentry/scraps/relativeTime';

import {formatChartDateTime} from './components/charts/formatChartDateTime';
import {getAbsoluteSummary} from './components/timeRangeSelector/utils';
import {DEFAULT_LOCALE_DATA, getLocaleSnapshot, setLocale, t, tct, tn} from './locale';

describe('locale.gettextComponentTemplate', () => {
  it('should not wrap translated text in span', () => {
    // spaces are removed because pretter keeps trying to remove them in the snapshot
    expect(tct('hello[one]two[three:3]', {one: ' one', three: <code />}))
      .toMatchInlineSnapshot(`
      <React.Fragment>
        <React.Fragment>
          <React.Fragment>
            hello
          </React.Fragment>
          <React.Fragment>
             one
          </React.Fragment>
          <React.Fragment>
            two
          </React.Fragment>
          <code>
            <React.Fragment>
              3
            </React.Fragment>
          </code>
        </React.Fragment>
      </React.Fragment>
    `);
  });

  it('should render two component templates inside the same parent', () => {
    render(
      <div>
        {tct('1st: [one]', {one: 'one'})}
        {tct('2nd: [two]', {two: 'two'})}
      </div>
    );

    expect(
      screen.getByText(textWithMarkupMatcher('1st: one2nd: two'))
    ).toBeInTheDocument();
  });

  it('should render multiple groups with the same name', () => {
    const RenderChildren = ({children}: {children?: React.ReactNode}) => children;
    render(
      <div>
        {tct('[render:one] [render:two] [render:three]', {render: <RenderChildren />})}
      </div>
    );

    expect(screen.getByText(textWithMarkupMatcher('one two three'))).toBeInTheDocument();
  });

  it('should render multiple groups with the same name in an HTML tag', () => {
    const {container} = render(
      <div>{tct('[render:one] [render:two] [render:three]', {render: <b />})}</div>
    );

    expect(screen.getByText(textWithMarkupMatcher('one two three'))).toBeInTheDocument();
    expect(container.innerHTML).toBe('<div><b>one</b> <b>two</b> <b>three</b></div>');
  });

  it('should render nested goups', () => {
    const {container} = render(
      <div>
        {tct('[bold:text with [link:another] group]', {
          bold: <b />,
          link: <a href="/link" />,
        })}
      </div>
    );

    expect(
      screen.getByText(textWithMarkupMatcher('text with another group'))
    ).toBeInTheDocument();
    expect(container.innerHTML).toBe(
      '<div><b>text with <a href="/link">another</a> group</b></div>'
    );
  });
});

describe('locale.gettext formatting', () => {
  afterEach(() => {
    setLocale(DEFAULT_LOCALE_DATA);
  });

  it('should format %s placeholders in order', () => {
    expect(t('%s of %s', 1, 'two')).toBe('1 of two');
  });

  it('should parse %d arguments as integers', () => {
    expect(t('%d, %d, %d', 12.7, '-3', '9,999')).toBe('12, -3, 9');
  });

  it('should format positional placeholders alongside implicit ones', () => {
    expect(t('Unable to %s alerts: %2$s', 'enable', 'oops')).toBe(
      'Unable to enable alerts: oops'
    );
  });

  it('should format named placeholders', () => {
    expect(t('%(count)s by %(name)s', {count: 3, name: 'Jane'})).toBe('3 by Jane');
  });

  it('should render %% as a percent sign', () => {
    expect(t('%s%% higher', 10)).toBe('10% higher');
  });

  it('should keep a stray percent sign instead of throwing', () => {
    expect(t('100% of %s', 'events')).toBe('100% of events');
  });

  it('should render the argument for unsupported conversions', () => {
    expect(t('%.2f and %05d', 1.5, 7)).toBe('1.5 and 7');
  });

  it('should let translations reorder positional arguments', () => {
    setLocale({...DEFAULT_LOCALE_DATA, '%s by %s': ['%2$s: %1$s']});

    expect(t('%s by %s', 'Issue', 'Jane')).toBe('Jane: Issue');
  });

  it('should format the count of tn alongside positional arguments', () => {
    expect(tn('%2$s %s selected issue', '%2$s %s selected issues', 9999, 'Resolve')).toBe(
      'Resolve 9,999 selected issues'
    );
  });

  it('should render positional react element arguments', () => {
    const {container} = render(<div>{t('%s and %s', <b>one</b>, 'two')}</div>);

    expect(container.innerHTML).toBe('<div><b>one</b> and two</div>');
  });

  it('should render named react element arguments', () => {
    const {container} = render(
      <div>{t('%(count)d by %(name)s', {count: '3', name: <b>Jane</b>})}</div>
    );

    expect(container.innerHTML).toBe('<div>3 by <b>Jane</b></div>');
  });
});

describe('locale snapshot contextual translations', () => {
  afterEach(() => {
    setLocale(DEFAULT_LOCALE_DATA);
  });

  it('should translate a msgid separately for each context', () => {
    setLocale({...DEFAULT_LOCALE_DATA, m: ['млн'], 'abbreviated minutes\u0004m': ['м']});

    const result = [
      t('m'),
      getLocaleSnapshot().messages.pgettext('abbreviated minutes', 'm'),
    ];

    expect(result).toEqual(['млн', 'м']);
  });

  it('should fall back to the msgid when the context has no translation', () => {
    setLocale({...DEFAULT_LOCALE_DATA, m: ['млн']});

    const result = getLocaleSnapshot().messages.pgettext('abbreviated minutes', 'm');

    expect(result).toBe('m');
  });

  it('should keep the current locale when a catalog has a malformed plural rule', () => {
    setLocale({...DEFAULT_LOCALE_DATA, Members: ['Участники проекта']});
    const snapshot = getLocaleSnapshot();

    expect(() =>
      setLocale({
        ...DEFAULT_LOCALE_DATA,
        '': {lang: 'ru', plural_forms: 'nplurals=2; plural=n !== 1;'},
        Members: ['Участники'],
      })
    ).toThrow(SyntaxError);
    expect(t('Members')).toBe('Участники проекта');
    expect(getLocaleSnapshot()).toBe(snapshot);
  });
});

describe('shared formatter translations', () => {
  beforeEach(() => {
    jest.useFakeTimers().setSystemTime(new Date('2026-01-01T00:00:02Z'));
  });
  afterEach(() => {
    try {
      cleanup();
      jest.runOnlyPendingTimers();
    } finally {
      jest.useRealTimers();
      act(() => setLocale(DEFAULT_LOCALE_DATA));
    }
  });

  it('keeps full-day ranges date-only with localized digits', () => {
    setLocale({...DEFAULT_LOCALE_DATA, '': {...DEFAULT_LOCALE_DATA[''], lang: 'fa'}});
    render(
      <div>{getAbsoluteSummary('2025-01-01T00:00:00', '2025-01-02T23:59:59', true)}</div>
    );
    expect(screen.getByText('۱ ژانویه ۲۰۲۵')).toBeInTheDocument();
    expect(screen.getByText('۲ ژانویه ۲۰۲۵')).toBeInTheDocument();
  });

  it('preserves localized numeric timezone labels from the application source', () => {
    setLocale({...DEFAULT_LOCALE_DATA, '': {...DEFAULT_LOCALE_DATA[''], lang: 'fa'}});
    const date = '2025-01-01T00:00:00Z';
    expect(formatTimezone(Date.parse(date), 'Asia/Kathmandu')).toBe('+۰۵۴۵');
    expect(formatChartDateTime(date, 'timezone', {timezone: 'Asia/Kathmandu'})).toBe(
      '+۰۵۴۵'
    );
  });

  it('keeps plural count formatting and catalog bindings consistent', () => {
    const original = getLocaleSnapshot();
    expect(original.messages.tn('%s item', '%s items', 2)).toBe(
      tn('%s item', '%s items', 2)
    );
    setLocale({...DEFAULT_LOCALE_DATA, '%s item': ['%s article', '%s articles']});
    const translated = getLocaleSnapshot();
    expect(translated.messages.tn('%s item', '%s items', 9999)).toBe(
      tn('%s item', '%s items', 9999)
    );
    expect(original.messages.tn('%s item', '%s items', 2)).toBe('2 items');
    expect(translated.messages.tn('%s item', '%s items', 2)).toBe('2 articles');
  });

  it('uses the active locale for duration and relative-date formatting', () => {
    expect(getDuration(2)).toBe('2 seconds');
    setLocale({...DEFAULT_LOCALE_DATA, second: ['seconde', 'secondes']});
    expect(getDuration(2)).toBe('2 secondes');
    expect(getRelativeDate('2026-01-01T00:00:00Z', {rounding: 'unit', suffix: ''})).toBe(
      '2 secondes'
    );
    setLocale(DEFAULT_LOCALE_DATA);
    expect(getDuration(2)).toBe('2 seconds');
  });

  it('updates a mounted relative time with a complete phrase from the new catalog', () => {
    const date = '2026-01-01T00:00:00Z';
    function RelativeDate() {
      const format = useRelativeTimeFormatter();
      return <span>{format(date, {rounding: 'unit'})}</span>;
    }
    render(<RelativeDate />);
    expect(screen.getByText('2 seconds ago')).toBeInTheDocument();

    act(() => {
      setLocale({
        ...DEFAULT_LOCALE_DATA,
        '': {...DEFAULT_LOCALE_DATA[''], lang: 'fr'},
        second: ['seconde', 'secondes'],
        '%s ago': ['il y a %s'],
        in: ['dans'],
      });
    });
    expect(screen.getByText('il y a 2 secondes')).toBeInTheDocument();
    expect(getRelativeDate(date, {rounding: 'unit'})).toBe('il y a 2 secondes');
    expect(
      formatChartDateTime('2026-01-01T00:00:00Z', 'ordinalDate', {timezone: 'UTC'})
    ).toBe('1 janv.');
    expect(getRelativeDate('2026-01-01T00:00:04Z', {rounding: 'unit'})).toBe(
      'dans 2 secondes'
    );
  });
});
