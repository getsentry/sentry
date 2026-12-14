import {FrameworkStep} from './steps/frameworkStep';
import {InstallStep} from './steps/installStep';
import {ProductsStep} from './steps/productsStep';
import {RepoStep} from './steps/repoStep';
import {ScmProviderStep} from './steps/scmProviderStep';
import {ChecklistProvider, useChecklistStep} from './checklistContext';
import {ChecklistDataProvider} from './checklistDataContext';
import {ChecklistStepLayout} from './checklistStepLayout';

/**
 * Walks through the checklist one step at a time. Each pick moves to the next
 * step and decides what it shows. Read-only: writes (connecting SCM, linking a
 * repo, creating a project, minting a handoff code) are described, not run.
 */
export function OnboardingChecklistWorkflow() {
  return (
    <ChecklistProvider>
      <ChecklistDataProvider>
        <ChecklistStepLayout>
          <CurrentStep />
        </ChecklistStepLayout>
      </ChecklistDataProvider>
    </ChecklistProvider>
  );
}

function CurrentStep() {
  const {step} = useChecklistStep();
  switch (step) {
    case 'scm-provider':
      return <ScmProviderStep />;
    case 'repo':
      return <RepoStep />;
    case 'framework':
      return <FrameworkStep />;
    case 'products':
      return <ProductsStep />;
    case 'install':
      return <InstallStep />;
    default:
      return null;
  }
}
