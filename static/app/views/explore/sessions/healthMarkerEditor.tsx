import {Fragment, useState} from 'react';

import {Button, LinkButton} from '@sentry/scraps/button';
import {Input} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  isValidMarkerQuery,
  markerCountField,
  markerRateField,
  useDeleteHealthMarker,
  useSaveHealthMarker,
  useSessionsAggregates,
} from './api';
import {canAlertOnMarker, makeMarkerAlertTarget} from './monitorLinks';
import {SessionsSearchBar} from './sessionsSearchBar';
import type {HealthMarker, HealthMarkerKind} from './types';

interface HealthMarkerEditorProps extends ModalRenderProps {
  /**
   * The marker to edit; a new marker when left out.
   */
  marker?: HealthMarker;
}

/**
 * Adds or edits a health marker: a saved session query whose share of sessions
 * the Health page charts. The preview counts the sessions it matches under the
 * page's current filters.
 */
export function HealthMarkerEditor({
  Header,
  Body,
  Footer,
  closeModal,
  marker,
}: HealthMarkerEditorProps) {
  const [name, setName] = useState(marker?.name ?? '');
  const [query, setQuery] = useState(marker?.query ?? '');
  const [kind, setKind] = useState<HealthMarkerKind>(marker?.kind ?? 'session');
  const saveMarker = useSaveHealthMarker();
  const deleteMarker = useDeleteHealthMarker();
  const organization = useOrganization();
  const isEditing = marker !== undefined;
  const isValid = name.trim().length > 0 && isValidMarkerQuery(query);

  const onSave = () => {
    saveMarker.mutate(
      {
        id: marker?.id,
        payload: {name: name.trim(), query: query.trim(), kind, projectId: null},
      },
      {
        onSuccess: () => {
          toast.success(isEditing ? t('Health marker saved') : t('Health marker added'));
          closeModal();
        },
        onError: () => toast.error(t('Could not save the health marker')),
      }
    );
  };

  const onDelete = () => {
    if (!marker) {
      return;
    }
    deleteMarker.mutate(marker.id, {
      onSuccess: () => {
        toast.success(t('Health marker deleted'));
        closeModal();
      },
      onError: () => toast.error(t('Could not delete the health marker')),
    });
  };

  const isBusy = saveMarker.isPending || deleteMarker.isPending;

  return (
    <Fragment>
      <Header title={isEditing ? t('Edit Health Marker') : t('Add Health Marker')} />
      <Body>
        <Stack gap="xl">
          <Stack gap="sm">
            <Text as="label" bold htmlFor="health-marker-name">
              {t('Name')}
            </Text>
            <Input
              id="health-marker-name"
              autoFocus
              placeholder={t('e.g. Checkout failed')}
              value={name}
              onChange={e => setName(e.target.value)}
            />
          </Stack>
          <Stack gap="sm">
            <Text bold>{t('Sessions matching')}</Text>
            <SessionsSearchBar
              initialQuery={query}
              searchSource="sessions-health-marker"
              onSearch={setQuery}
              onChange={setQuery}
              placeholder={t('e.g. session.status:abnormal os.name:Linux')}
            />
            {query.includes('`') && (
              <Text size="sm" variant="danger">
                {t('A marker query cannot contain a backtick.')}
              </Text>
            )}
          </Stack>
          <Stack gap="sm">
            <Text bold>{t('Backed by')}</Text>
            <SegmentedControl<HealthMarkerKind>
              aria-label={t('Marker kind')}
              value={kind}
              onChange={setKind}
            >
              <SegmentedControl.Item key="session">{t('Session')}</SegmentedControl.Item>
              <SegmentedControl.Item key="conversation">
                {t('Conversation')}
              </SegmentedControl.Item>
            </SegmentedControl>
            <Text size="sm" variant="muted">
              {kind === 'session'
                ? t('Matches the attributes of the session itself.')
                : t(
                    'Matches classifier results on the conversations in the session, like user_frustrated:true.'
                  )}
            </Text>
          </Stack>
          {isValidMarkerQuery(query) && <MarkerPreview query={query} />}
        </Stack>
      </Body>
      <Footer>
        <Flex justify="between" width="100%">
          <Flex gap="md">
            {isEditing && !marker.isDefault && (
              <Button variant="danger" onClick={onDelete} disabled={isBusy}>
                {t('Delete')}
              </Button>
            )}
            {isEditing && canAlertOnMarker(marker) && (
              <LinkButton
                to={makeMarkerAlertTarget(organization, marker)}
                onClick={closeModal}
              >
                {t('Create Alert')}
              </LinkButton>
            )}
          </Flex>
          <Flex gap="md">
            <Button onClick={closeModal} disabled={isBusy}>
              {t('Cancel')}
            </Button>
            <Button
              variant="primary"
              onClick={onSave}
              disabled={!isValid || isBusy || marker?.isDefault}
            >
              {isEditing ? t('Save Changes') : t('Add Marker')}
            </Button>
          </Flex>
        </Flex>
      </Footer>
    </Fragment>
  );
}

function MarkerPreview({query}: {query: string}) {
  const countField = markerCountField(query);
  const rateField = markerRateField(query);
  const {data, isPending, isError} = useSessionsAggregates({
    fields: [countField, rateField],
    query: '',
    perPage: 1,
  });
  const row = data?.data?.[0];
  const count = row?.[countField];
  const rate = row?.[rateField];

  let content: React.ReactNode;
  if (isPending) {
    content = t('Counting sessions…');
  } else if (isError || typeof count !== 'number') {
    content = t('Could not count the sessions this query matches.');
  } else {
    content = t(
      '%s sessions (%s) match in the selected period.',
      count.toLocaleString(),
      formatPercentage(typeof rate === 'number' ? rate : 0)
    );
  }

  return (
    <Text size="sm" variant="muted" data-test-id="health-marker-preview">
      {content}
    </Text>
  );
}
