import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';

import {CompactSelect, MenuComponents} from '@sentry/scraps/compactSelect';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {toast} from '@sentry/scraps/toast';

import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t, tn} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';

interface PackProjectState {
  enabled: boolean;
  projectId: number;
  slug: string;
  classifiers?: number[];
  dashboard?: number | null;
  detectors?: number[];
  enabledAt?: string;
  markers?: number[];
}

interface PackResponse {
  contents: {
    classifiers: string[];
    markers: Array<{name: string; query: string}>;
    monitors: string[];
    widgets: string[];
  };
  projects: PackProjectState[];
}

const PACK_URL =
  '/organizations/$organizationIdOrSlug/sessions-v2/agent-health/' as const;

/**
 * The AI agent health pack as one header action: a project picker where a
 * checked project has the pack on. Checking one adds its markers, classifiers,
 * monitors and dashboard; unchecking removes them.
 */
export function AgentHealthPackSetup() {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {selection, isReady} = usePageFilters();
  const options = apiOptions.as<PackResponse>()(PACK_URL, {
    path: {organizationIdOrSlug: organization.slug},
    query: {project: selection.projects},
    staleTime: 30_000,
  });
  const {data} = useQuery({...options, enabled: isReady});
  const toggle = useMutation({
    mutationFn: (variables: {enabled: boolean; projectId: number}) =>
      fetchMutation<PackProjectState>({
        url: getApiUrl(PACK_URL, {path: {organizationIdOrSlug: organization.slug}}),
        method: 'PUT',
        data: variables,
      }),
    onSuccess: state => {
      toast.success(
        state.enabled
          ? t('AI agent health set up for %s', state.slug)
          : t('AI agent health removed from %s', state.slug)
      );
      queryClient.invalidateQueries({queryKey: options.queryKey});
    },
    onError: () => toast.error(t('Could not change the AI agent health pack.')),
  });

  if (!data) {
    return null;
  }
  const {contents, projects} = data;
  const enabled = projects.filter(project => project.enabled);

  return (
    <CompactSelect
      multiple
      search
      size="sm"
      disabled={toggle.isPending}
      menuTitle={t('AI agent health')}
      options={projects.map(project => ({value: project.projectId, label: project.slug}))}
      value={enabled.map(project => project.projectId)}
      onChange={selected => {
        const next = new Set(selected.map(option => option.value));
        const changed = projects.find(
          project => next.has(project.projectId) !== project.enabled
        );
        if (changed) {
          toggle.mutate({projectId: changed.projectId, enabled: !changed.enabled});
        }
      }}
      menuFooter={
        <MenuComponents.Alert variant="muted">
          {t(
            'Adds %s, %s, %s and a dashboard to each checked project.',
            tn('%s health marker', '%s health markers', contents.markers.length),
            tn('%s classifier', '%s classifiers', contents.classifiers.length),
            tn('%s monitor', '%s monitors', contents.monitors.length)
          )}
        </MenuComponents.Alert>
      }
      trigger={triggerProps => (
        <OverlayTrigger.Button {...triggerProps} size="sm">
          {enabled.length
            ? tn('Agent health: %s project', 'Agent health: %s projects', enabled.length)
            : t('Set up agent health')}
        </OverlayTrigger.Button>
      )}
    />
  );
}
