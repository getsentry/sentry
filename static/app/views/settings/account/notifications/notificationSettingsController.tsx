import {useStore} from 'zustand';

import {Spinner as LoadingIndicator} from '@sentry/scraps/spinner';

import {OrganizationsStore} from 'sentry/stores/organizationsStore';

import {NotificationSettings} from './notificationSettings';

export default function NotificationSettingsController() {
  const loaded = useStore(OrganizationsStore, state => state.loaded);
  if (!loaded) {
    return <LoadingIndicator />;
  }
  return <NotificationSettings />;
}
