import {ConnectCodeStep} from './steps/connectCodeStep';
import {FrameworkStep} from './steps/frameworkStep';
import {InstallStep} from './steps/installStep';
import {ProductsStep} from './steps/productsStep';
import {VerifyStep} from './steps/verifyStep';
import {ChecklistProvider, useChecklistStep} from './checklistContext';
import {ChecklistDataProvider} from './checklistDataContext';
import {ChecklistLayout} from './checklistLayout';

/**
 * Walks through the checklist one step at a time. Each pick moves to the next
 * step and decides what it shows. Read-only: writes (connecting SCM, linking a
 * repo, creating a project, minting a handoff code) are described, not run.
 */
export function OnboardingChecklistWorkflow() {
  return (
    <ChecklistProvider>
      <ChecklistDataProvider>
        <ChecklistLayout>
          <CurrentStep />
        </ChecklistLayout>
      </ChecklistDataProvider>
    </ChecklistProvider>
  );
}

function CurrentStep() {
  const {step} = useChecklistStep();
  switch (step) {
    case 'connect-code':
      return <ConnectCodeStep />;
    case 'framework':
      return <FrameworkStep />;
    case 'products':
      return <ProductsStep />;
    case 'install':
      return <InstallStep />;
    case 'verify':
      return <VerifyStep />;
    default:
      return null;
  }
}
