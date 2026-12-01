import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {act, render, waitFor} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationStore} from 'sentry/stores/organizationStore';
import type {User} from 'sentry/types/user';
import {loadThemeCss} from 'sentry/utils/loadThemeCss';

import {ThemeAndStyleProvider} from './themeAndStyleProvider';

jest.mock('sentry/utils/loadThemeCss', () => ({
  loadThemeCss: jest.fn(() => Promise.resolve()),
}));

function userWithTheme(theme: 'light' | 'dark' | 'system') {
  const user = UserFixture();
  return {...user, options: {...user.options, theme}};
}

const themeVariantsOrganization = OrganizationFixture({features: ['theme-variants']});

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
  });

  afterEach(() => {
    delete document.documentElement.dataset.colorScheme;
    delete document.documentElement.dataset.themeDark;
    delete document.documentElement.dataset.themeCss;
    document.body.className = '';
  });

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

    it('uses the theme.css body colors once theme.css loads', async () => {
      ConfigStore.set('user', userWithTheme('dark'));
      ConfigStore.set('theme', 'dark');
      document.body.className = 'theme-dark';

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      await waitFor(() =>
        expect(document.documentElement).toHaveAttribute('data-theme-css')
      );
      expect(bodyBackgroundRules()).toContainEqual(
        expect.stringContaining('[data-color-scheme][data-theme-css] body.theme-dark')
      );
    });

    it('leaves the system body colors to base.css until theme.css loads', async () => {
      let resolveThemeCss!: () => void;
      jest
        .mocked(loadThemeCss)
        .mockImplementationOnce(
          () => new Promise<void>(resolve => (resolveThemeCss = resolve))
        );
      document.documentElement.dataset.colorScheme = 'system';
      ConfigStore.set('user', userWithTheme('system'));
      ConfigStore.set('theme', 'light');
      document.body.className = 'theme-system';

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.documentElement).not.toHaveAttribute('data-theme-css');
      expect(bodyBackgroundRules()).not.toContainEqual(
        expect.stringContaining('--scraps-')
      );

      resolveThemeCss();
      await waitFor(() =>
        expect(document.documentElement).toHaveAttribute('data-theme-css')
      );
      expect(bodyBackgroundRules()).toContainEqual(
        expect.stringContaining('[data-color-scheme][data-theme-css] body.theme-system')
      );
    });

    it('loads theme.css', () => {
      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(loadThemeCss).toHaveBeenCalled();
    });

    it('defaults to system without a user', () => {
      // @ts-expect-error logged-out pages have no user
      ConfigStore.set('user', null);

      render(<ThemeAndStyleProvider>content</ThemeAndStyleProvider>);

      expect(document.documentElement).toHaveAttribute('data-color-scheme', 'system');
    });
  });

  describe('without theme-variants', () => {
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
  });
});
