import type {LoaderDefinition} from '@rspack/core';
import {po} from 'gettext-parser';

import {Gettext} from '../static/app/utils/gettext.ts';

// PO references are whitespace-delimited `path:line` values from JS and TS modules.
const FRONTEND_REFERENCE = /(?:^|\s)[^\s:]+\.[jt]sx?:/;

type CatalogMetadata = {lang: string; plural_forms: string};

type CompiledPoCatalog = Record<string, string[] | CatalogMetadata>;

const poCatalogLoader: LoaderDefinition = function (source) {
  const catalog = po.parse(source);
  const output: CompiledPoCatalog = Object.create(null);

  for (const [context, messages] of Object.entries(catalog.translations)) {
    for (const messageId in messages) {
      if (!messageId) {
        continue;
      }

      const message = messages[messageId];
      const reference = message.comments?.reference;
      if (!reference || !FRONTEND_REFERENCE.test(reference)) {
        continue;
      }

      if (message.msgstr.includes('')) {
        continue;
      }

      output[context ? `${context}\u0004${messageId}` : messageId] = message.msgstr;
    }
  }

  const lang = catalog.headers.Language;
  const pluralForms = catalog.headers['Plural-Forms'];
  if (!lang || !pluralForms) {
    throw new Error(`Missing locale headers in ${this.resourcePath}`);
  }

  const header = {lang, plural_forms: pluralForms};
  // Compile the plural rule now so a header the runtime can't evaluate fails
  // the build, instead of dropping this locale's users to English on load.
  new Gettext({'': header});
  output[''] = header;

  return `module.exports=${JSON.stringify(output)}`;
};

export default poCatalogLoader;
