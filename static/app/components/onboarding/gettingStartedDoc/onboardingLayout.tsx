import {Fragment, useCallback, useEffect, useEffectEvent, useMemo} from 'react';
import styled from '@emotion/styled';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {
  PlatformOptionsControl,
  useUrlPlatformOptions,
} from 'sentry/components/onboarding/platformOptionsControl';
import {ProductSelection} from 'sentry/components/onboarding/productSelection';
import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {t} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import type {PlatformKey} from 'sentry/types/platform';
import type {Project, ProjectKey} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';

import {AuthTokenGeneratorProvider} from './authTokenGenerator';
import {
  docsFlowMarkdownParams,
  docsFlowVariantParams,
  NEXT_STEP_CLICKED_EVENT,
  resolveDocsFlowEvent,
} from './docsFlowAnalytics';
import {OnboardingCopyMarkdownButton} from './onboardingCopyMarkdownButton';
import {TabSelectionScope} from './selectedCodeTabContext';
import {Step} from './step';
import {
  ProductSolution,
  type BasePlatformOptions,
  type ConfigType,
  type Docs,
  type DocsFlow,
  type DocsParams,
  type OnboardingConfig,
  type OnboardingStep,
} from './types';
import {useSourcePackageRegistries} from './useSourcePackageRegistries';

const ProductSelectionAvailabilityHook = OverrideOrDefault({
  overrideName: 'component:product-selection-availability',
  defaultComponent: ProductSelection,
});

export type OnboardingLayoutProps = {
  docsConfig: Docs<any>;
  dsn: ProjectKey['dsn'];
  platformKey: PlatformKey;
  project: Project;
  projectKeyId: ProjectKey['id'];
  activeProductSelection?: ProductSolution[];
  configType?: ConfigType;
  docsFlow?: DocsFlow;
  /**
   * Renders one part of the docs, for flows that show them on separate
   * screens. "setup" is the install and configure steps without the optional
   * ones, "verify" the verify steps and further reading. Omit for all of it.
   */
  docsPart?: 'setup' | 'verify';
  /**
   * For flows that ask for the products before the docs, so the docs do not
   * ask again.
   */
  hideProductSelection?: boolean;
  /**
   * Fires after every product toggle in addition to the doc's
   * onProductSelectionChange. Used by SCM onboarding to keep its context in
   * sync when the user changes products on the setup-docs step.
   */
  onProductSelectionSync?: (products: ProductSolution[]) => void;
};

const EMPTY_ARRAY: never[] = [];

function getStepsForPart<PlatformOptions extends BasePlatformOptions>(
  doc: OnboardingConfig<PlatformOptions>,
  docParams: DocsParams<PlatformOptions>,
  docsPart: OnboardingLayoutProps['docsPart']
): OnboardingStep[] {
  switch (docsPart) {
    case 'setup':
      // Collapsible steps are the optional ones, such as source maps.
      return [...doc.install(docParams), ...doc.configure(docParams)].filter(
        step => !step.collapsible
      );
    case 'verify':
      return doc.verify(docParams);
    default:
      return [
        ...doc.install(docParams),
        ...doc.configure(docParams),
        ...doc.verify(docParams),
      ];
  }
}

