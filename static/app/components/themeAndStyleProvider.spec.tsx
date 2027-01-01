import {useLayoutEffect} from 'react';
import {useTheme} from '@emotion/react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {act, render, waitFor} from 'sentry-test/reactTestingLibrary';

import {
  darkAshTheme,
  darkMidnightTheme,
  darkTheme,
  darkVariableTheme,
  lightTheme,
  lightVariableTheme,
  type Theme,
  useInvertedTheme,
} from '@sentry/scraps/theme';

import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import type {User} from 'sentry/types/user';
import {loadThemeCss} from 'sentry/utils/loadThemeCss';

import {ThemeAndStyleProvider} from './themeAndStyleProvider';

// theme.css stays loading unless a test resolves it.
jest.mock('sentry/utils/loadThemeCss', () => ({
  loadThemeCss: jest.fn(() => new Promise(() => {})),
}));

function userWithTheme(theme: 'light' | 'dark' | 'system') {
  const user = UserFixture();
  return {...user, options: {...user.options, theme}};
}

const themeVariantsOrganization = OrganizationFixture({features: ['theme-variants']});

let emotionTheme: Theme | undefined;

function ThemeReader() {
  const theme = useTheme();
  useLayoutEffect(() => {
    emotionTheme = theme;
  });
  return null;
}

/**
 * The test renderer wraps everything in its own ThemeProvider, which Emotion merges
 * with ours, so compare each field rather than the theme object.
 */
function expectEmotionTheme(theme: Theme) {
  const mismatches = Object.entries(theme).filter(
    ([key, value]) => emotionTheme?.[key as keyof Theme] !== value
  );
  expect(mismatches.map(([key]) => key)).toEqual([]);
}

let invertedTheme: Theme | undefined;

function InvertedThemeReader() {
  const theme = useInvertedTheme();
  useLayoutEffect(() => {
    invertedTheme = theme;
  });
  return null;
}

function themeColorMeta() {
  return document.head.querySelector('meta[name="theme-color"]');
}

/**
 * The global style rules that set the body background, as the browser would match them.
 */
function bodyBackgroundRules() {
  return Array.from(document.styleSheets)
    .flatMap(sheet => Array.from(sheet.cssRules))
    .filter(
      (rule): rule is CSSStyleRule =>
        rule instanceof CSSStyleRule &&
        rule.style.background !== '' &&
        document.body.matches(rule.selectorText)
    )
    .map(rule => rule.cssText);
}

