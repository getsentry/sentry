import {
  SEER_EMBED_SCHEMAS,
  STRUCTURED_SEER_EMBED_SCHEMAS,
  seerEmbedsToJsonSchemas,
} from './schemas';

describe('seerEmbedsToJsonSchemas', () => {
  it.each(['spansQuery', 'logsQuery', 'metricsQuery'] as const)(
    'preserves ordered transformations and intervals for %s',
    name => {
      const input = {
        name: 'request.duration',
        type: 'distribution',
        mode: 'aggregate',
        yAxes: ['count()', 'count()'],
        transformations: [[], ['fill(locf)', 'smooth(sma,3)']],
        interval: '5m',
      };
      expect(SEER_EMBED_SCHEMAS[name].schema.parse(input)).toMatchObject({
        yAxes: ['count()', 'count()'],
        transformations: [[], ['fill(locf)', 'smooth(sma,3)']],
        interval: '5m',
      });
    }
  );

  it('rejects transformations without an axis and invalid bucket intervals', () => {
    expect(
      SEER_EMBED_SCHEMAS.spansQuery.schema.safeParse({
        yAxes: ['count()'],
        transformations: [[], ['fill(zero)']],
      }).success
    ).toBe(false);
    expect(SEER_EMBED_SCHEMAS.spansQuery.schema.safeParse({interval: '0m'}).success).toBe(
      false
    );
    expect(
      SEER_EMBED_SCHEMAS.spansQuery.schema.parse({
        transformations: [['fill(zero)']],
        interval: '1h',
      })
    ).toEqual({
      query: '',
      mode: 'samples',
      transformations: [['fill(zero)']],
      interval: '1h',
    });
  });

  it('accepts inputs that the renderer fills with defaults or strips', () => {
    expect(
      SEER_EMBED_SCHEMAS.timestamp.schema.parse({
        value: '2025-07-15T14:30:00Z',
        extra: true,
      })
    ).toEqual({value: '2025-07-15T14:30:00Z', format: 'absolute'});
    expect(SEER_EMBED_SCHEMAS.spansQuery.schema.parse({})).toEqual({
      query: '',
      mode: 'samples',
    });

    const widgets = seerEmbedsToJsonSchemas();
    const timestamp = widgets.find(widget => widget.name === 'timestamp');
    const spansQuery = widgets.find(widget => widget.name === 'spansQuery');

    expect(timestamp?.body.required).toEqual(['value']);
    expect(timestamp?.body.additionalProperties).toBeUndefined();
    expect(spansQuery?.body.required).toBeUndefined();
  });

  it('exports chart axis restrictions to the agent contract', () => {
    const chart = seerEmbedsToJsonSchemas().find(widget => widget.name === 'chart');

    expect(chart?.body).toMatchObject({
      required: ['title', 'series'],
      allOf: [
        {
          if: {properties: {x_axis: {const: 'category'}}, required: ['x_axis']},
          then: {
            properties: {visualization: {const: 'bar'}},
            required: ['visualization'],
          },
          else: {
            properties: {
              series: {
                items: {
                  properties: {
                    data: {
                      items: {
                        properties: {x: {type: 'string', pattern: expect.any(String)}},
                      },
                    },
                  },
                },
              },
            },
          },
        },
      ],
    });
  });

  it('requires one of the issue ids from the agent', () => {
    const issue = seerEmbedsToJsonSchemas().find(widget => widget.name === 'issue');

    expect(issue?.body.required).toBeUndefined();
    expect(issue?.body.additionalProperties).toBeUndefined();
    expect(issue?.body.anyOf).toEqual([{required: ['id']}, {required: ['shortId']}]);
  });

  it('offers the autofix embeds to every Seer plan', () => {
    const autofixWidgets = seerEmbedsToJsonSchemas().filter(widget =>
      ['autofix', 'autofixRef'].includes(widget.name)
    );

    expect(autofixWidgets).toHaveLength(2);
    for (const widget of autofixWidgets) {
      expect(widget.featureFlag).toEqual([
        'organizations:seat-based-seer-enabled',
        'organizations:seer-added',
        'organizations:token-billed-seer-enabled',
      ]);
    }
  });

  it('documents the replay timestamp offset requirement in the agent contract', () => {
    const replay = seerEmbedsToJsonSchemas().find(widget => widget.name === 'replay');

    expect(replay).toMatchObject({
      description: expect.stringContaining('timezone offset'),
      body: {
        properties: {
          eventTimestamp: {description: expect.stringContaining('timezone offset')},
        },
      },
    });
  });
});

