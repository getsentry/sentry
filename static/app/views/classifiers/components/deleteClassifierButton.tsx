import {useNavigate} from 'react-router';
import {IconDelete} from '@sentry/icons/delete';
import {IconEllipsis} from '@sentry/icons/ellipsis';

import {openConfirmModal} from '@sentry/scraps/confirm';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useCanEditClassifier} from 'sentry/views/classifiers/hooks/useCanEditClassifier';
import {useDeleteClassifier} from 'sentry/views/classifiers/hooks/useClassifier';
import type {TelemetryClassifier} from 'sentry/views/classifiers/types';
import {getClassifiersPath} from 'sentry/views/classifiers/utils';

/**
 * Design prototype: Delete lives in an overflow ("…") menu instead of a
 * standalone red button, matching Issue Details and Investigations.
 */
export function ClassifierOverflowMenu({classifier}: {classifier: TelemetryClassifier}) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const canEdit = useCanEditClassifier(classifier);
  const {mutate: deleteClassifier, isPending} = useDeleteClassifier(classifier.id);

  const handleDelete = () => {
    openConfirmModal({
      message: t(
        'Are you sure you want to delete this classifier? This action cannot be undone.'
      ),
      confirmText: t('Delete'),
      priority: 'danger',
      onConfirm: () =>
        deleteClassifier(undefined, {
          onSuccess: () => {
            toast.success(t('Classifier deleted'));
            navigate(getClassifiersPath(organization.slug));
          },
          onError: () => {
            toast.error(t('Failed to delete classifier'));
          },
        }),
    });
  };

  return (
    <DropdownMenu
      position="bottom-end"
      usePortal
      items={[
        {
          key: 'delete',
          label: t('Delete'),
          leadingItems: <IconDelete />,
          priority: 'danger',
          disabled: isPending || !canEdit,
          tooltip: canEdit
            ? undefined
            : t('You do not have permission to delete this classifier'),
          onAction: handleDelete,
        },
      ]}
      trigger={triggerProps => (
        <OverlayTrigger.IconButton
          {...triggerProps}
          icon={<IconEllipsis />}
          aria-label={t('More classifier actions')}
        />
      )}
    />
  );
}
