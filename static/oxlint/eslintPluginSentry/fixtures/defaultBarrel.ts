import * as namespaceImport from './defaultFunction';
import importedDefault from './defaultIdentifier';
import {a as importedA} from './importedDefault';
import {text as importedText} from './importedDefaultKinds';

export * from './defaultFunction';
export {default as renamedDefault} from './defaultArrow';
// oxlint-disable-next-line eslint-js/no-restricted-syntax -- Exercise default resolution through imported bindings in a local export list.
export {importedA, importedDefault, importedText, namespaceImport};
