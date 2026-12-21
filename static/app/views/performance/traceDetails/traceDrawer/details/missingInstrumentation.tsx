import {useMemo} from 'react';

import {ExternalLink} from '@sentry/scraps/link';

import {t, tct} from 'sentry/locale';
import {useProjects} from 'sentry/utils/useProjects';
import {ProfileGroupProvider} from 'sentry/views/explore/profiling/profileGroupProvider';
import {
  ProfileContext,
  ProfilesProvider,
} from 'sentry/views/explore/profiling/profilesProvider';
import {getCustomInstrumentationLink} from 'sentry/views/performance/traceDetails/traceConfigurations';
import type {TraceTreeNodeDetailsProps} from 'sentry/views/performance/traceDetails/traceDrawer/tabs/traceTreeNodeDetails';
import type {NoInstrumentationNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/noInstrumentationNode';

import {ProfilePreview} from './profiling/profilePreview';
import {TraceDrawerComponents} from './styles';

export function MissingInstrumentationNodeDetails({
  ...props
}: TraceTreeNodeDetailsProps<NoInstrumentationNode>) {
  const {node} = props;
  const {projects} = useProjects();
  const transaction = node.findParentEapTransaction();
  const profileId = transaction?.profileId;
  const profilerId = transaction?.profilerId;

  const profileMeta = useMemo(() => {
    if (profileId) {
      return profileId;
    }

    if (transaction && profilerId) {
      return {
        profiler_id: profilerId,
        start: new Date(transaction.value.start_timestamp * 1000).toISOString(),
        end: new Date(transaction.value.end_timestamp * 1000).toISOString(),
      };
    }

    return '';
  }, [transaction, profileId, profilerId]);

  const project = projects.find(proj => proj.slug === transaction?.projectSlug);

  return (
    <TraceDrawerComponents.DetailContainer>
      <TraceDrawerComponents.HeaderContainer>
        <TraceDrawerComponents.Title>
          <TraceDrawerComponents.LegacyTitleText>
            <TraceDrawerComponents.TitleText>
              {t('No Instrumentation')}
            </TraceDrawerComponents.TitleText>
            <TraceDrawerComponents.SubtitleWithCopyButton
              clipboardText=""
              subTitle={t('How Awkward')}
            />
          </TraceDrawerComponents.LegacyTitleText>
        </TraceDrawerComponents.Title>
        <TraceDrawerComponents.NodeActions
          node={node}
          organization={props.organization}
          onTabScrollToNode={props.onTabScrollToNode}
        />
      </TraceDrawerComponents.HeaderContainer>
      <TraceDrawerComponents.BodyContainer>
        <p>
          {tct(
            "It looks like there's more than 100ms unaccounted for. This might be a missing service or just idle time. If you know there's something going on, you can [customInstrumentationLink: add more spans using custom instrumentation].",
            {
              customInstrumentationLink: (
                <ExternalLink href={getCustomInstrumentationLink(project)} />
              ),
            }
          )}
        </p>
        {transaction ? (
          <ProfilesProvider
            orgSlug={props.organization.slug}
            projectSlug={transaction.projectSlug ?? ''}
            profileMeta={profileMeta}
          >
            <ProfileContext.Consumer>
              {profiles => (
                <ProfileGroupProvider
                  type="flamechart"
                  input={profiles?.type === 'resolved' ? profiles.data : null}
                  traceID={profileId ?? ''}
                >
                  <ProfilePreview
                    project={project}
                    transaction={transaction}
                    missingInstrumentationNode={node}
                  />
                </ProfileGroupProvider>
              )}
            </ProfileContext.Consumer>
          </ProfilesProvider>
        ) : null}
        <p>
          {t("If you'd prefer, you can also turn the feature off in the settings above.")}
        </p>
      </TraceDrawerComponents.BodyContainer>
    </TraceDrawerComponents.DetailContainer>
  );
}
