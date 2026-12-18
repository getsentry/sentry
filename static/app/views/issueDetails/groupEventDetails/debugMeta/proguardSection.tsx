import {IconOpen} from '@sentry/icons/open';

import {LinkButton} from '@sentry/scraps/button';

import {KeyValueTableCard} from 'sentry/components/tables/keyValueTable/keyValueTableCard';
import {t} from 'sentry/locale';
import type {EntryDebugMeta} from 'sentry/types/event';
import type {Project} from 'sentry/types/project';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

interface ProguardSectionProps {
  data: EntryDebugMeta['data'];
  projectSlug: Project['slug'];
}

export function ProguardSection({data, projectSlug}: ProguardSectionProps) {
  const organization = useOrganization();

  const proguardImage = data.images?.find(image => image?.type === 'proguard');
  const uuid = proguardImage?.uuid;

  if (!uuid) {
    return null;
  }

  return (
    <FoldSection
      title={t('ProGuard Mapping')}
      sectionKey={SectionKey.PROGUARD}
      initialCollapse
    >
      <KeyValueTableCard
        variant="label"
        contentItems={[
          {
            item: {
              key: 'uuid',
              subject: t('UUID'),
              value: uuid,
              actionButtonAlwaysVisible: true,
              actionButton: (
                <LinkButton
                  size="xs"
                  icon={<IconOpen />}
                  tooltipProps={{
                    title: t(
                      'Search for this mapping file in the %s project settings',
                      projectSlug
                    ),
                  }}
                  aria-label={t('Open in Settings')}
                  to={{
                    pathname: `/settings/${organization.slug}/projects/${projectSlug}/debug-symbols/`,
                    query: {query: uuid},
                  }}
                />
              ),
            },
          },
        ]}
      />
    </FoldSection>
  );
}
