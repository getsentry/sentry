import {Gettext, type Catalog} from './gettext';

// Entries as the PO loader compiles them from
// src/sentry/locale/ru/LC_MESSAGES/django.po. Untranslated messages such as
// "%s event" are left out of the compiled catalog.
const RUSSIAN: Catalog = {
  '': {
    lang: 'ru',
    plural_forms:
      'nplurals=4; plural=(n%10==1 && n%100!=11 ? 0 : n%10>=2 && n%10<=4 && (n%100<12 || n%100>14) ? 1 : n%10==0 || (n%10>=5 && n%10<=9) || (n%100>=11 && n%100<=14)? 2 : 3);',
  },
  Members: ['Участники проекта'],
  m: ['млн'],
  minute: ['минута', 'минуты', 'минут', 'минуты'],
};

describe('Gettext', () => {
  it('translates messages and falls back to the msgid', () => {
    const i18n = new Gettext(RUSSIAN);

    expect(i18n.gettext('Members')).toBe('Участники проекта');
    expect(i18n.gettext('Resolve')).toBe('Resolve');
    expect(i18n.gettext('')).toBe('');
    expect(i18n.gettext('constructor')).toBe('constructor');
  });

  it('picks the Russian plural form', () => {
    const i18n = new Gettext(RUSSIAN);

    expect(
      [1, 2, 5, 11, 21, 22, 1.5].map(n => i18n.ngettext('minute', 'minutes', n))
    ).toEqual(['минута', 'минуты', 'минут', 'минут', 'минута', 'минуты', 'минуты']);
  });

  it('uses the English msgids for an untranslated plural', () => {
    const i18n = new Gettext(RUSSIAN);

    // Russian would pick the singular form for 21.
    expect([1, 21].map(n => i18n.ngettext('%s event', '%s events', n))).toEqual([
      '%s event',
      '%s events',
    ]);
  });

  it('keeps a context apart from the same msgid without one', () => {
    expect(new Gettext(RUSSIAN).pgettext('abbreviated minutes', 'm')).toBe('m');

    const i18n = new Gettext({...RUSSIAN, 'abbreviated minutes\u0004m': ['м']});
    expect(i18n.pgettext('abbreviated minutes', 'm')).toBe('м');
    expect(i18n.pgettext('abbreviated months', 'm')).toBe('m');
    expect(i18n.gettext('m')).toBe('млн');
  });

  // Plural-Forms headers from the shipped catalogs, with the form each count picks.
  it.each([
    {
      lang: 'ja',
      plural_forms: 'nplurals=1; plural=0;',
      counts: [0, 1, 2],
      forms: [0, 0, 0],
    },
    {
      lang: 'fr',
      plural_forms:
        'nplurals=3; plural=(n == 0 || n == 1) ? 0 : n != 0 && n % 1000000 == 0 ? 1 : 2;',
      counts: [0, 1, 2, 1.5, 1_000_000],
      forms: [0, 0, 2, 2, 1],
    },
    {
      lang: 'pl',
      plural_forms:
        'nplurals=4; plural=(n==1 ? 0 : (n%10>=2 && n%10<=4) && (n%100<12 || n%100>14) ? 1 : n!=1 && (n%10>=0 && n%10<=1) || (n%10>=5 && n%10<=9) || (n%100>=12 && n%100<=14) ? 2 : 3);',
      counts: [0, 1, 2, 5, 12, 22, 1.5],
      forms: [2, 0, 1, 2, 2, 1, 3],
    },
    {
      lang: 'cs',
      plural_forms:
        'nplurals=4; plural=(n == 1 && n % 1 == 0) ? 0 : (n >= 2 && n <= 4 && n % 1 == 0) ? 1: (n % 1 != 0 ) ? 2 : 3;',
      counts: [0, 1, 3, 5, 1.5],
      forms: [3, 0, 1, 3, 2],
    },
    {
      lang: 'ar',
      plural_forms:
        'nplurals=6; plural=n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 && n%100<=99 ? 4 : 5;',
      counts: [0, 1, 2, 3, 11, 100, 103],
      forms: [0, 1, 2, 3, 4, 5, 3],
    },
  ])('picks $lang plural forms', ({lang, plural_forms, counts, forms}) => {
    const i18n = new Gettext({
      '': {lang, plural_forms},
      '%s event': ['0', '1', '2', '3', '4', '5'],
    });

    expect(counts.map(n => Number(i18n.ngettext('%s event', '%s events', n)))).toEqual(
      forms
    );
  });

  it('rejects a Plural-Forms header it cannot evaluate', () => {
    for (const plural_forms of ['nplurals=2;', 'nplurals=2; plural=n !== 1;']) {
      expect(() => new Gettext({...RUSSIAN, '': {lang: 'ru', plural_forms}})).toThrow(
        SyntaxError
      );
    }
  });
});
