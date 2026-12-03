declare module 'jed' {
  interface LocaleMetadata {
    domain?: string;
    lang?: string;
    plural_forms?: string;
  }

  interface JedOptions {
    debug?: boolean;
    domain?: string;
    locale_data?: Record<string, Record<string, LocaleMetadata | string[]>>;
    missing_key_callback?: (key: string, domain: string) => void;
  }

  class Jed {
    constructor(options: JedOptions);
    gettext(key: string): string;
    ngettext(singularKey: string, pluralKey: string, value: number): string;
    pgettext(context: string, key: string): string;
  }

  export = Jed;
}
