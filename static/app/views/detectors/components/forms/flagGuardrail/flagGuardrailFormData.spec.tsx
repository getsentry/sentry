import {MetricDetectorFixture} from 'sentry-fixture/detectors';

import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {FlagGuardrailDetector} from 'sentry/types/workflowEngine/detectors';

import {
  describeFlagGuardrailDetector,
  FLAG_GUARDRAIL_DEFAULT_FORM_DATA,
  flagGuardrailFormDataToEndpointPayload,
  flagGuardrailSavedDetectorToFormData,
  type FlagGuardrailFormData,
} from './flagGuardrailFormData';

function formData(overrides: Partial<FlagGuardrailFormData>): FlagGuardrailFormData {
  return {
    ...(FLAG_GUARDRAIL_DEFAULT_FORM_DATA as FlagGuardrailFormData),
    name: '',
    projectId: '4',
    owner: '',
    description: null,
    environment: '',
    workflowIds: ['7'],
    ...overrides,
  };
}

function detector(payload: ReturnType<typeof flagGuardrailFormDataToEndpointPayload>) {
  return {
    ...MetricDetectorFixture(),
    name: payload.name,
    projectId: payload.projectId,
    owner: null,
    description: payload.description,
    type: 'flag_rollout_guardrail',
    config: payload.config,
    dataSources: undefined,
    workflowIds: payload.workflowIds,
    conditionGroup: {
      id: '1',
      logicType: DataConditionGroupLogicType.ANY,
      conditions: payload.conditionGroup.conditions.map((condition, index) => ({
        ...condition,
        id: String(index),
      })),
    },
  } as unknown as FlagGuardrailDetector;
}

describe('flag guardrail form data', () => {
  it('turns points into shares of the excess, and resolves under the lowest', () => {
    const payload = flagGuardrailFormDataToEndpointPayload(
      formData({flag: ' fast_checkout ', cohorts: ['browser.name', 'os.name']})
    );
    expect(payload.type).toBe('flag_rollout_guardrail');
    expect(payload.name).toBe('fast_checkout rollout guardrail');
    expect(payload.config).toEqual({
      flag: 'fast_checkout',
      treatment: 'true',
      control: 'false',
      metric: 'healthy_rate',
      cohorts: ['browser.name', 'os.name'],
      query: undefined,
      environment: null,
      timeWindow: 21600,
      minSessions: 20,
      minZ: 3,
    });
    expect(payload.conditionGroup.conditions).toEqual([
      {
        type: DataConditionType.GREATER,
        comparison: 0.1,
        conditionResult: DetectorPriorityLevel.HIGH,
      },
      {
        type: DataConditionType.GREATER,
        comparison: 0.05,
        conditionResult: DetectorPriorityLevel.MEDIUM,
      },
      {
        type: DataConditionType.LESS_OR_EQUAL,
        comparison: 0.05,
        conditionResult: DetectorPriorityLevel.OK,
      },
    ]);
  });

  it('sends the marker only for a marker rate', () => {
    expect(
      flagGuardrailFormDataToEndpointPayload(
        formData({flag: 'f', metric: 'crash_free_rate', markerId: '11'})
      ).config.markerId
    ).toBeUndefined();
    expect(
      flagGuardrailFormDataToEndpointPayload(
        formData({flag: 'f', metric: 'marker_rate', markerId: '11'})
      ).config.markerId
    ).toBe('11');
  });

  it('round-trips a saved guardrail and describes it', () => {
    const data = formData({
      name: 'Checkout guardrail',
      flag: 'fast_checkout',
      treatment: 'on',
      control: 'off',
      metric: 'marker_rate',
      markerId: '11',
      cohorts: ['browser.name'],
      query: 'environment:production',
      highThreshold: '12.5',
      lowThreshold: '4',
      minZ: '2.5',
    });
    const saved = detector(flagGuardrailFormDataToEndpointPayload(data));
    expect(flagGuardrailSavedDetectorToFormData(saved)).toEqual(data);
    expect(describeFlagGuardrailDetector(saved)).toBe(
      'fast_checkout: marker rate +12.5 pts with the flag on, by browser.name'
    );
  });
});
