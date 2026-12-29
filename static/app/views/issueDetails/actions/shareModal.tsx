import {Fragment, useRef, useState} from 'react';
import styled from '@emotion/styled';
import {IconRefresh} from '@sentry/icons/refresh';
import {useQueryClient} from '@tanstack/react-query';
import {useStore} from 'zustand';

import {Button} from '@sentry/scraps/button';
import {Checkbox} from '@sentry/scraps/checkbox';
import {Container, Flex, Grid, type GridProps, Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Switch} from '@sentry/scraps/switch';
import {toast} from '@sentry/scraps/toast';

import {bulkUpdate} from 'sentry/actionCreators/group';
import {AutoSelectText} from 'sentry/components/autoSelectText';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {GroupStore} from 'sentry/stores/groupStore';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import {getAnalyticsDataForEvent, getAnalyticsDataForGroup} from 'sentry/utils/events';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useApi} from 'sentry/utils/useApi';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {SectionDivider} from 'sentry/views/issueDetails/foldSection';
import {groupQueryFilter} from 'sentry/views/issueDetails/useGroup';

interface ShareIssueModalProps extends ModalRenderProps {
  event: Event | null;
  groupId: string;
  hasIssueShare: boolean;
  onToggle: () => void;
  organization: Organization;
  projectSlug: string;
}

type UrlRef = React.ComponentRef<typeof AutoSelectText>;

export function getShareUrl(organization: Organization, group: Group) {
  const path = `/organizations/${organization.slug}/share/issue/${group.shareId}/`;
  return `${window.location.origin}${normalizeUrl(path)}`;
}