describe('ThemeAndStyleProvider', () => {
  beforeEach(() => {
    OrganizationStore.reset();
    jest.mocked(loadThemeCss).mockClear();
    emotionTheme = undefined;
  });

  afterEach(() => {
    delete document.documentElement.dataset.colorScheme;
    delete document.documentElement.dataset.themeDark;
    document.body.className = '';
  });

  it.each([
    {setting: 'system', colorMode: 'light', content: 'light dark'},
    {setting: 'system', colorMode: 'dark', content: 'light dark'},
    {setting: 'light', colorMode: 'light', content: 'light'},
    {setting: 'dark', colorMode: 'dark', content: 'dark'},
  ] as const)(
    'sets the color-scheme meta tag to "$content" for $setting in $colorMode mode',
    ({setting, colorMode, content}) => {
      ConfigStore.set('user', userWithTheme(setting));
      ConfigStore.set('theme', colorMode);

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.head.querySelector('meta[name="color-scheme"]')).toHaveAttribute(
        'content',
        content
      );
    }
  );

  describe('with theme-variants', () => {
    beforeEach(() => {
      OrganizationStore.onUpdate(themeVariantsOrganization);
    });

    it('sets data-color-scheme on <html> to the unresolved user setting', () => {
      ConfigStore.set('user', userWithTheme('system'));
      ConfigStore.set('theme', 'dark');

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.documentElement).toHaveAttribute('data-color-scheme', 'system');
    });

    it('updates data-color-scheme when the user setting changes', () => {
      ConfigStore.set('user', userWithTheme('light'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);
      expect(document.documentElement).toHaveAttribute('data-color-scheme', 'light');

      act(() => ConfigStore.set('user', userWithTheme('dark')));
      expect(document.documentElement).toHaveAttribute('data-color-scheme', 'dark');
    });

    it('uses the secondary theme.css surface for the body', () => {
      ConfigStore.set('user', userWithTheme('dark'));
      ConfigStore.set('theme', 'dark');
      document.body.className = 'theme-dark';

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(bodyBackgroundRules()).toContainEqual(
        expect.stringMatching(
          /\[data-color-scheme\] body\.theme-dark.*--scraps-background-secondary/s
        )
      );
    });

    it('loads theme.css', () => {
      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(loadThemeCss).toHaveBeenCalled();
    });

    it('passes the variable theme to Emotion once theme.css loads', async () => {
      let resolveThemeCss!: () => void;
      const themeCss = new Promise<void>(resolve => (resolveThemeCss = resolve));
      jest.mocked(loadThemeCss).mockReturnValueOnce(themeCss);
      ConfigStore.set('user', userWithTheme('dark'));
      ConfigStore.set('theme', 'dark');

      render(
        <ThemeAndStyleProvider>
          <ThemeReader />
        </ThemeAndStyleProvider>
      );
      expectEmotionTheme(darkTheme);

      resolveThemeCss();
      await act(() => themeCss);
      expectEmotionTheme(darkVariableTheme);
    });

    it('switches between variable themes with the color mode', async () => {
      jest.mocked(loadThemeCss).mockResolvedValueOnce(undefined);
      ConfigStore.set('user', userWithTheme('light'));
      ConfigStore.set('theme', 'light');

      render(
        <ThemeAndStyleProvider>
          <ThemeReader />
        </ThemeAndStyleProvider>
      );
      await waitFor(() => expect(emotionTheme?.tokens).toBe(lightVariableTheme.tokens));
      expectEmotionTheme(lightVariableTheme);

      act(() => ConfigStore.set('theme', 'dark'));
      expectEmotionTheme(darkVariableTheme);
    });

    it('keeps a literal theme-color with the variable theme', async () => {
      jest.mocked(loadThemeCss).mockResolvedValueOnce(undefined);
      ConfigStore.set('user', userWithTheme('dark'));
      ConfigStore.set('theme', 'dark');

      render(
        <ThemeAndStyleProvider>
          <ThemeReader />
        </ThemeAndStyleProvider>
      );
      await waitFor(() => expect(emotionTheme?.tokens).toBe(darkVariableTheme.tokens));

      expect(themeColorMeta()).toHaveAttribute(
        'content',
        darkTheme.tokens.background.primary
      );
    });

    it('defaults to system without a user', () => {
      // @ts-expect-error logged-out pages have no user
      ConfigStore.set('user', null);

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.documentElement).toHaveAttribute('data-color-scheme', 'system');
    });
  });

  describe('without theme-variants', () => {
    it.each([
      {colorMode: 'light' as const, theme: lightTheme},
      {colorMode: 'dark' as const, theme: darkTheme},
    ])('passes the literal $colorMode theme to Emotion', ({colorMode, theme}) => {
      OrganizationStore.onUpdate(OrganizationFixture({features: []}));
      ConfigStore.set('user', userWithTheme(colorMode));
      ConfigStore.set('theme', colorMode);

      render(
        <ThemeAndStyleProvider>
          <ThemeReader />
        </ThemeAndStyleProvider>
      );

      expectEmotionTheme(theme);
      expect(themeColorMeta()).toHaveAttribute(
        'content',
        theme.tokens.background.primary
      );
    });

    it('does not set data-color-scheme', () => {
      OrganizationStore.onUpdate(OrganizationFixture({features: []}));
      ConfigStore.set('user', userWithTheme('dark'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.documentElement).not.toHaveAttribute('data-color-scheme');
      expect(loadThemeCss).not.toHaveBeenCalled();
    });

    it('removes a rendered data-color-scheme once the organization loads', () => {
      document.documentElement.dataset.colorScheme = 'dark';
      ConfigStore.set('user', userWithTheme('dark'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      act(() => OrganizationStore.onUpdate(OrganizationFixture({features: []})));
      expect(document.documentElement).not.toHaveAttribute('data-color-scheme');
      expect(loadThemeCss).not.toHaveBeenCalled();
    });

    it('keeps the dark body colors from the Emotion theme', () => {
      OrganizationStore.onUpdate(OrganizationFixture({features: []}));
      ConfigStore.set('user', userWithTheme('dark'));
      ConfigStore.set('theme', 'dark');
      document.body.className = 'theme-dark';

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      const rules = bodyBackgroundRules();
      expect(rules).toContainEqual(expect.stringMatching(/^body\.theme-dark \{/));
      expect(rules).not.toContainEqual(expect.stringContaining('--scraps-'));
    });
  });

  describe('while the organization is loading', () => {
    it('keeps a rendered data-color-scheme until the organization loads', () => {
      document.documentElement.dataset.colorScheme = 'dark';
      ConfigStore.set('user', userWithTheme('dark'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);
      expect(document.documentElement).toHaveAttribute('data-color-scheme', 'dark');
      expect(loadThemeCss).not.toHaveBeenCalled();

      act(() => OrganizationStore.onUpdate(themeVariantsOrganization));
      expect(document.documentElement).toHaveAttribute('data-color-scheme', 'dark');
      expect(loadThemeCss).toHaveBeenCalled();
    });

    it('does not add data-color-scheme before the organization loads', () => {
      ConfigStore.set('user', userWithTheme('dark'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.documentElement).not.toHaveAttribute('data-color-scheme');
      expect(loadThemeCss).not.toHaveBeenCalled();
    });
  });

  describe('data-theme-dark', () => {
    function userWithDarkTheme(themeVariantDark: User['options']['themeVariantDark']) {
      const user = UserFixture();
      return {...user, options: {...user.options, themeVariantDark}};
    }

    it('sets the saved dark theme with theme-variants', () => {
      OrganizationStore.onUpdate(OrganizationFixture({features: ['theme-variants']}));
      ConfigStore.set('user', userWithDarkTheme('midnight'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.documentElement).toHaveAttribute('data-theme-dark', 'midnight');
    });

    it('removes the attribute when the dark theme goes back to default', () => {
      OrganizationStore.onUpdate(OrganizationFixture({features: ['theme-variants']}));
      ConfigStore.set('user', userWithDarkTheme('ash'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);
      expect(document.documentElement).toHaveAttribute('data-theme-dark', 'ash');

      act(() => ConfigStore.set('user', userWithDarkTheme('default')));
      expect(document.documentElement).not.toHaveAttribute('data-theme-dark');
    });

    it('keeps a rendered dark theme until the organization loads', () => {
      document.documentElement.dataset.themeDark = 'ash';
      ConfigStore.set('user', userWithDarkTheme('ash'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);
      expect(document.documentElement).toHaveAttribute('data-theme-dark', 'ash');

      act(() => OrganizationStore.onUpdate(OrganizationFixture({features: []})));
      expect(document.documentElement).not.toHaveAttribute('data-theme-dark');
    });

    it('does not set the attribute without theme-variants', () => {
      OrganizationStore.onUpdate(OrganizationFixture({features: []}));
      ConfigStore.set('user', userWithDarkTheme('ash'));

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.documentElement).not.toHaveAttribute('data-theme-dark');
    });

    it.each([
      {themeVariantDark: 'ash' as const, literalTheme: darkAshTheme},
      {themeVariantDark: 'midnight' as const, literalTheme: darkMidnightTheme},
    ])(
      'resolves $themeVariantDark literal colors from the variable theme',
      async ({themeVariantDark, literalTheme}) => {
        jest.mocked(loadThemeCss).mockResolvedValueOnce(undefined);
        OrganizationStore.onUpdate(OrganizationFixture({features: ['theme-variants']}));
        ConfigStore.set('user', userWithDarkTheme(themeVariantDark));
        ConfigStore.set('theme', 'dark');

        render(
          <ThemeAndStyleProvider>
            <ThemeReader />
          </ThemeAndStyleProvider>
        );
        await waitFor(() => expect(emotionTheme?.tokens).toBe(darkVariableTheme.tokens));

        expect(emotionTheme?.themeDark).toBe(themeVariantDark);
        expect(themeColorMeta()).toHaveAttribute(
          'content',
          literalTheme.tokens.background.primary
        );
      }
    );

    it('inverts a light page to the saved dark variant', async () => {
      jest.mocked(loadThemeCss).mockResolvedValueOnce(undefined);
      OrganizationStore.onUpdate(OrganizationFixture({features: ['theme-variants']}));
      ConfigStore.set('user', userWithDarkTheme('midnight'));
      ConfigStore.set('theme', 'light');

      render(
        <ThemeAndStyleProvider>
          <ThemeReader />
          <InvertedThemeReader />
        </ThemeAndStyleProvider>
      );
      await waitFor(() => expect(emotionTheme?.tokens).toBe(lightVariableTheme.tokens));

      expect(emotionTheme?.themeDark).toBe('midnight');
      expect(invertedTheme).toBe(darkMidnightTheme);
      expect(themeColorMeta()).toHaveAttribute(
        'content',
        lightTheme.tokens.background.primary
      );
    });

    it('keeps the literal dark theme with a saved variant without theme-variants', () => {
      OrganizationStore.onUpdate(OrganizationFixture({features: []}));
      ConfigStore.set('user', userWithDarkTheme('midnight'));
      ConfigStore.set('theme', 'dark');

      render(
        <ThemeAndStyleProvider>
          <ThemeReader />
        </ThemeAndStyleProvider>
      );

      expectEmotionTheme(darkTheme);
      expect(emotionTheme?.themeDark).toBeUndefined();
    });

    it('inverts to the literal default dark theme without theme-variants', () => {
      OrganizationStore.onUpdate(OrganizationFixture({features: []}));
      ConfigStore.set('user', userWithDarkTheme('midnight'));
      ConfigStore.set('theme', 'light');

      render(
        <ThemeAndStyleProvider>
          <InvertedThemeReader />
        </ThemeAndStyleProvider>
      );

      expect(invertedTheme).toBe(darkTheme);
    });
  });
});
