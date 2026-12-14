import {
  createLoader,
  createSerializer,
  parseAsJson,
  parseAsNativeArrayOf,
  parseAsString,
  type inferParserType,
} from 'nuqs';
import {z} from 'zod';

import {ActionTarget, ActionType} from 'sentry/types/workflowEngine/actions';
import type {NewAutomationDataConditionGroup} from 'sentry/types/workflowEngine/automations';
import {
  DataConditionGroupLogicType,
  DataConditionType,
} from 'sentry/types/workflowEngine/dataConditions';

/** Shareable fields of the new alert form. */
export interface AutomationDraft {
  actionFilters?: NewAutomationDataConditionGroup[];
  allProjects?: boolean;
  detectorIds?: string[];
  environment?: string | null;
  frequency?: number | null;
  name?: string;
  projectIds?: string[];
  specificMonitors?: boolean;
  triggers?: NewAutomationDataConditionGroup;
}

function draftField<T extends z.ZodType>(schema: T) {
  return schema.optional().catch(undefined);
}

// Event attributes and tags may contain personal data. Keep the filter in the
// draft so the user must supply its value again before submitting the alert.
const eventFilterSchema = z.object({
  attribute: z.string().optional(),
  key: z.string().optional(),
  match: z.string(),
});

const conditionTypes = z.enum(Object.values(DataConditionType));
const eventFilterTypes = [
  DataConditionType.EVENT_ATTRIBUTE,
  DataConditionType.TAGGED_EVENT,
] as const;

const conditionSchema = z.discriminatedUnion('type', [
  z.object({
    type: conditionTypes.extract(eventFilterTypes),
    comparison: eventFilterSchema,
  }),
  z.object({
    type: conditionTypes.exclude(eventFilterTypes),
    comparison: z.union([
      z.boolean(),
      z.number(),
      z.array(z.string()),
      z.looseObject({filters: z.array(eventFilterSchema).optional()}),
    ]),
  }),
]);

const actionSchema = z.object({
  type: z.enum(ActionType),
  config: z.object({
    targetDisplay: z.string().nullable(),
    // Switching recipient types clears the identifier until one is selected.
    targetIdentifier: z.string().nullable().default(null),
    targetType: z.enum(ActionTarget).nullable(),
  }),
  // Never put free-form notes, ticket fields or app settings into a URL.
  data: z.object({
    fallthroughType: z.string().optional(),
    priority: z.string().optional(),
    tags: z.string().optional(),
  }),
  integrationId: z.string().optional(),
  // Draft actions are always new, so they start active.
  status: z.literal('active').catch('active'),
});

const conditionGroupSchema = z.object({
  logicType: z.enum(DataConditionGroupLogicType),
  conditions: z.array(conditionSchema),
  actions: z.array(actionSchema).default([]),
});

export const automationDraftSchema: z.ZodType<AutomationDraft> = z.object({
  actionFilters: draftField(z.array(conditionGroupSchema)),
  allProjects: draftField(z.boolean()),
  detectorIds: draftField(z.array(z.string())),
  environment: draftField(z.string().nullable()),
  frequency: draftField(z.number().nullable()),
  name: draftField(z.string()),
  projectIds: draftField(z.array(z.string())),
  specificMonitors: draftField(z.boolean()),
  // The new alert builder only offers "any" triggers and has no trigger actions.
  triggers: draftField(
    conditionGroupSchema
      .omit({actions: true})
      .extend({logicType: z.literal(DataConditionGroupLogicType.ANY_SHORT_CIRCUIT)})
  ),
});

export const parseAsAutomationDraft = parseAsJson(automationDraftSchema.parse);

const automationDraftParsers = {
  connectedIds: parseAsNativeArrayOf(parseAsString),
  draft: parseAsAutomationDraft,
  project: parseAsString,
  referrer: parseAsString,
};

export type AutomationDraftParams = inferParserType<typeof automationDraftParsers>;
export const loadAutomationDraftParams = createLoader(automationDraftParsers);
export const serializeAutomationDraftParams = createSerializer(automationDraftParsers);
