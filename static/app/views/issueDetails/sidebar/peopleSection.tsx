import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {SidebarFoldSection} from 'sentry/views/issueDetails/foldSection';

import {ParticipantList, useIssuePeople} from './participantList';

export function PeopleSection(group: Pick<Group, 'participants' | 'seenBy'>) {
  const people = useIssuePeople(group);
  if (!people) {
    return null;
  }

  return (
    <SidebarFoldSection
      title={<Text size="md">{t('People')}</Text>}
      sectionKey={SectionKey.PEOPLE}
    >
      <ParticipantList {...people} align="start" />
    </SidebarFoldSection>
  );
}
