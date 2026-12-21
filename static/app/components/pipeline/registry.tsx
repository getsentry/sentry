import {dummyIntegrationPipeline} from './dummyProvider';
import {awsIntegrationPipeline} from './integrationAws';
import {awsLambdaIntegrationPipeline} from './integrationAwsLambda';
import {bitbucketIntegrationPipeline} from './integrationBitbucket';
import {bitbucketServerIntegrationPipeline} from './integrationBitbucketServer';
import {claudeCodeIntegrationPipeline} from './integrationClaudeCode';
import {cloudflareIntegrationPipeline} from './integrationCloudflare';
import {cursorIntegrationPipeline} from './integrationCursor';
import {cursorOriginIntegrationPipeline} from './integrationCursorOrigin';
import {datadogIntegrationPipeline} from './integrationDatadog';
import {discordIntegrationPipeline} from './integrationDiscord';
import {gcpIntegrationPipeline} from './integrationGcp';
import {githubIntegrationPipeline} from './integrationGitHub';
import {githubEnterpriseIntegrationPipeline} from './integrationGitHubEnterprise';
import {gitlabIntegrationPipeline} from './integrationGitLab';
import {grafanaIntegrationPipeline} from './integrationGrafana';
import {jiraIntegrationPipeline} from './integrationJira';
import {jiraServerIntegrationPipeline} from './integrationJiraServer';
import {linearIntegrationPipeline} from './integrationLinear';
import {msTeamsIntegrationPipeline} from './integrationMsTeams';
import {opsgenieIntegrationPipeline} from './integrationOpsgenie';
import {pagerDutyIntegrationPipeline} from './integrationPagerDuty';
import {perforceIntegrationPipeline} from './integrationPerforce';
import {planetScaleIntegrationPipeline} from './integrationPlanetScale';
import {
  slackIntegrationPipeline,
  slackStagingIntegrationPipeline,
} from './integrationSlack';
import {supabaseIntegrationPipeline} from './integrationSupabase';
import {vercelIntegrationPipeline} from './integrationVercel';
import {vstsIntegrationPipeline} from './integrationVsts';

/**
 * All registered pipeline definitions.
 */
export const PIPELINE_REGISTRY = [
  awsIntegrationPipeline,
  awsLambdaIntegrationPipeline,
  bitbucketIntegrationPipeline,
  bitbucketServerIntegrationPipeline,
  claudeCodeIntegrationPipeline,
  cloudflareIntegrationPipeline,
  cursorIntegrationPipeline,
  cursorOriginIntegrationPipeline,
  datadogIntegrationPipeline,
  discordIntegrationPipeline,
  dummyIntegrationPipeline,
  gcpIntegrationPipeline,
  githubIntegrationPipeline,
  githubEnterpriseIntegrationPipeline,
  gitlabIntegrationPipeline,
  grafanaIntegrationPipeline,
  jiraIntegrationPipeline,
  jiraServerIntegrationPipeline,
  linearIntegrationPipeline,
  msTeamsIntegrationPipeline,
  opsgenieIntegrationPipeline,
  pagerDutyIntegrationPipeline,
  perforceIntegrationPipeline,
  planetScaleIntegrationPipeline,
  slackIntegrationPipeline,
  slackStagingIntegrationPipeline,
  supabaseIntegrationPipeline,
  vstsIntegrationPipeline,
  vercelIntegrationPipeline,
] as const;

type AllPipelines = (typeof PIPELINE_REGISTRY)[number];

/**
 * Union of all registered pipeline types.
 */
export type RegisteredPipelineType = AllPipelines['type'];

/**
 * Maps each registered pipeline type to its available providers.
 */
export type ProvidersByType = {
  [T in RegisteredPipelineType]: Extract<AllPipelines, {type: T}>['provider'];
};

/**
 * Resolves the provider definition for a given type + provider combo.
 */
type ProviderDefintionFor<
  T extends RegisteredPipelineType,
  P extends ProvidersByType[T],
> = Extract<AllPipelines, {provider: P; type: T}>;

/**
 * Resolves the completion data type for a given type + provider combo.
 */
export type CompletionDataFor<
  T extends RegisteredPipelineType,
  P extends ProvidersByType[T],
> = ReturnType<ProviderDefintionFor<T, P>['getCompletionData']>;

/**
 * Look up a pipeline definition by type and provider.
 */
export function getPipelineDefinition<
  T extends RegisteredPipelineType,
  P extends ProvidersByType[T],
>(type: T, provider: P): ProviderDefintionFor<T, P> {
  const match = PIPELINE_REGISTRY.find(p => p.type === type && p.provider === provider);

  if (!match) {
    throw new Error(`No pipeline definition registered for ${type}/${provider}`);
  }

  return match as ProviderDefintionFor<T, P>;
}
