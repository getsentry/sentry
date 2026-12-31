import {t} from 'sentry/locale';

import {DataScrubFormModal, type DataScrubFormModalProps} from './dataScrubFormModal';

type Props = Omit<DataScrubFormModalProps, 'title' | 'rule'>;

export function Add(props: Props) {
  return (
    <DataScrubFormModal {...props} title={t('Add an advanced data scrubbing rule')} />
  );
}
