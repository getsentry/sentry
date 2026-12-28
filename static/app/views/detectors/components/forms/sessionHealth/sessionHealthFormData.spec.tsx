import {MetricDetectorFixture} from 'sentry-fixture/detectors';

import {
  DataConditionGroupLogicType,
  DataConditionType,
  DetectorPriorityLevel,
} from 'sentry/types/workflowEngine/dataConditions';
import type {SessionHealthDetector} from 'sentry/types/workflowEngine/detectors';

import {
  describeSessionHealthDetector,
  SESSION_HEALTH_DEFAULT_FORM_DATA,
  sessionHealthFormDataToEndpointPayload,
  sessionHealthSavedDetectorToFormData,
  type SessionHealthFormData,
} from './sessionHealthFormData';

function formData(overrides: Partial<SessionHealthFormData>): SessionHealthFormData {
  return {
    ...(SESSION_HEALTH_DEFAULT_FORM_DATA as SessionHealthFormData),
    name: 'Checkout failed on Safari',
    projectId: '4',
    owner: '',
    description: null,
    environment: '',
    workflowIds: ['7'],
    ...overrides,
  };
}

function detector(payload: ReturnType<typeof sessionHealthFormDataToEndpointPayload>) {
  const base = MetricDetectorFixture();
  return {
    ...base,
    name: payload.name,
    projectId: payload.projectId,
    type: 'session_health',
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
  } as unknown as SessionHealthDetector;
}

describe('session health form data', () => {
  it('turns a marker threshold in percent into a share, per cohort', () => {
    const payload = sessionHealthFormDataToEndpointPayload(
      formData({
        metric: 'marker_rate',
        markerId: '11',
        groupBy: 'browser.name',
        highThreshold: '5',
        lowThreshold: '2',
      })
    );
    expect(payload.type).toBe('session_health');
    expect(payload.config).toEqual(
      expect.objectContaining({
        kind: 'alert',
        metric: 'marker_rate',
        markerId: '11',
        groupBy: 'browser.name',
        detection: 'static',
        timeWindow: 3600,
      })
    );
    expect(payload.config.objective).toBeUndefined();
    expect(payload.conditionGroup.conditions).toEqual([
      {
        type: DataConditionType.GREATER,
        comparison: 0.05,
        conditionResult: DetectorPriorityLevel.HIGH,
      },
      {
        type: DataConditionType.GREATER,
        comparison: 0.02,
        conditionResult: DetectorPriorityLevel.MEDIUM,
      },
      {
        type: DataConditionType.LESS_OR_EQUAL,
        comparison: 0.02,
        conditionResult: DetectorPriorityLevel.OK,
      },
    ]);
  });

  it('breaches a healthy rate downwards', () => {
    const payload = sessionHealthFormDataToEndpointPayload(
      formData({metric: 'healthy_rate', highThreshold: '95'})
    );
    expect(payload.config.markerId).toBeUndefined();
    expect(payload.conditionGroup.conditions[0]).toEqual({
      type: DataConditionType.LESS,
      comparison: 0.95,
      conditionResult: DetectorPriorityLevel.HIGH,
    });
    expect(payload.conditionGroup.conditions[1]?.type).toBe(
      DataConditionType.GREATER_OR_EQUAL
    );
  });

  it('makes an SLO with an objective and burn-rate thresholds as typed', () => {
    const payload = sessionHealthFormDataToEndpointPayload(
      formData({
        mode: 'slo',
        metric: 'healthy_rate',
        objective: '99.5',
        sloWindowDays: '28',
        highThreshold: '14.4',
        lowThreshold: '6',
      })
    );
    expect(payload.config).toEqual(
      expect.objectContaining({
        kind: 'slo',
        objective: 0.995,
        sloWindowDays: 28,
        alertOn: 'burn_rate',
      })
    );
    expect(payload.config.detection).toBeUndefined();
    expect(payload.conditionGroup.conditions[0]?.comparison).toBe(14.4);
  });

  it('round-trips a saved monitor back into the form', () => {
    const data = formData({
      mode: 'slo',
      metric: 'marker_rate',
      markerId: '11',
      objective: '2',
      highThreshold: '14.4',
      lowThreshold: '6',
      groupBy: 'flags.new_checkout',
    });
    const saved = detector(sessionHealthFormDataToEndpointPayload(data));
    expect(sessionHealthSavedDetectorToFormData(saved)).toEqual(
      expect.objectContaining({
        mode: 'slo',
        metric: 'marker_rate',
        markerId: '11',
        objective: '2',
        highThreshold: '14.4',
        lowThreshold: '6',
        groupBy: 'flags.new_checkout',
      })
    );
  });

  it('describes monitors in one line', () => {
    const alert = detector(
      sessionHealthFormDataToEndpointPayload(
        formData({markerId: '11', groupBy: 'browser.name', highThreshold: '5'})
      )
    );
    expect(describeSessionHealthDetector(alert, 'Checkout failed')).toBe(
      'Checkout failed > 5% over 1h, by browser.name'
    );
    const slo = detector(
      sessionHealthFormDataToEndpointPayload(
        formData({mode: 'slo', metric: 'healthy_rate', objective: '99.5'})
      )
    );
    expect(describeSessionHealthDetector(slo)).toBe(
      'SLO: Healthy sessions ≥ 99.5% over 28d'
    );
  });
});
