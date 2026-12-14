import {createContext, useContext, useEffect} from 'react';
import {useQueryStates} from 'nuqs';

import {
  defaultFormOptions,
  setFieldErrors,
  useScrapsForm,
  type FieldErrors,
} from '@sentry/scraps/form';
import {toast} from '@sentry/scraps/toast';

import {getWorkflowEngineResponseErrorMessage} from 'sentry/components/workflowEngine/getWorkflowEngineResponseErrorMessage';
import {t} from 'sentry/locale';
import type {
  BaseDetectorUpdatePayload,
  Detector,
  DetectorType,
} from 'sentry/types/workflowEngine/detectors';
import {trackAnalytics} from 'sentry/utils/analytics';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {requestErrorToFieldErrors} from 'sentry/utils/requestError/requestErrorToFieldErrors';
import {pageFilterParsers} from 'sentry/utils/url/pageFilterParsers';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {useCreateDetector, useUpdateDetector} from 'sentry/views/detectors/hooks';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';
import {hasDetectorWriteAccess} from 'sentry/views/detectors/utils/permissions';

import {getDetectorAnalyticsPayload} from './common/getDetectorAnalyticsPayload';
import {useDetectorDraft, type DetectorDraftSchema} from './scraps/common/detectorDraft';

export interface DetectorBaseValues {
  description: string | null;
  name: string;
  owner: string;
  projectId: string;
  workflowIds: string[];
  environment?: string;
  query?: string;
}

interface DetectorFormOptions<T> {
  defaultValues: T;
  formDataToEndpointPayload: (values: T) => BaseDetectorUpdatePayload;
  mapFormErrors?: (
    response: RequestError['responseJSON'],
    values: T
  ) => RequestError['responseJSON'];
}

function getMappedFieldErrors<T extends DetectorBaseValues>(
  response: NonNullable<RequestError['responseJSON']>,
  formValues: T
): FieldErrors<T> {
  const fieldErrors: Record<string, {message: string}> = {};

  for (const [key, value] of Object.entries(response)) {
    if (!(key in formValues)) {
      continue;
    }

    const message = Array.isArray(value) && value.length > 0 ? String(value[0]) : value;
    if (typeof message === 'string') {
      fieldErrors[key] = {message};
    }
  }

  return fieldErrors;
}

function useDetectorForm<T extends DetectorBaseValues>({
  defaultValues,
  mapFormErrors,
  submit,
  errorMessage,
  onChange,
  onSubmitInvalid,
}: Omit<DetectorFormOptions<T>, 'formDataToEndpointPayload'> & {
  errorMessage: string;
  submit: (value: T) => Promise<void>;
  onChange?: (values: T, previous: T) => void;
  onSubmitInvalid?: () => void;
}) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues,
    onSubmitInvalid: context => {
      defaultFormOptions.onSubmitInvalid?.(context);
      onSubmitInvalid?.();
    },
    onSubmit: async ({value, formApi}) => {
      try {
        await submit(value);
      } catch (error) {
        let message: string | undefined;
        if (error instanceof RequestError) {
          const {responseJSON} = error;
          const mappedResponse = mapFormErrors?.(responseJSON, value);
          const formValues = formApi.state.values;
          setFieldErrors(
            formApi,
            mappedResponse
              ? getMappedFieldErrors(mappedResponse, formValues)
              : requestErrorToFieldErrors(error, formValues)
          );
          message =
            getWorkflowEngineResponseErrorMessage(responseJSON) ??
            getWorkflowEngineResponseErrorMessage(mappedResponse);
        }
        toast.error(message ?? errorMessage);
      }
    },
  });

  useEffect(() => {
    if (!onChange) {
      return;
    }

    let previous = form.state.values;
    const subscription = form.store.subscribe(({values}) => {
      if (values !== previous) {
        const oldValues = previous;
        previous = values;
        onChange(values, oldValues);
      }
    });

    return () => subscription.unsubscribe();
  }, [form, onChange]);

  return form;
}

export type DetectorForm<T extends DetectorBaseValues> = ReturnType<
  typeof useDetectorForm<T>
>;

export function createDetectorFormContext<T extends DetectorBaseValues>() {
  const FormContext = createContext<DetectorForm<T> | null>(null);
  return {
    FormContext,
    useForm: function useDetectorTypeForm() {
      const form = useContext(FormContext);
      if (!form) {
        throw new Error(
          'Detector form fields must be rendered inside their form provider'
        );
      }
      return form;
    },
  };
}

export function useNewDetectorForm<T extends DetectorBaseValues>({
  defaultValues,
  detectorType,
  draftSchema,
  formDataToEndpointPayload,
  ...options
}: DetectorFormOptions<T> & {
  detectorType: DetectorType;
  draftSchema?: DetectorDraftSchema<T>;
}) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const {projects} = useProjects();
  const [{project: urlProjectIds, environment: urlEnvironments}] =
    useQueryStates(pageFilterParsers);
  const {initialValues: draft, onChange} = useDetectorDraft(draftSchema);
  const {mutateAsync: createDetector} = useCreateDetector({showErrorToast: false});

  const writableProjects = projects.filter(project =>
    hasDetectorWriteAccess({organization, project})
  );
  const requestedProjectId = [
    draft?.projectId,
    defaultValues.projectId,
    urlProjectIds[0],
  ].find(id => writableProjects.some(project => project.id === id));
  const projectId =
    requestedProjectId ??
    writableProjects.toSorted(
      (a, b) =>
        Number(b.isMember) - Number(a.isMember) ||
        Number(b.isBookmarked) - Number(a.isBookmarked)
    )[0]?.id ??
    '';

  const initialValues = {
    ...defaultValues,
    ...Object.fromEntries(
      Object.entries(draft ?? {}).filter(([, value]) => value !== undefined)
    ),
    projectId,
  };
  if ('environment' in defaultValues) {
    initialValues.environment =
      draft?.environment ??
      (defaultValues.projectId ? defaultValues.environment : urlEnvironments[0]) ??
      '';
  }

  function trackInvalid() {
    trackAnalytics('monitor.created', {
      organization,
      detector_type: detectorType,
      success: false,
    });
  }

  return useDetectorForm({
    ...options,
    defaultValues: initialValues,
    errorMessage: t('Unable to create monitor'),
    onChange,
    onSubmitInvalid: trackInvalid,
    submit: async values => {
      const payload = formDataToEndpointPayload(values);
      try {
        const detector = await createDetector(payload);
        trackAnalytics('monitor.created', {
          organization,
          ...getDetectorAnalyticsPayload(detector),
          success: true,
        });
        toast.success(t('Monitor created'));
        navigate(makeMonitorDetailsPathname(organization.slug, detector.id));
      } catch (error) {
        trackInvalid();
        throw error;
      }
    },
  });
}

export function useEditDetectorForm<T extends DetectorBaseValues>({
  detector,
  formDataToEndpointPayload,
  ...options
}: DetectorFormOptions<T> & {detector: Detector}) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const {mutateAsync: updateDetector} = useUpdateDetector({showErrorToast: false});

  return useDetectorForm({
    ...options,
    errorMessage: t('Unable to update monitor'),
    submit: async values => {
      const result = await updateDetector({
        detectorId: detector.id,
        ...formDataToEndpointPayload(values),
      });
      trackAnalytics('monitor.updated', {
        organization,
        ...getDetectorAnalyticsPayload(result),
      });
      toast.success(t('Monitor updated'));
      navigate(makeMonitorDetailsPathname(organization.slug, result.id));
    },
  });
}
