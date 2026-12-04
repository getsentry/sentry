import {t} from 'sentry/locale';

export type RegexPatternValidator = (pattern: string) => string | null;

export async function loadRegexPatternValidator(): Promise<RegexPatternValidator> {
  const {RE2Set, RE2JSSyntaxException} = await import('re2js');

  const invalidRegexReason: RegexPatternValidator = pattern => {
    try {
      // RE2Set.add parses without compiling, which avoids slow compiles on long patterns.
      new RE2Set().add(pattern);
      return null;
    } catch (error) {
      return error instanceof RE2JSSyntaxException
        ? error.error
        : t('unsupported pattern');
    }
  };

  return invalidRegexReason;
}
