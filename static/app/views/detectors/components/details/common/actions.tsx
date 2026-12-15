import {IconCopy} from '@sentry/icons/copy';
import {IconEdit} from '@sentry/icons/edit';

import {Button, LinkButton} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {toast} from '@sentry/scraps/toast';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUpdateDetector} from 'sentry/views/detectors/hooks';
import {useDeleteDetectorMutation} from 'sentry/views/detectors/hooks/useDeleteDetectorMutation';
import {
  makeMonitorCreateSettingsPathname,
  makeMonitorDetailsPathname,
  makeMonitorTypePathname,
} from 'sentry/views/detectors/pathnames';
import {
  detectorTypeIsAvailableForCreation,
  detectorTypeIsUserCreateable,
} from 'sentry/views/detectors/utils/detectorTypeConfig';
import {
  getManagedBySentryMonitorEditTooltip,
  getNoPermissionToCreateMonitorsTooltip,
  getNoPermissionToEditMonitorTooltip,
} from 'sentry/views/detectors/utils/monitorAccessMessages';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';

export function DisableDetectorAction({detector}: {detector: Detector}) {
  const {mutate: updateDetector, isPending: isUpdating} = useUpdateDetector();

  const toggleDisabled = () => {
    const newEnabled = !detector.enabled;
    updateDetector(
      {detectorId: detector.id, enabled: newEnabled},
      {
        onSuccess: data => {
          toast.success(data.enabled ? t('Monitor enabled') : t('Monitor disabled'));
        },
      }
    );
  };

  const canEdit = useCanEditDetector({
    detectorType: detector.type,
    projectId: detector.projectId,
  });

  if (!canEdit) {
    return null;
  }

  return (
    <Button size="sm" onClick={toggleDisabled} disabled={isUpdating}>
      {detector.enabled ? t('Disable') : t('Enable')}
    </Button>
  );
}

export function EditDetectorAction({
  detector,
  canEdit: canEditOverride,
}: {
  detector: Detector;
  canEdit?: boolean;
}) {
  const organization = useOrganization();
  const canEditDetectorType = useCanEditDetector({
    detectorType: detector.type,
    projectId: detector.projectId,
  });
  const canEdit = canEditOverride ?? canEditDetectorType;

  const permissionTooltipText = detectorTypeIsUserCreateable(detector.type)
    ? getNoPermissionToEditMonitorTooltip()
    : getManagedBySentryMonitorEditTooltip();

  return (
    <Tooltip title={canEdit ? undefined : permissionTooltipText} disabled={canEdit}>
      <LinkButton
        to={`${makeMonitorDetailsPathname(organization.slug, detector.id)}edit/`}
        variant="primary"
        icon={<IconEdit />}
        size="sm"
        disabled={!canEdit}
      >
        {t('Edit')}
      </LinkButton>
    </Tooltip>
  );
}

export function DuplicateDetectorAction({detector}: {detector: Detector}) {
  const organization = useOrganization();
  const canDuplicate = useCanEditDetector({
    detectorType: detector.type,
    projectId: detector.projectId,
  });

  if (
    !organization.features.includes('monitor-duplication') ||
    // Only classifiers create monitors on their results
    (detector.type === 'metric_issue' && detector.config.classifierId !== undefined) ||
    !detectorTypeIsAvailableForCreation(detector.type, organization)
  ) {
    return null;
  }

  return (
    <Tooltip
      title={canDuplicate ? undefined : getNoPermissionToCreateMonitorsTooltip()}
      disabled={canDuplicate}
    >
      <LinkButton
        to={{
          pathname: makeMonitorCreateSettingsPathname(organization.slug),
          query: {
            detectorType: detector.type,
            duplicateFrom: detector.id,
            project: detector.projectId ?? undefined,
          },
        }}
        icon={<IconCopy />}
        size="sm"
        disabled={!canDuplicate}
        analyticsEventKey="monitor.duplicate_clicked"
        analyticsEventName="Monitors: Duplicate Clicked"
        analyticsParams={{detector_type: detector.type}}
      >
        {t('Duplicate')}
      </LinkButton>
    </Tooltip>
  );
}

export function DeleteDetectorAction({detector}: {detector: Detector}) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const {mutateAsync: deleteDetector, isPending: isDeleting} =
    useDeleteDetectorMutation();

  const handleDelete = () => {
    openConfirmModal({
      message: t('Are you sure you want to delete this monitor?'),
      confirmText: t('Delete'),
      priority: 'danger',
      onConfirm: async () => {
        await deleteDetector(detector.id);
        navigate(makeMonitorTypePathname(organization.slug, detector.type));
      },
    });
  };

  const canEdit = useCanEditDetector({
    detectorType: detector.type,
    projectId: detector.projectId,
  });

  if (!canEdit) {
    return null;
  }

  return (
    <Button variant="danger" onClick={handleDelete} disabled={isDeleting} size="sm">
      {t('Delete')}
    </Button>
  );
}