describe('SEER_EMBED_SCHEMAS charts', () => {
  it.each(['label', 'name'])('accepts defaulted time charts with a series %s', key => {
    expect(
      SEER_EMBED_SCHEMAS.chart.schema.parse({
        title: 'Events',
        series: [{[key]: 'Count', data: [{x: '2025-07-15T14:30:00Z', y: 1}]}],
      })
    ).toMatchObject({visualization: 'line', x_axis: 'time', y_axis_unit: 'number'});
  });

  it.each(['2025-07-15T14:30:00Z', '2025-07-15T14:30:00+02:00', '2025-07-15T14:30:00'])(
    'accepts time-axis value %s',
    x => {
      expect(
        SEER_EMBED_SCHEMAS.chart.schema.safeParse({
          title: 'Events',
          series: [{label: 'Count', data: [{x, y: 1}]}],
        }).success
      ).toBe(true);
    }
  );

  it.each([123, 'category', '2025-02-30T14:30:00Z'])(
    'rejects invalid time-axis value %s',
    x => {
      expect(
        SEER_EMBED_SCHEMAS.chart.schema.safeParse({
          title: 'Events',
          series: [{label: 'Count', data: [{x, y: 1}]}],
        }).success
      ).toBe(false);
    }
  );

  it.each([undefined, 'line', 'area', 'bar'])(
    'accepts category charts with any visualization: %s',
    visualization => {
      expect(
        SEER_EMBED_SCHEMAS.chart.schema.safeParse({
          title: 'Events',
          x_axis: 'category',
          visualization,
          series: [
            {
              label: 'Count',
              data: [
                {x: 'a', y: 1},
                {x: 123, y: 2},
              ],
            },
          ],
        }).success
      ).toBe(true);
    }
  );
});

describe('SEER_EMBED_SCHEMAS chart gaps and provenance', () => {
  it('accepts null values and transformation provenance', () => {
    expect(
      SEER_EMBED_SCHEMAS.chart.schema.parse({
        title: 'Events',
        series: [
          {
            label: 'Count',
            data: [
              {x: '2025-07-15T14:30:00Z', y: null},
              {x: '2025-07-15T14:31:00Z', y: 2, filled: true},
              {x: '2025-07-15T14:32:00Z', y: 3, smoothed: true},
            ],
          },
        ],
      }).series[0]!.data
    ).toEqual([
      {x: '2025-07-15T14:30:00Z', y: null},
      {x: '2025-07-15T14:31:00Z', y: 2, filled: true},
      {x: '2025-07-15T14:32:00Z', y: 3, smoothed: true},
    ]);
  });

  it.each([{y: undefined}, {y: 1, filled: 'yes'}, {y: 1, smoothed: 1}])(
    'rejects malformed point %o',
    point => {
      expect(
        SEER_EMBED_SCHEMAS.chart.schema.safeParse({
          title: 'Events',
          series: [{label: 'Count', data: [{x: '2025-07-15T14:30:00Z', ...point}]}],
        }).success
      ).toBe(false);
    }
  );

  it('exports gaps and provenance to the agent contract', () => {
    const chart = seerEmbedsToJsonSchemas().find(widget => widget.name === 'chart');
    const series = chart?.body.properties as {
      series: {items: {anyOf: Array<{properties: {data: {items: unknown}}}>}};
    };

    for (const variant of series.series.items.anyOf) {
      expect(variant.properties.data.items).toEqual(
        expect.objectContaining({
          properties: {
            x: expect.anything(),
            y: expect.objectContaining({type: ['number', 'null']}),
            filled: expect.objectContaining({type: 'boolean'}),
            smoothed: expect.objectContaining({type: 'boolean'}),
          },
          required: ['x', 'y'],
        })
      );
    }
  });
});

describe('SEER_EMBED_SCHEMAS page filters', () => {
  it('accepts numeric project IDs for spansQuery', () => {
    const parsed = SEER_EMBED_SCHEMAS.spansQuery.schema.safeParse({
      mode: 'aggregate',
      query: 'span.op:pageload',
      projects: [11276],
    });

    expect(parsed.success).toBe(true);
    if (parsed.success) {
      expect(parsed.data.projects).toEqual([11276]);
    }
  });

  it('accepts start/end copied from a Sentry URL without an offset', () => {
    for (const name of ['spansQuery', 'errorsQuery'] as const) {
      const parsed = SEER_EMBED_SCHEMAS[name].schema.safeParse({
        start: '2026-09-07T22:53:00',
        end: '2026-09-11T10:02:00.000Z',
      });

      expect(parsed.success).toBe(true);
    }
  });

  it('accepts member:invite as a valid requiredScopes value in agentWriteApproval', () => {
    const parsed = STRUCTURED_SEER_EMBED_SCHEMAS.agentWriteApproval.schema.safeParse({
      inputId: '00000000-0000-0000-0000-000000000000',
      requiredScopes: ['member:invite'],
      sessionId: 'test-session',
      status: 'pending',
    });

    expect(parsed.success).toBe(true);
  });

  it('rejects start/end that are not ISO datetimes', () => {
    const parsed = SEER_EMBED_SCHEMAS.spansQuery.schema.safeParse({
      start: 'Mon Sep 07 2026 15:53:00 GMT-0700',
    });

    expect(parsed.success).toBe(false);
  });

  it('exports projects as string or number in the agent JSON Schema', () => {
    const spansQuery = seerEmbedsToJsonSchemas().find(
      widget => widget.name === 'spansQuery'
    );

    expect(spansQuery?.body).toMatchObject({
      properties: {projects: {items: {type: ['string', 'number']}}},
    });
  });
});
