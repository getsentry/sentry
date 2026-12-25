import {Text} from '@sentry/scraps/text';

import {SdkDocumentation} from 'sentry/components/onboarding/gettingStartedDoc/sdkDocumentation';
import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useChecklistSelections} from 'sentry/views/onboarding/checklistWorkflow/checklistContext';
import {useChecklistData} from 'sentry/views/onboarding/checklistWorkflow/checklistDataContext';
import {Loading} from 'sentry/views/onboarding/checklistWorkflow/checklistDebug';
import {FRAMEWORKS} from 'sentry/views/onboarding/checklistWorkflow/frameworks';

const PRODUCT_SOLUTIONS = new Set<string>(Object.values(ProductSolution));

/**
 * The picked framework's getting-started docs, for the picked project and
 * features. Setup and verify are on separate steps, so each renders its part.
 */
export function ChecklistDocs({part}: {part: 'setup' | 'verify'}) {
  const organization = useOrganization();
  const {projectPick} = useChecklistData();
  const {selections} = useChecklistSelections();
  const framework = FRAMEWORKS.find(p => p.id === selections.platform);

  if (projectPick === null) {
    return <Loading label={t('Loading projects')} />;
  }
  if (projectPick.kind === 'create' || !framework) {
    return (
      <Text variant="muted">
        {part === 'setup'
          ? t('The setup steps show once there is a project and a framework.')
          : t('The verify steps show once there is a project and a framework.')}
      </Text>
    );
  }

  return (
    <SdkDocumentation
      organization={organization}
      platform={framework}
      project={projectPick.project}
      // The docs only take the products they have a switch for.
      activeProductSelection={(selections.products ?? []).filter(
        (product): product is ProductSolution => PRODUCT_SOLUTIONS.has(product)
      )}
      docsPart={part}
      hideProductSelection
    />
  );
}
