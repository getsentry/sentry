import {t} from 'sentry/locale';
import type {Rule} from 'sentry/views/settings/components/dataScrubbing/types';

import {DataScrubFormModal, type DataScrubFormModalProps} from './dataScrubFormModal';

type Props = Omit<DataScrubFormModalProps, 'title'> & {rule: Rule};

export function Edit(props: Props) {
  return (
    <DataScrubFormModal {...props} title={t('Edit an advanced data scrubbing rule')} />
  );
}
