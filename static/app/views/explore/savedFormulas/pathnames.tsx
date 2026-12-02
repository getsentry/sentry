import type {LocationDescriptorObject} from 'history';

import type {Organization} from 'sentry/types/organization';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import type {FormulaDataset} from 'sentry/views/explore/hooks/useGetSavedFormulas';

const SAVED_FORMULAS_BASE_PATHNAME = 'explore/saved-formulas';

export function makeSavedFormulasPathname({
  path,
  organization,
}: {
  organization: Organization;
  path: '/' | `/${string}/`;
}) {
  return normalizeUrl(
    `/organizations/${organization.slug}/${SAVED_FORMULAS_BASE_PATHNAME}${path}`
  );
}

/** Opens the formula builder with the expression of an Explore equation filled in. */
export function makeNewFormulaFromEquationTarget({
  organization,
  dataset,
  expression,
}: {
  dataset: FormulaDataset;
  expression: string;
  organization: Organization;
}): LocationDescriptorObject {
  return {
    pathname: makeSavedFormulasPathname({organization, path: '/new/'}),
    query: {dataset, formula: expression},
  };
}
