import type * as React from 'react';
import {useParams} from 'react-router';
import {useMutation} from '@tanstack/react-query';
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
import {useCacheBuilderState} from 'sentry/views/dashboards/widgetBuilder/hooks/useCacheBuilderState';
import {useSegmentSpanWidgetState} from 'sentry/views/dashboards/widgetBuilder/hooks/useSegmentSpanWidgetState';
import {BuilderStateAction} from 'sentry/views/dashboards/widgetBuilder/hooks/useWidgetBuilderState';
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

type OnSaveWidget = (params: {index: number | undefined; widget: Widget}) => void;

function useWidgetBuilderForm({
  isEditing,
  onSave,
}: {
  isEditing: boolean;
  onSave: OnSaveWidget;
}) {
  const {state, dispatch} = useWidgetBuilderContext();
  const {cacheBuilderState, restoreOrSetBuilderState} = useCacheBuilderState();
  const {setSegmentSpanBuilderState} = useSegmentSpanWidgetState();
  const {widgetIndex} = useParams();
  const api = useApi();
  const organization = useOrganization();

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
    defaultValues: {
      title: state.title ?? '',
      dataset: state.dataset ?? WidgetType.ERRORS,
    } satisfies WidgetBuilderFormValues,
    validators: {onDynamic: widgetBuilderFormSchema},
    // The form owns title and dataset. Every change to them goes through the
    // form, and the builder state (URL, preview, saved widget) follows here.
    listeners: {
      onChange: ({fieldApi, formApi}) => {
        if (fieldApi.name === 'title') {
          dispatch(
            {type: BuilderStateAction.SET_TITLE, payload: formApi.getFieldValue('title')},
            {debounceUrl: true}
          );
        }
        if (fieldApi.name === 'dataset') {
          const previousDataset = state.dataset ?? WidgetType.ERRORS;
          const nextDataset = formApi.getFieldValue('dataset');
          cacheBuilderState(previousDataset);
          if (
            previousDataset === WidgetType.TRANSACTIONS &&
            nextDataset === WidgetType.SPANS
          ) {
            // Transaction widgets migrate to spans, keeping their query.
            setSegmentSpanBuilderState();
          } else {
            restoreOrSetBuilderState(nextDataset);
          }
        }
      },
      onBlur: ({fieldApi, formApi}) => {
        if (fieldApi.name === 'title') {
          dispatch({
            type: BuilderStateAction.SET_TITLE,
            payload: formApi.getFieldValue('title'),
          });
        }
      },
    },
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

  return form;
}

type WidgetBuilderFormApi = ReturnType<typeof useWidgetBuilderForm>;

interface WidgetBuilderFormProps {
  children: (form: WidgetBuilderFormApi) => React.ReactNode;
  isEditing: boolean;
  onSave: OnSaveWidget;
}

/**
 * Owns the widget builder's save flow. Mount it with the builder fields so
 * switching widget templates starts a fresh form.
 */
export function WidgetBuilderForm({children, isEditing, onSave}: WidgetBuilderFormProps) {
  const form = useWidgetBuilderForm({isEditing, onSave});

  return <form.AppForm form={form}>{children(form)}</form.AppForm>;
}
