import {useLocation} from 'react-router';
import {IconFlag} from '@sentry/icons/flag';
import {IconGraph} from '@sentry/icons/graph';
import {IconOpen} from '@sentry/icons/open';
import {IconPlay} from '@sentry/icons/play';
import {IconSeer} from '@sentry/icons/seer';
import {IconSubscribed} from '@sentry/icons/subscribed';
import * as Sentry from '@sentry/react';

import {toast} from '@sentry/scraps/toast';

import {CMDKAction} from 'sentry/components/commandPalette/ui/cmdk';
import {DEPLOY_PREVIEW_CONFIG} from 'sentry/constants';
import {NODE_ENV} from 'sentry/constants/env';
import {t, toggleLocaleDebug} from 'sentry/locale';
import {useNotificationPermission} from 'sentry/serviceWorker/client/useNotificationPermission';
import {
  setAnalyticsXRayEnabled,
  useAnalyticsXRayEnabled,
  useCanUseAnalyticsXRay,
} from 'sentry/utils/analytics/analyticsXRay';
import {copyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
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
 * The cmd+k "UI Debugging" group of staff-only tools. Open in Production and
 * Open in Development only show where the other environment is a different
 * site, and Browser Notifications only where the browser supports them.
 */
export function UIDebuggingCommandPaletteActions() {
  const organization = useOrganization();
  const user = useUser();
  const location = useLocation();
  const {supportsNotifications, permission, askNotificationPermission} =
    useNotificationPermission();
  const xrayModeEnabled = useXRayModeEnabled();
  const canUseAnalyticsXRay = useCanUseAnalyticsXRay();
  const analyticsXRayEnabled = useAnalyticsXRayEnabled('areas');
  const analyticsXRayButtonsEnabled = useAnalyticsXRayEnabled('buttons');
  // A number serializes to the bare '1' that analytics code reads from storage;
  // a string or boolean would be stored as '"1"' or 'true'.
  const [analyticsDebug, setAnalyticsDebug] = useLocalStorageState<0 | 1>(
    'DEBUG_ANALYTICS',
    0
  );
  const analyticsDebugEnabled = analyticsDebug === 1;

  if (!user.isStaff) {
    return null;
  }

  return (
    <CMDKAction display={{label: t('UI Debugging')}}>
      <CMDKAction
        display={{
          label: analyticsDebugEnabled
            ? 'Disable Analytics Debug Mode'
            : 'Enable Analytics Debug Mode',
          icon: <IconOpen />,
        }}
        keywords={['analytics', 'debug', 'toggle', 'amplitude', 'reload']}
        onAction={() => setAnalyticsDebug(analyticsDebugEnabled ? 0 : 1)}
      />
      <CMDKAction
        display={{
          label: xrayModeEnabled
            ? t('Disable Seer XRay Mode')
            : t('Enable Seer XRay Mode'),
          icon: <IconSeer />,
        }}
        keywords={['xray', 'x-ray', 'seer', 'llm context', 'debug', 'inspect', 'overlay']}
        onAction={() => toggleXRayMode()}
      />
      {canUseAnalyticsXRay && (
        <CMDKAction
          display={{
            label: analyticsXRayEnabled
              ? t('Disable Analytics X-ray Mode')
              : t('Enable Analytics X-ray Mode'),
            icon: <IconGraph type="area" />,
          }}
          keywords={[
            'xray',
            'x-ray',
            'analytics',
            'analytics area',
            'tracking',
            'debug',
            'overlay',
          ]}
          onAction={() => setAnalyticsXRayEnabled('areas', !analyticsXRayEnabled)}
        />
      )}
      {canUseAnalyticsXRay && (
        <CMDKAction
          display={{
            label: analyticsXRayButtonsEnabled
              ? t('Hide Tracked Buttons')
              : t('Show Tracked Buttons'),
            icon: <IconGraph type="area" />,
          }}
          keywords={[
            'xray',
            'x-ray',
            'analytics',
            'analytics button',
            'tracking',
            'debug',
            'overlay',
          ]}
          onAction={() =>
            setAnalyticsXRayEnabled('buttons', !analyticsXRayButtonsEnabled)
          }
        />
      )}
      <CMDKAction
        display={{label: t('Open my current replay session'), icon: <IconPlay />}}
        keywords={[t('replay'), t('session'), t('bug'), t('report'), t('share')]}
        onAction={openCurrentReplay}
      />
      {(NODE_ENV === 'development' || DEPLOY_PREVIEW_CONFIG) && (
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
      {NODE_ENV === 'production' && (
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
      <CMDKAction
        display={{label: t('Toggle Translation Markers'), icon: <IconFlag />}}
        keywords={['locale', 'debug', 'i18n', 'translation', 'markers']}
        onAction={() => {
          toggleLocaleDebug();
        }}
      />
      {supportsNotifications &&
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
