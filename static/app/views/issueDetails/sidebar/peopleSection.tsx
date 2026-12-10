import {Text} from '@sentry/scraps/text';

import {SidebarFoldSection} from 'sentry/components/foldSection/foldSection';
import {SectionKey} from 'sentry/components/foldSection/sectionKey';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';

import {IssuePeopleHovercard, useIssuePeople} from './issuePeopleHovercard';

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
      <IssuePeopleHovercard {...people} align="start" />
    </SidebarFoldSection>
  );
}