export function ShareIssueModal({
  Header,
  Body,
  organization,
  groupId,
  closeModal,
  event,
  onToggle,
  projectSlug,
  hasIssueShare,
}: ShareIssueModalProps) {
  const [includeEventId, setIncludeEventId] = useLocalStorageState(
    'issue-details-share-event-id',
    true
  );

  const urlRef = useRef<UrlRef>(null);
  const group = useStore(
    GroupStore,
    state => state.find(item => item.id === groupId) as Group | undefined
  );
  const api = useApi({persistInFlight: true});
  const queryClient = useQueryClient();
  const [loading, setLoading] = useState(false);
  const isPublished = group?.isPublic;

  const hasPublicShare = organization.features.includes('shared-issues') && hasIssueShare;

  const issueUrl =
    includeEventId && event
      ? window.location.origin +
        normalizeUrl(
          `/organizations/${organization.slug}/issues/${group?.id}/events/${event.id}/`
        )
      : window.location.origin +
        normalizeUrl(`/organizations/${organization.slug}/issues/${group?.id}/`);

  const markdownLink = `[${group?.shortId}](${issueUrl})`;

  const {copy} = useCopyToClipboard();

  const handleCopyIssueLink = () => {
    copy(issueUrl, {successMessage: t('Copied Issue Link to clipboard')}).then(
      closeModal
    );
  };

  const handleCopyMarkdownLink = () => {
    copy(markdownLink, {successMessage: t('Copied Markdown link to clipboard')}).then(
      closeModal
    );
  };

  const handlePublicShare = async (
    e: React.ChangeEvent<HTMLInputElement> | null,
    reshare?: boolean
  ) => {
    e?.preventDefault();
    setLoading(true);
    onToggle();
    try {
      await bulkUpdate(api, {
        orgId: organization.slug,
        projectId: projectSlug,
        itemIds: [groupId],
        data: {isPublic: reshare ?? !isPublished},
      });
      queryClient.invalidateQueries(
        groupQueryFilter({organizationSlug: organization.slug, groupId})
      );
    } catch {
      toast.error(t('Error sharing'));
      // oxlint-disable-next-line react/todo
    } finally {
      setLoading(false);
    }
  };

  const shareUrl = group?.shareId ? getShareUrl(organization, group) : null;

  return (
    <Fragment>
      <Header title={t('Share Issue')} />
      <Body>
        <Stack gap="md">
          <Grid
            columns="1fr max-content max-content"
            align="center"
            width="100%"
            borderColor="primary"
            radius="xs"
          >
            <Flex
              position="relative"
              flexGrow="1"
              minWidth="0"
              borderRightColor="primary"
            >
              <StyledAutoSelectText ref={urlRef}>{issueUrl}</StyledAutoSelectText>
            </Flex>
          </Grid>
          {event && (
            <CheckboxContainer>
              <Checkbox
                checked={includeEventId}
                onChange={() => setIncludeEventId(!includeEventId)}
              />
              {t('Include Event ID in link')}
            </CheckboxContainer>
          )}
          <StyledButtonBar>
            <Button
              size="sm"
              onClick={handleCopyMarkdownLink}
              analyticsEventKey="issue_details.copy_issue_markdown_link_clicked"
              analyticsEventName="Issue Details: Copy Issue Markdown Link"
              analyticsParams={{...getAnalyticsDataForGroup(group), streamline: true}}
            >
              {t('Copy as Markdown')}
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={handleCopyIssueLink}
              analyticsEventKey={
                includeEventId
                  ? 'issue_details.copy_event_link_clicked'
                  : 'issue_details.copy_issue_url_clicked'
              }
              analyticsEventName={
                includeEventId
                  ? 'Issue Details: Copy Event Link Clicked'
                  : 'Issue Details: Copy Issue URL'
              }
              analyticsParams={
                includeEventId && event
                  ? {
                      ...getAnalyticsDataForGroup(group),
                      ...getAnalyticsDataForEvent(event),
                      streamline: true,
                    }
                  : {...getAnalyticsDataForGroup(group), streamline: true}
              }
            >
              {t('Copy Link')}
            </Button>
          </StyledButtonBar>
          {hasPublicShare && (
            <Fragment>
              <SectionDivider orientation="horizontal" />
              <Grid align="center" gap="xl" columns="1fr max-content max-content">
                <div>
                  <Title>{t('Create a public link')}</Title>
                  <SubText>
                    {t('Share a link with anyone outside your organization')}
                  </SubText>
                </div>
                <div>
                  {(!group || loading) && (
                    <LoadingIndicator size={24} style={{margin: 0}} />
                  )}
                </div>
                <Switch
                  aria-label={isPublished ? t('Unpublish') : t('Publish')}
                  checked={isPublished}
                  size="lg"
                  onChange={handlePublicShare}
                />
              </Grid>
              {group && !loading && isPublished && shareUrl && (
                <Fragment>
                  <Grid
                    columns="1fr max-content max-content"
                    align="center"
                    width="100%"
                    borderColor="primary"
                    radius="xs"
                  >
                    <Flex
                      position="relative"
                      flexGrow="1"
                      minWidth="0"
                      borderRightColor="primary"
                    >
                      <StyledAutoSelectText ref={urlRef}>{shareUrl}</StyledAutoSelectText>
                    </Flex>
                    <ReshareButton
                      tooltipProps={{
                        title: t('Generate new URL. Invalidates previous URL'),
                      }}
                      aria-label={t('Generate new URL')}
                      variant="transparent"
                      size="sm"
                      icon={<IconRefresh />}
                      onClick={() => handlePublicShare(null, true)}
                      analyticsEventKey="issue_details.publish_issue_modal.generate_new_url"
                      analyticsEventName="Issue Details: Publish Issue Modal Generate New URL"
                    />
                  </Grid>
                  <Container alignSelf="flex-end">
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={!shareUrl}
                      onClick={() =>
                        copy(shareUrl, {
                          successMessage: t('Copied public link to clipboard'),
                        }).then(closeModal)
                      }
                      analyticsEventKey="issue_details.publish_issue_modal.copy_link"
                      analyticsEventName="Issue Details: Publish Issue Modal Copy Link"
                    >
                      {t('Copy Public Link')}
                    </Button>
                  </Container>
                </Fragment>
              )}
            </Fragment>
          )}
        </Stack>
      </Body>
    </Fragment>
  );
}

const StyledAutoSelectText = styled(AutoSelectText)`
  padding: ${p => p.theme.space.md} ${p => p.theme.space.md};
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
`;

const CheckboxContainer = styled('label')`
  display: flex;
  gap: ${p => p.theme.space.md};
  align-items: center;
  font-weight: ${p => p.theme.font.weight.sans.regular};
`;

const StyledButtonBar = styled((props: GridProps) => (
  <Grid flow="column" align="center" gap="xs" {...props} />
))`
  justify-content: flex-end;
`;

const Title = styled('div')`
  padding-right: ${p => p.theme.space['3xl']};
  white-space: nowrap;
`;

const SubText = styled('p')`
  color: ${p => p.theme.tokens.content.secondary};
  font-size: ${p => p.theme.font.size.sm};
`;

const ReshareButton = styled(Button)`
  border-radius: 0;
  height: 100%;
  flex-shrink: 0;
`;
