import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {FormContext} from 'sentry/components/forms/formContext';
import {FormModel} from 'sentry/components/forms/model';
import {useConnectedDetectors} from 'sentry/views/automations/hooks/useConnectedDetectors';

import {
  AutomationFormValuesContext,
  useAutomationFormDetectorIds,
  useAutomationFormProjectIds,
} from './automationFormValuesContext';

describe('automationFormValuesContext', () => {
  const organization = OrganizationFixture();
  let model: FormModel;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    model = new FormModel();
    model.setInitialData({
      projectIds: ['legacy-project'],
      detectorIds: ['legacy-detector'],
    });
  });

  function LegacyForm({children}: {children?: React.ReactNode}) {
    return <FormContext value={{form: model}}>{children}</FormContext>;
  }

  function LegacyFormWithValues({children}: {children?: React.ReactNode}) {
    return (
      <LegacyForm>
        <AutomationFormValuesContext
          value={{projectIds: ['provided-project'], detectorIds: ['provided-detector']}}
        >
          {children}
        </AutomationFormValuesContext>
      </LegacyForm>
    );
  }

  it('reads provided values instead of the legacy form', () => {
    const {result} = renderHookWithProviders(
      () => ({
        projectIds: useAutomationFormProjectIds(),
        detectorIds: useAutomationFormDetectorIds(),
      }),
      {additionalWrapper: LegacyFormWithValues}
    );

    expect(result.current).toEqual({
      projectIds: ['provided-project'],
      detectorIds: ['provided-detector'],
    });
  });

  it('falls back to the legacy form when no values are provided', () => {
    const {result} = renderHookWithProviders(
      () => ({
        projectIds: useAutomationFormProjectIds(),
        detectorIds: useAutomationFormDetectorIds(),
      }),
      {additionalWrapper: LegacyForm}
    );

    expect(result.current).toEqual({
      projectIds: ['legacy-project'],
      detectorIds: ['legacy-detector'],
    });
  });

  it('fetches connected detectors with the provided detector ids', async () => {
    const detectorsRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/detectors/`,
      body: [],
      match: [MockApiClient.matchQuery({id: ['provided-detector']})],
    });

    renderHookWithProviders(() => useConnectedDetectors(), {
      organization,
      additionalWrapper: LegacyFormWithValues,
    });

    await waitFor(() => expect(detectorsRequest).toHaveBeenCalled());
  });
});
