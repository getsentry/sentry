import {Stack} from '@sentry/scraps/layout';

import * as Layout from 'sentry/components/layouts/thirds';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TopBar} from 'sentry/views/navigation/topBar';

import {getUsersPathname, USERS_TITLE, UsersPageFilters} from './common';
import {UserDetailContent} from './userDetail';

/**
 * One user: their numbers, who they are, and their sessions, timeline and issues.
 */
export function UserPage({userId}: {userId: string}) {
  const organization = useOrganization();

  return (
    <Layout.Body>
      <TopBar.Slot
        name="breadcrumbs"
        title={{
          type: 'page-title',
          label: t('User %s', userId),
          trailingActions: {
            type: 'copy',
            text: userId,
            label: t('Copy user ID'),
            tooltip: t('Copy user ID'),
          },
        }}
        items={[
          {type: 'link', label: USERS_TITLE, to: getUsersPathname(organization.slug)},
        ]}
      />
      <Layout.Main width="full">
        <Stack gap="lg">
          <UsersPageFilters />
          <UserDetailContent userId={userId} />
        </Stack>
      </Layout.Main>
    </Layout.Body>
  );
}
