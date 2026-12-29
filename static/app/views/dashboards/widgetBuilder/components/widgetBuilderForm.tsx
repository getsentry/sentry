import type * as React from 'react';
import {useEffect} from 'react';
import {useParams} from 'react-router';
import {useMutation} from '@tanstack/react-query';
import isEqual from 'lodash/isEqual';
import {z} from 'zod';

import {
  defaultFormOptions,
  formOptions,
  setFieldErrors,
  useScrapsForm,
} from '@sentry/scraps/form';
import {toast} from '@sentry/scraps/toast';

import {validateWidget} from 'sentry/actionCreators/dashboards';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {WidgetBuilderVersion} from 'sentry/utils/analytics/dashboardsAnalyticsEvents';
import {defined} from 'sentry/utils/defined';
import {isEquation} from 'sentry/utils/discover/fields';
import {DatasetSource} from 'sentry/utils/discover/types';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {type Widget, WidgetType} from 'sentry/views/dashboards/types';
import {flattenErrors} from 'sentry/views/dashboards/utils';
import {useWidgetBuilderContext} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import {convertBuilderStateToWidget} from 'sentry/views/dashboards/widgetBuilder/utils/convertBuilderStateToWidget';

const widgetBuilderFormSchema = z.object({
  title: z.string().min(1, t('Title is required.')),
  dataset: z
    .enum(WidgetType)
    .refine(
      dataset => dataset !== WidgetType.TRANSACTIONS,
      t('Transaction widgets can no longer be saved. Switch to the Spans dataset.')
    ),
});

type WidgetBuilderFormValues = z.input<typeof widgetBuilderFormSchema>;

const emptyValues: WidgetBuilderFormValues = {title: '', dataset: WidgetType.ERRORS};

export const widgetBuilderFormOptions = formOptions({defaultValues: emptyValues});

const errorMessageSchema = z
  .union([z.string(), z.array(z.string()).transform(messages => messages[0])])
  .optional()
  .catch(undefined);

/** The parts of the backend's validation response that map to a builder section. */
const widgetErrorResponseSchema = z.object({
  displayType: errorMessageSchema,
  queries: z
    .array(z.object({fields: errorMessageSchema, aggregates: errorMessageSchema}))
    .catch([]),
  thresholds: z.object({max1: errorMessageSchema, max2: errorMessageSchema}).catch({}),
});

export interface WidgetSaveErrors {
  displayType?: string;
  thresholds?: {max1?: string; max2?: string};
  visualize?: string;
}

/**
 * Maps a failed save to the sections that caused it. An error is dropped once
 * its section no longer matches the widget that was rejected.
 */
function getWidgetSaveErrors(
  error: Error | null,
  rejected: Widget | undefined,
  current: Widget
): WidgetSaveErrors {
  if (!(error instanceof RequestError) || !rejected) {
    return {};
  }
  const response = widgetErrorResponseSchema.safeParse(error.responseJSON);
  if (!response.success) {
    return {};
  }

  const {displayType, queries, thresholds} = response.data;
  const isSameType =
    rejected.displayType === current.displayType &&
    rejected.widgetType === current.widgetType;
  const getVisualized = (widget: Widget) =>
    widget.queries.map(({fields, aggregates}) => ({fields, aggregates}));
  const queryError = queries.find(query => query.fields || query.aggregates);

  return {
    displayType: isSameType ? displayType : undefined,
    visualize:
      isSameType && isEqual(getVisualized(rejected), getVisualized(current))
        ? (queryError?.fields ?? queryError?.aggregates)
        : undefined,
    thresholds: isEqual(rejected.thresholds, current.thresholds) ? thresholds : undefined,
  };
}

type OnSaveWidget = (params: {index: number | undefined; widget: Widget}) => void;

function useWidgetBuilderForm({
  isEditing,
  onSave,
}: {
  isEditing: boolean;
  onSave: OnSaveWidget;
}) {
  const {state} = useWidgetBuilderContext();
  const {widgetIndex} = useParams();
  const api = useApi();
  const organization = useOrganization();

  const values: WidgetBuilderFormValues = {
    title: state.title ?? '',
    dataset: state.dataset ?? WidgetType.ERRORS,
  };

  const mutation = useMutation({
    mutationFn: (widget: Widget) => validateWidget(api, organization.slug, widget),
    onSuccess: (_data, widget) => {
      onSave({index: defined(widgetIndex) ? Number(widgetIndex) : undefined, widget});
    },
    onError: error => {
      const errorDetails =
        error instanceof RequestError && error.responseJSON
          ? flattenErrors(error.responseJSON, {})
          : {};
      if (typeof errorDetails.title === 'string') {
        setFieldErrors(form, {title: {message: errorDetails.title}});
      }
      const firstMessage = Object.values(errorDetails).find(
        (message): message is string => typeof message === 'string'
      );
      toast.error(firstMessage ?? t('Unable to save widget'));
    },
  });

  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: values,
    validators: {onDynamic: widgetBuilderFormSchema},
    onSubmit: () => {
      const widget = convertBuilderStateToWidget(state);
      const aggregates = widget.queries.flatMap(query => query.aggregates);
      trackAnalytics('dashboards_views.widget_builder.save', {
        builder_version: WidgetBuilderVersion.SLIDEOUT,
        data_set: state.dataset ?? '',
        equation_count: aggregates.filter(isEquation).length,
        new_widget: !isEditing,
        organization,
      });
      if (widget.widgetType === WidgetType.SPANS) {
        widget.datasetSource = DatasetSource.USER;
      }

      return mutation.mutateAsync(widget).catch(() => {});
    },
  });

  // The builder state is the only writer of these values: fields dispatch to
  // it, and other controls (templates, dataset cache, the spans link) replace
  // it wholesale. Mirror it into the form so zod validates what will be saved.
  useEffect(() => {
    form.setFieldValue('title', values.title);
    form.setFieldValue('dataset', values.dataset);
  }, [form, values.title, values.dataset]);

  const saveErrors = getWidgetSaveErrors(
    mutation.error,
    mutation.variables,
    convertBuilderStateToWidget(state)
  );

  return {form, saveErrors};
}

type WidgetBuilderFormApi = ReturnType<typeof useWidgetBuilderForm>['form'];

interface WidgetBuilderFormProps {
  children: (form: WidgetBuilderFormApi, saveErrors: WidgetSaveErrors) => React.ReactNode;
  isEditing: boolean;
  onSave: OnSaveWidget;
}

/**
 * Owns the widget builder's save flow. Mount it with the builder fields so
 * switching widget templates starts a fresh form.
 */
export function WidgetBuilderForm({children, isEditing, onSave}: WidgetBuilderFormProps) {
  const {form, saveErrors} = useWidgetBuilderForm({isEditing, onSave});

  return <form.AppForm form={form}>{children(form, saveErrors)}</form.AppForm>;
}
