import {useEffect, useRef} from 'react';
import {useTheme} from '@emotion/react';
import {IconSettings} from '@sentry/icons/settings';
import {IconSliders} from '@sentry/icons/sliders';
import {IconUpload} from '@sentry/icons/upload';
import {useMutation} from '@tanstack/react-query';

import {AvatarButton} from '@sentry/scraps/avatarButton';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';

import {logout} from 'sentry/actionCreators/account';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {useApi} from 'sentry/utils/useApi';
import {useUserOptionsMutationOptions} from 'sentry/utils/useMutateUserOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {usePrimaryNavigation} from 'sentry/views/navigation/primaryNavigationContext';
import {useSettingsScope} from 'sentry/views/settings/useSettingsScope';

import {NavigationMenuHeader} from './navigationMenuHeader';

// Stable module-level component to avoid remounts when used as `renderWrapAs`
function PassthroughWrapper({children}: {children: React.ReactNode}) {
  return children;
}

export function UserDropdown() {
  const api = useApi();
  const user = useUser();
  const {layout, overlayOffset} = usePrimaryNavigation();
  const portalContainerRef = useRef<HTMLElement | null>(null);
  const theme = useTheme();
  const {mutate: updateOptions} = useMutation(useUserOptionsMutationOptions());
  const organization = useOrganization({allowNull: true});
  const {scope: settingsScope} = useSettingsScope();

  const trackSettingsClicked = () => {
    // The user menu stays visible in settings, where this is not an entry point.
    if (settingsScope) {
      return;
    }
    trackAnalytics('settings.entry_point_clicked', {
      organization,
      entry_point: 'user_menu',
    });
  };

  useEffect(() => {
    portalContainerRef.current = document.body;
  }, []);

  function handleLogout() {
    logout(api);
  }

  const identifier = user.email || user.username || user.id || user.ip_address;
  const name = user.name || user.email || user.username || '';

  const avatarProps =
    user.avatar?.avatarType === 'upload' && user.avatar.avatarUrl
      ? {type: 'upload' as const, uploadUrl: user.avatar.avatarUrl, identifier, name}
      : user.avatar?.avatarType === 'gravatar' && user.email
        ? {
            type: 'gravatar' as const,
            gravatarId: user.email.toLowerCase(),
            identifier,
            name,
          }
        : {type: 'letter_avatar' as const, identifier, name};

  return (
    <DropdownMenu
      usePortal
      size="md"
      portalContainerRef={portalContainerRef}
      zIndex={theme.zIndex.modal}
      renderWrapAs={PassthroughWrapper}
      position={layout === 'mobile' ? 'bottom' : 'right-end'}
      offset={overlayOffset}
      minMenuWidth={224}
      trigger={triggerProps => (
        <AvatarButton
          {...triggerProps}
          aria-label={user.email}
          avatar={avatarProps}
          analyticsEventKey="navigation.primary_item_clicked"
          analyticsEventName="Navigation: Primary Item Clicked"
          analyticsParams={{item: 'account'}}
        />
      )}
      menuTitle={<NavigationMenuHeader user={user} organization={organization} />}
      items={[
        {
          key: 'account-actions',
          children: [
            {
              key: 'settings',
              label: t('Settings'),
              leadingItems: <IconSettings size="md" />,
              to: '/settings/account/',
              onAction: trackSettingsClicked,
            },
            {
              key: 'preferences',
              label: t('Preferences'),
              leadingItems: <IconSliders size="md" />,
              submenu: true,
              children: [
                {
                  key: 'theme',
                  label: t('Theme'),
                  children: [
                    {
                      key: 'theme-system',
                      label: t('Default to system'),
                      isSelected: user.options.theme === 'system',
                      onAction: () => updateOptions({theme: 'system'}),
                    },
                    {
                      key: 'theme-light',
                      label: t('Light'),
                      isSelected: user.options.theme === 'light',
                      onAction: () => updateOptions({theme: 'light'}),
                    },
                    {
                      key: 'theme-dark',
                      label: t('Dark'),
                      isSelected: user.options.theme === 'dark',
                      onAction: () => updateOptions({theme: 'dark'}),
                    },
                  ],
                },
                {
                  key: 'time-format',
                  label: t('Time Format'),
                  children: [
                    {
                      key: 'time-format-false',
                      label: t('12 hour'),
                      isSelected: !user.options.clock24Hours,
                      onAction: () => updateOptions({clock24Hours: false}),
                    },
                    {
                      key: 'time-format-true',
                      label: t('24 hour'),
                      isSelected: user.options.clock24Hours,
                      onAction: () => updateOptions({clock24Hours: true}),
                    },
                  ],
                },
              ],
            },
            {
              key: 'admin',
              label: t('Admin'),
              to: '/manage/',
              hidden: !isActiveSuperuser(),
            },
          ],
        },
        {
          key: 'signout',
          label: t('Sign Out'),
          leadingItems: <IconUpload style={{transform: 'rotate(270deg)'}} />,
          priority: 'danger' as const,
          onAction: handleLogout,
        },
      ]}
    />
  );
}
