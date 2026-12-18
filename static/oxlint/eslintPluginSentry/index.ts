import {definePlugin} from '@oxlint/plugins';

import {
  emotionStyledImport,
  emotionSyntaxPreference,
  noVanillaEmotion,
} from './emotionRules.ts';
import {namingConvention} from './namingConvention.ts';
import {noCallingComponentsAsFunctions} from './noCallingComponentsAsFunctions.ts';
import {noDefaultExportsOutsideRoutes} from './noDefaultExportsOutsideRoutes.ts';
import {noDigitsInTn} from './noDigitsInTn.ts';
import {noDynamicTranslations} from './noDynamicTranslations.ts';
import {noFlagComments} from './noFlagComments.ts';
import {noGlobalReact} from './noGlobalReact.ts';
import {noQueryDataTypeParameters} from './noQueryDataTypeParameters.ts';
import {noRawCssInStyled} from './noRawCssInStyled.ts';
import {noRedundantDefaultArgument} from './noRedundantDefaultArgument.ts';
import {noRelativeApiUrl} from './noRelativeApiUrl.ts';
import {noRelativeImportPaths} from './noRelativeImportPaths.ts';
import {noShadowDangerousGlobals} from './noShadowDangerousGlobals.ts';
import {noStaticTranslations} from './noStaticTranslations.ts';
import {noStyledShortcut} from './noStyledShortcut.ts';
import {noUnnecessaryUseCallback} from './noUnnecessaryUseCallback.ts';
import {noUselessCssInterpolationSemicolon} from './noUselessCssInterpolationSemicolon.ts';
import {preferAriaDisabledAssertion} from './preferAriaDisabledAssertion.ts';
import {preferArrayEntries} from './preferArrayEntries.ts';
import {preferFakeTimers} from './preferFakeTimers.ts';
import {preferNuqs} from './preferNuqs.ts';
import {preferReactComponent} from './preferReactComponent.ts';
import {preferRelativeChildImports} from './preferRelativeChildImports.ts';
import {requireFakeTimerCleanup} from './requireFakeTimerCleanup.ts';
import {sortInterfaceKeys} from './sortInterfaceKeys.ts';

export const rules = {
  'emotion-styled-import': emotionStyledImport,
  'emotion-syntax-preference': emotionSyntaxPreference,
  'naming-convention': namingConvention,
  'no-calling-components-as-functions': noCallingComponentsAsFunctions,
  'no-default-exports-outside-routes': noDefaultExportsOutsideRoutes,
  'no-digits-in-tn': noDigitsInTn,
  'no-dynamic-translations': noDynamicTranslations,
  'no-flag-comments': noFlagComments,
  'no-global-react': noGlobalReact,
  'no-query-data-type-parameters': noQueryDataTypeParameters,
  'no-raw-css-in-styled': noRawCssInStyled,
  'no-redundant-default-argument': noRedundantDefaultArgument,
  'no-relative-api-url': noRelativeApiUrl,
  'no-relative-import-paths': noRelativeImportPaths,
  'no-shadow-dangerous-globals': noShadowDangerousGlobals,
  'no-static-translations': noStaticTranslations,
  'no-styled-shortcut': noStyledShortcut,
  'no-unnecessary-use-callback': noUnnecessaryUseCallback,
  'no-useless-css-interpolation-semicolon': noUselessCssInterpolationSemicolon,
  'no-vanilla-emotion': noVanillaEmotion,
  'prefer-aria-disabled-assertion': preferAriaDisabledAssertion,
  'prefer-array-entries': preferArrayEntries,
  'prefer-fake-timers': preferFakeTimers,
  'prefer-nuqs': preferNuqs,
  'prefer-react-component': preferReactComponent,
  'prefer-relative-child-imports': preferRelativeChildImports,
  'require-fake-timer-cleanup': requireFakeTimerCleanup,
  'sort-interface-keys': sortInterfaceKeys,
};

const sentryPlugin = definePlugin({
  meta: {name: '@sentry-internal/eslint-plugin-sentry'},
  rules,
});

export default sentryPlugin;
