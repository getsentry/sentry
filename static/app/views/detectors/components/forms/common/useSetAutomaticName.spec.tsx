import {ErrorDetectorFixture} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  within,
} from 'sentry-test/reactTestingLibrary';

import {TextField} from 'sentry/components/forms/fields/textField';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {
  BaseDetectorUpdatePayload,
  Detector,
} from 'sentry/types/workflowEngine/detectors';
import {DetectorFormProvider} from 'sentry/views/detectors/components/forms/context';
import {NewDetectorLayout} from 'sentry/views/detectors/components/forms/newDetectorLayout';

import {useSetAutomaticName} from './useSetAutomaticName';

// Test component that uses the hook
function TestDetectorForm() {
  useSetAutomaticName(form => {
    const testField = form.getValue('testField');
    if (typeof testField !== 'string' || !testField) {
      return null;
    }
    return `Monitor for ${testField}`;
  });

  return (
    <div>
      <TextField name="testField" label="Test Field" />
    </div>
  );
}

function ExampleDetectorForm({
  detector,
  initialFormData = {},
}: {
  detector?: Detector;
  initialFormData?: Record<string, unknown>;
}) {
  return (
    <DetectorFormProvider detectorType="error" detector={detector}>
      <NewDetectorLayout<BaseDetectorUpdatePayload, BaseDetectorUpdatePayload>
        detectorType="error"
        formDataToEndpointPayload={data => data}
        initialFormData={initialFormData}
      >
        <TestDetectorForm />
      </NewDetectorLayout>
    </DetectorFormProvider>
  );
}

describe('useSetAutomaticName', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture();

  beforeEach(() => {
    ProjectsStore.loadInitialData([project]);
  });

  it('automatically generates and updates name from field value', async () => {
    render(<ExampleDetectorForm />, {organization});

    await screen.findByText('New Monitor');

    const testField = screen.getByRole('textbox', {name: 'Test Field'});

    // Type first value
    await userEvent.type(testField, 'service-1');
    await screen.findByText('Monitor for service-1');

    // Change the value
    await userEvent.clear(testField);
    await userEvent.type(testField, 'service-2');
    await screen.findByText('Monitor for service-2');
  });

  it('stops auto-generating after user manually edits name', async () => {
    render(<ExampleDetectorForm />, {organization});

    await screen.findByText('New Monitor');

    // Type into test field - name should auto-generate
    const testField = screen.getByRole('textbox', {name: 'Test Field'});
    await userEvent.type(testField, 'my-service');

    await screen.findByText('Monitor for my-service');

    // Manually edit the name
    renderGlobalModal();
    await userEvent.click(screen.getByRole('button', {name: 'Rename monitor'}));
    const dialog = await screen.findByRole('dialog');
    const nameInput = within(dialog).getByRole('textbox', {name: 'Name'});
    await userEvent.clear(nameInput);
    await userEvent.type(nameInput, 'Custom Monitor Name');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    await screen.findByText('Custom Monitor Name');

    // Change test field - name should NOT update
    await userEvent.clear(testField);
    await userEvent.type(testField, 'different-service');

    // Verify name didn't change
    expect(screen.getByText('Custom Monitor Name')).toBeInTheDocument();
    expect(screen.queryByText('Monitor for different-service')).not.toBeInTheDocument();
  });

  it('does not auto-generate name when editing existing detector', async () => {
    const detector = ErrorDetectorFixture({
      name: 'Existing Monitor',
      projectId: project.id,
    });

    render(
      <ExampleDetectorForm detector={detector} initialFormData={{name: detector.name}} />,
      {organization}
    );

    await screen.findByText(detector.name);

    // Type into test field - name should NOT auto-generate
    const testField = screen.getByRole('textbox', {name: 'Test Field'});
    await userEvent.type(testField, 'my-service');

    // Verify name didn't change
    expect(screen.getByText(detector.name)).toBeInTheDocument();
    expect(screen.queryByText('Monitor for my-service')).not.toBeInTheDocument();
  });
});
