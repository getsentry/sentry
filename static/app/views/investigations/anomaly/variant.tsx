import {CompactSelect} from '@sentry/scraps/compactSelect';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {t} from 'sentry/locale';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Prototype switch between two anomaly UIs: a separate Anomalies page under Explore,
 * or the anomaly shown at the top of each investigation notebook.
 */
export type AnomalyVariant = 'page' | 'notebook';

export function useAnomalyVariant() {
  return useLocalStorageState<AnomalyVariant>('anomaly-ui-variant', 'page');
}

export function AnomalyVariantSwitcher() {
  const organization = useOrganization({allowNull: true});
  const [variant, setVariant] = useAnomalyVariant();
  if (!organization?.features.includes('investigations')) {
    return null;
  }
  return (
    <CompactSelect
      size="sm"
      value={variant}
      onChange={option => setVariant(option.value)}
      options={[
        {value: 'page', label: t('Anomalies page')},
        {value: 'notebook', label: t('Anomaly in notebook')},
      ]}
      trigger={props => (
        <OverlayTrigger.Button {...props} size="sm">
          {variant === 'page' ? t('UI: Anomalies page') : t('UI: In notebook')}
        </OverlayTrigger.Button>
      )}
    />
  );
}
