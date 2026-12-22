import {Fragment} from 'react';

import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {useDetailedProject} from 'sentry/utils/project/useDetailedProject';
import type {RendererExtra} from 'sentry/views/explore/logs/fieldRenderers';
import {TraceItemMetaInfo} from 'sentry/views/explore/utils';

export function AnnotatedAttributeTooltip({
  children,
  extra,
  fieldKey,
}: {
  children: React.ReactNode;
  extra: Pick<RendererExtra, 'traceItemMeta' | 'organization' | 'project'>;
  fieldKey?: string;
}) {
  // Fetch full project details including `project.relayPiiConfig`
  // That property is not normally available in the store.
  // Taken from FilteredAnnotatedTextValue.tsx
  const {data: projectDetails} = useDetailedProject(
    {orgSlug: extra.organization.slug, projectSlug: extra.project?.slug ?? ''},
    {
      retry: false,
      enabled: !!extra.project?.slug && !!fieldKey && !!extra.traceItemMeta,
      notifyOnChangeProps: ['data'],
    }
  );

  // Check if there's meta information for this field
  if (!fieldKey || !extra.traceItemMeta) {
    return <Fragment>{children}</Fragment>;
  }

  const metaTooltip = TraceItemMetaInfo.getTooltipText(
    fieldKey,
    extra.traceItemMeta,
    extra.organization,
    projectDetails
  );

  if (!metaTooltip) {
    return <Fragment>{children}</Fragment>;
  }

  return (
    <Tooltip aria-label={t('Data scrubbing')} title={metaTooltip}>
      {children}
    </Tooltip>
  );
}
