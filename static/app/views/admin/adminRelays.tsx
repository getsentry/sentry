import {useState} from 'react';
import {IconDelete} from '@sentry/icons/delete';
import {useMutation} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {Table} from '@sentry/scraps/table';
import {toast} from '@sentry/scraps/toast';

import {ResultGrid, type ResultGridColumn} from 'sentry/components/resultGrid';
import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

const prettyDate = (x: string) => moment(x).format('ll LTS');

type RelayRow = {
  firstSeen: string;
  id: string;
  lastSeen: string;
  publicKey: string;
  relayId: string;
};

export default function AdminRelays() {
  // TODO: Loading not hooked up to anything?
  const [, setLoading] = useState(false);

  const {mutateAsync: deleteRelay} = useMutation({
    mutationFn: (relayId: string) =>
      fetchMutation({
        url: getApiUrl('/relays/$relayId/', {path: {relayId}}),
        method: 'DELETE',
      }),
  });

  const onDelete = async (key: string) => {
    setLoading(true);
    try {
      await deleteRelay(key);
    } catch {
      toast.error(t('Unable to delete relay'));
      // oxlint-disable-next-line react/todo
    } finally {
      setLoading(false);
    }
  };

  const getRow = (row: RelayRow) => {
    return [
      <Table.RowCell key="id">
        <strong>{row.relayId}</strong>
      </Table.RowCell>,
      <Table.RowCell key="key">{row.publicKey}</Table.RowCell>,
      <Table.RowCell key="firstSeen" justify="end">
        {prettyDate(row.firstSeen)}
      </Table.RowCell>,
      <Table.RowCell key="lastSeen" justify="end">
        {prettyDate(row.lastSeen)}
      </Table.RowCell>,
      <Table.RowCell key="tools" justify="end">
        <span className="editor-tools">
          <Confirm
            message={t('Are you sure you wish to delete this relay?')}
            onConfirm={() => void onDelete(row.id)}
          >
            <Button variant="danger" size="sm" icon={<IconDelete />}>
              {t('Remove Relay')}
            </Button>
          </Confirm>
        </span>
      </Table.RowCell>,
    ];
  };

  const columns: ResultGridColumn[] = [
    {key: 'id', label: 'Relay', width: 350},
    {key: 'key', label: 'Public Key'},
    {key: 'firstSeen', label: 'First seen', width: 150, align: 'right'},
    {key: 'lastSeen', label: 'Last seen', width: 150, align: 'right'},
    {key: 'tools', label: t('Actions'), hideLabel: true},
  ];

  return (
    <div>
      <BreadcrumbTitle title={t('Relays')} />
      <ResultGrid
        path="/manage/relays/"
        endpoint="/relays/"
        columns={columns}
        columnsForRow={getRow}
        hasSearch={false}
        sortOptions={[
          ['firstSeen', 'First seen'],
          ['lastSeen', 'Last seen'],
          ['relayId', 'Relay ID'],
        ]}
        defaultSort="firstSeen"
      />
    </div>
  );
}
