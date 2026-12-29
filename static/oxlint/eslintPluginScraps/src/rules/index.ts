import {noCoreImport} from './noCoreImport.ts';
import {noDirectTooltip} from './noDirectTooltip.ts';
import {noDomCoupling} from './noDomCoupling.ts';
import {noDoubleDollarInterpolation} from './noDoubleDollarInterpolation.ts';
import {noDuplicateModalSections} from './noDuplicateModalSections.ts';
import {noLegacyColors} from './noLegacyColors.ts';
import {noManualTable} from './noManualTable.ts';
import {noRawValues} from './noRawValues.ts';
import {noRestrictedModuleMocks} from './noRestrictedModuleMocks.ts';
import {noTokenImport} from './noTokenImport.ts';
import {preferContainerResponsiveProps} from './preferContainerResponsiveProps.ts';
import {preferInfoText} from './preferInfoText.ts';
import {preferPrimitives} from './preferPrimitives.ts';
import {preferStackForColumnFlex} from './preferStackForColumnFlex.ts';
import {preferTokens} from './preferTokens.ts';
import {requireFieldComponent} from './requireFieldComponent.ts';
import {requireRenderPropSpread} from './requireRenderPropSpread.ts';
import {restrictJsxSlotChildren} from './restrictJsxSlotChildren.ts';
import {useSemanticToken} from './useSemanticToken.ts';

export const rules = {
  'no-core-import': noCoreImport,
  'no-direct-tooltip': noDirectTooltip,
  'no-dom-coupling': noDomCoupling,
  'no-double-dollar-interpolation': noDoubleDollarInterpolation,
  'no-duplicate-modal-sections': noDuplicateModalSections,
  'no-legacy-colors': noLegacyColors,
  'no-manual-table': noManualTable,
  'no-raw-values': noRawValues,
  'no-restricted-module-mocks': noRestrictedModuleMocks,
  'no-token-import': noTokenImport,
  'prefer-container-responsive-props': preferContainerResponsiveProps,
  'prefer-info-text': preferInfoText,
  'prefer-primitives': preferPrimitives,
  'prefer-stack-for-column-flex': preferStackForColumnFlex,
  'prefer-tokens': preferTokens,
  'require-field-component': requireFieldComponent,
  'require-render-prop-spread': requireRenderPropSpread,
  'restrict-jsx-slot-children': restrictJsxSlotChildren,
  'use-semantic-token': useSemanticToken,
};
