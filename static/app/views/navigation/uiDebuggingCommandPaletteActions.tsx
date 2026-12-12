import {IconFlag} from '@sentry/icons/flag';
import {IconOpen} from '@sentry/icons/open';
import {IconPlay} from '@sentry/icons/play';
import {IconSeer} from '@sentry/icons/seer';
import {IconSubscribed} from '@sentry/icons/subscribed';
import * as Sentry from '@sentry/react';

import {toast} from '@sentry/scraps/toast';

import {CMDKAction} from 'sentry/components/commandPalette/ui/cmdk';
import {DEPLOY_PREVIEW_CONFIG, NODE_ENV} from 'sentry/constants';
import {t, toggleLocaleDebug} from 'sentry/locale';
import {useNotificationPermission} from 'sentry/serviceWorker/client/useNotificationPermission';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import {copyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {
  toggleXRayMode,
  useXRayModeEnabled,
} from 'sentry/views/seerExplorer/xray/xrayModeStore';

/**
 * Opens the session replay recording the current browser session (in
 * Sentry's own org) and copies its link, so it can be shared in a bug report.
 */
async function openCurrentReplay() {
  const replay = Sentry.getReplay();
  if (!replay) {
    toast.error(t('Session Replay is not enabled for this session'));
    return;
  }

  // Upgrades a buffered replay to a session replay (keeping its id) so the
  // link resolves, or starts recording if nothing is recording yet.
  const flushed = replay.flush();

  // Only wait when there's no id yet (a buffered replay already has one), so
  // window.open stays within the user gesture and isn't popup-blocked.
  let replayId = replay.getReplayId();
  if (!replayId) {
    await flushed;
    replayId = replay.getReplayId();
  }
  if (!replayId) {
    toast.error(t('No replay is currently recording'));
    return;
  }

  const url = `https://sentry.sentry.io/explore/replays/${replayId}/`;
  // Copy first: the new tab takes focus, and the clipboard rejects writes from
  // an unfocused document.
  copyToClipboard(url, {successMessage: t('Copied replay link to clipboard')});
  window.open(url, '_blank', 'noreferrer');
}

/**
 * The cmd+k "UI Debugging" group. Each item keeps its own audience (staff,
 * Sentry employees, a feature flag, or the build environment), so the group
 * renders whenever at least one item is visible.
 */
export function UIDebuggingCommandPaletteActions() {
  const organization = useOrganization();
  const user = useUser();
  const isSentryEmployee = useIsSentryEmployee();
  const location = useLocation();
  const {supportsNotifications, permission, askNotificationPermission} =
    useNotificationPermission();
  const xrayModeEnabled = useXRayModeEnabled();

  const showAnalyticsDebug = user.isStaff;
  const showXRay = organization.features.includes('seer-xray');
  const showCurrentReplay = isSentryEmployee;
  const showOpenInProduction = NODE_ENV === 'development' || !!DEPLOY_PREVIEW_CONFIG;
  const showOpenInDevelopment = NODE_ENV === 'production' && user.isStaff;
  const showTranslationMarkers = NODE_ENV === 'development' || user.isStaff;
  const showBrowserNotifications = user.isStaff && supportsNotifications;

  if (
    !showAnalyticsDebug &&
    !showXRay &&
    !showCurrentReplay &&
    !showOpenInProduction &&
    !showOpenInDevelopment &&
    !showTranslationMarkers &&
    !showBrowserNotifications
  ) {
    return null;
  }

  return (
    <CMDKAction display={{label: t('UI Debugging')}}>
      {showAnalyticsDebug &&
        (localStorageWrapper.getItem('DEBUG_ANALYTICS') === '1' ? (
          <CMDKAction
            display={{label: 'Disable Analytics Debug Mode', icon: <IconOpen />}}
            keywords={['analytics', 'debug', 'toggle', 'amplitude', 'reload']}
            onAction={() => {
              localStorageWrapper.setItem('DEBUG_ANALYTICS', '0');
            }}
          />
        ) : (
          <CMDKAction
            display={{label: 'Enable Analytics Debug Mode', icon: <IconOpen />}}
            keywords={['analytics', 'debug', 'toggle', 'amplitude', 'reload']}
            onAction={() => {
              localStorageWrapper.setItem('DEBUG_ANALYTICS', '1');
            }}
          />
        ))}
      {showXRay && (
        <CMDKAction
          display={{
            label: xrayModeEnabled
              ? t('Disable Seer XRay Mode')
              : t('Enable Seer XRay Mode'),
            icon: <IconSeer />,
          }}
          keywords={[
            'xray',
            'x-ray',
            'seer',
            'llm context',
            'debug',
            'inspect',
            'overlay',
          ]}
          onAction={() => toggleXRayMode()}
        />
      )}
      {showCurrentReplay && (
        <CMDKAction
          display={{label: t('Open my current replay session'), icon: <IconPlay />}}
          keywords={[t('replay'), t('session'), t('bug'), t('report'), t('share')]}
          onAction={openCurrentReplay}
        />
      )}
      {showOpenInProduction && (
        <CMDKAction
          display={{label: t('Open in Production'), icon: <IconOpen />}}
          keywords={['production', 'prod', 'live']}
          onAction={() => {
            window.open(
              `https://${organization.slug}.sentry.io${location.pathname}${location.search}`,
              '_blank',
              'noreferrer'
            );
          }}
        />
      )}
      {showOpenInDevelopment && (
        <CMDKAction
          display={{label: t('Open in Development'), icon: <IconOpen />}}
          keywords={['development', 'dev', 'dev-ui', 'localhost', 'local']}
          onAction={() => {
            window.open(
              `https://${organization.slug}.dev.getsentry.net:7999${location.pathname}${location.search}`,
              '_blank',
              'noreferrer'
            );
          }}
        />
      )}
      {showTranslationMarkers && (
        <CMDKAction
          display={{label: t('Toggle Translation Markers'), icon: <IconFlag />}}
          keywords={['locale', 'debug', 'i18n', 'translation', 'markers']}
          onAction={() => {
            toggleLocaleDebug();
          }}
        />
      )}
      {showBrowserNotifications &&
        (permission === 'granted' ? (
          <CMDKAction
            display={{label: 'Browser Notifications (granted)', icon: <IconSubscribed />}}
            keywords={['notifications', 'browser', 'allow', 'permission', 'toggle']}
            onAction={() => {
              askNotificationPermission();
            }}
          />
        ) : (
          <CMDKAction
            display={{label: 'Allow Browser Notifications', icon: <IconSubscribed />}}
            keywords={['notifications', 'browser', 'allow', 'permission', 'toggle']}
            onAction={() => {
              askNotificationPermission();
            }}
          />
        ))}
    </CMDKAction>
  );
}