export function OnboardingLayout({
  docsConfig,
  dsn,
  platformKey,
  project,
  activeProductSelection = EMPTY_ARRAY,
  docsFlow,
  docsPart,
  projectKeyId,
  configType = 'onboarding',
  hideProductSelection = false,
  onProductSelectionSync,
}: OnboardingLayoutProps) {
  const api = useApi();
  const organization = useOrganization();
  const {isPending: isLoadingRegistry, data: registryData} =
    useSourcePackageRegistries(organization);
  const selectedOptions = useUrlPlatformOptions(docsConfig.platformOptions);
  const {platformOptions} = docsConfig;
  const {urlPrefix, isSelfHosted} = useStore(
    ConfigStore,
    useShallow(state => ({urlPrefix: state.urlPrefix, isSelfHosted: state.isSelfHosted}))
  );

  const {
    introduction,
    steps,
    nextSteps,
    onPlatformOptionsChange,
    onProductSelectionChange,
    onPageLoad,
    onProductSelectionLoad,
  } = useMemo(() => {
    const doc = docsConfig[configType] ?? docsConfig.onboarding;

    const docParams: DocsParams<any> = {
      api,
      projectKeyId,
      dsn,
      organization,
      platformKey,
      project,
      isLogsSelected: activeProductSelection.includes(ProductSolution.LOGS),
      isFeedbackSelected: false,
      isMetricsSelected: activeProductSelection.includes(ProductSolution.METRICS),
      isPerformanceSelected: activeProductSelection.includes(
        ProductSolution.PERFORMANCE_MONITORING
      ),
      isProfilingSelected: activeProductSelection.includes(ProductSolution.PROFILING),
      isReplaySelected: activeProductSelection.includes(ProductSolution.SESSION_REPLAY),
      sourcePackageRegistries: {isLoading: isLoadingRegistry, data: registryData},
      urlPrefix,
      isSelfHosted,
      platformOptions: selectedOptions,
      docsFlow,
      profilingOptions: {
        defaultProfilingMode: organization.features.includes('continuous-profiling')
          ? 'continuous'
          : 'transaction',
      },
      replayOptions: {block: true, mask: true},
    };

    return {
      introduction: doc.introduction?.(docParams),
      steps: getStepsForPart(doc, docParams, docsPart),
      nextSteps: docsPart === 'setup' ? [] : doc.nextSteps?.(docParams) || [],
      onPlatformOptionsChange: doc.onPlatformOptionsChange?.(docParams),
      onProductSelectionChange: doc.onProductSelectionChange?.(docParams),
      onProductSelectionLoad: doc.onProductSelectionLoad?.(docParams),
      onPageLoad: doc.onPageLoad?.(docParams),
    };
  }, [
    activeProductSelection,
    docsConfig,
    dsn,
    isLoadingRegistry,
    docsFlow,
    organization,
    platformKey,
    project,
    registryData,
    selectedOptions,
    configType,
    docsPart,
    urlPrefix,
    isSelfHosted,
    api,
    projectKeyId,
  ]);

  useEffect(() => {
    // The verify part follows a setup part that already counted the page load.
    if (docsPart !== 'verify') {
      onPageLoad?.();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, []);

  // The product picker reports its products on mount, which is how docs such
  // as the JavaScript loader save them to the project key. Without the picker,
  // the products picked before the docs are reported here.
  const reportPickedProducts = useEffectEvent(() => {
    onProductSelectionLoad?.(activeProductSelection);
  });
  const reportsPickedProducts =
    configType === 'onboarding' && hideProductSelection && docsPart !== 'verify';
  useEffect(() => {
    if (reportsPickedProducts) {
      reportPickedProducts();
    }
  }, [reportsPickedProducts]);

  const handleProductSelectionChange = useCallback(
    (params: {previousProducts: ProductSolution[]; products: ProductSolution[]}) => {
      onProductSelectionChange?.(params);
      onProductSelectionSync?.(params.products);
    },
    [onProductSelectionChange, onProductSelectionSync]
  );

  const hideInstructionsCopy = (docsConfig[configType] ?? docsConfig.onboarding)
    ?.hideInstructionsCopy;

  return (
    <AuthTokenGeneratorProvider projectSlug={project.slug}>
      <TabSelectionScope>
        <Wrapper>
          {docsPart === 'verify' ? null : (
            <Fragment>
              <Stack gap="xl">
                {introduction && <Introduction>{introduction}</Introduction>}
                {configType === 'onboarding' && !hideProductSelection && (
                  <ProductSelectionAvailabilityHook
                    organization={organization}
                    platform={platformKey}
                    onChange={handleProductSelectionChange}
                    onLoad={onProductSelectionLoad}
                  />
                )}
                {platformOptions ? (
                  <PlatformOptionsControl
                    platformOptions={platformOptions}
                    onChange={onPlatformOptionsChange}
                  />
                ) : null}
              </Stack>
              <Divider withBottomMargin />
            </Fragment>
          )}
          <div>
            {steps.map((step, index) => {
              const showCopy = index === 0 && !hideInstructionsCopy;
              const copyButton = showCopy ? (
                <OnboardingCopyMarkdownButton
                  steps={steps}
                  {...docsFlowMarkdownParams(docsFlow)}
                />
              ) : null;

              const trailingItems = copyButton ? (
                step.trailingItems ? (
                  <Fragment>
                    {step.trailingItems}
                    {copyButton}
                  </Fragment>
                ) : (
                  copyButton
                )
              ) : (
                step.trailingItems
              );

              return (
                <StyledStep
                  key={step.title ?? step.type}
                  stepIndex={index}
                  {...step}
                  trailingItems={trailingItems}
                />
              );
            })}
          </div>
          {nextSteps.length > 0 && (
            <Fragment>
              <Divider />
              <h4>{t('Additional Information')}</h4>
              <List symbol="bullet">
                {nextSteps
                  .filter((step): step is Exclude<typeof step, null> => step !== null)
                  .map(step => (
                    <ListItem key={step.name}>
                      <ExternalLink
                        href={step.link}
                        onClick={() =>
                          trackAnalytics(
                            resolveDocsFlowEvent(NEXT_STEP_CLICKED_EVENT, docsFlow),
                            {
                              organization,
                              platform: platformKey,
                              project_id: project.id,
                              products: activeProductSelection,
                              step: step.name,
                              newOrg: docsFlow === 'onboarding-scm',
                              ...docsFlowVariantParams(docsFlow),
                            }
                          )
                        }
                      >
                        {step.name}
                      </ExternalLink>
                      {': '}
                      {step.description}
                    </ListItem>
                  ))}
              </List>
            </Fragment>
          )}
        </Wrapper>
      </TabSelectionScope>
    </AuthTokenGeneratorProvider>
  );
}

const Divider = styled('hr')<{withBottomMargin?: boolean}>`
  height: 1px;
  width: 100%;
  /* oxlint-disable-next-line @sentry/scraps/use-semantic-token */
  background: ${p => p.theme.tokens.border.primary};
  border: none;
  ${p => p.withBottomMargin && `margin-bottom: ${p.theme.space['2xl']}`}
`;

const StyledStep = styled(Step)`
  :not(:last-child) {
    margin-bottom: 1.5rem;
  }
`;

const Wrapper = styled('div')`
  h4 {
    margin-bottom: 0.5em;
  }
  && {
    p {
      margin-bottom: 0;
    }
    h5 {
      margin-bottom: 0;
    }
  }
`;

const Introduction = styled('div')`
  & > p:not(:last-child) {
    margin-bottom: ${p => p.theme.space.xl};
  }
`;
