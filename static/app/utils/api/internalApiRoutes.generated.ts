/**
 * GENERATED FILE. Do not edit manually.
 * To update it run `make build-internal-api-contracts`.
 *
 * The request and response types of the API operations that the app's
 * version of @sentry/api doesn't have, from Sentry's internal API spec:
 * unpublished endpoints that declare a schema, and published ones newer than
 * that release. `apiContracts.ts` merges them with @sentry/api's `ApiRoutes`.
 *
 * DEPLOYMENT: This is safe to deploy alongside backend changes.
 */
/**
 * The operations @sentry/api doesn't have yet, by canonical path (relative to
 * `API_BASE_PATH`) and HTTP method, in the shape of its `ApiRoutes`.
 */
export interface InternalApiRoutes {
    "/auth-v2/csrf/": {
        GET: {
            operation: "listAuthV2Csrf";
            data: ListAuthV2CsrfData;
            responses: ListAuthV2CsrfResponses;
            errors: {};
        };
        PUT: {
            operation: "updateAuthV2Csrf";
            data: UpdateAuthV2CsrfData;
            responses: UpdateAuthV2CsrfResponses;
            errors: {};
        };
    };
    "/auth/2fa/": {
        DELETE: {
            operation: "deleteAuth2Fa";
            data: DeleteAuth2FaData;
            responses: DeleteAuth2FaResponses;
            errors: {};
        };
        GET: {
            operation: "listAuth2Fa";
            data: ListAuth2FaData;
            responses: ListAuth2FaResponses;
            errors: ListAuth2FaErrors;
        };
        POST: {
            operation: "createAuth2Fa";
            data: CreateAuth2FaData;
            responses: CreateAuth2FaResponses;
            errors: CreateAuth2FaErrors;
        };
    };
    "/auth/2fa/challenge/": {
        POST: {
            operation: "createAuth2FaChallenge";
            data: CreateAuth2FaChallengeData;
            responses: CreateAuth2FaChallengeResponses;
            errors: CreateAuth2FaChallengeErrors;
        };
    };
    "/auth/login/": {
        POST: {
            operation: "createAuthLogin";
            data: CreateAuthLoginData;
            responses: CreateAuthLoginResponses;
            errors: {};
        };
    };
    "/auth/oauth/authorize/": {
        GET: {
            operation: "listAuthOauthAuthorize";
            data: ListAuthOauthAuthorizeData;
            responses: ListAuthOauthAuthorizeResponses;
            errors: {};
        };
        POST: {
            operation: "createAuthOauthAuthorize";
            data: CreateAuthOauthAuthorizeData;
            responses: CreateAuthOauthAuthorizeResponses;
            errors: {};
        };
    };
    "/auth/oauth/authorize/context/": {
        GET: {
            operation: "listAuthOauthAuthorizeContext";
            data: ListAuthOauthAuthorizeContextData;
            responses: ListAuthOauthAuthorizeContextResponses;
            errors: {};
        };
    };
    "/auth/oauth/device/": {
        GET: {
            operation: "listAuthOauthDevice";
            data: ListAuthOauthDeviceData;
            responses: ListAuthOauthDeviceResponses;
            errors: {};
        };
        POST: {
            operation: "createAuthOauthDevice";
            data: CreateAuthOauthDeviceData;
            responses: CreateAuthOauthDeviceResponses;
            errors: {};
        };
    };
    "/auth/oauth/device/context/": {
        GET: {
            operation: "listAuthOauthDeviceContext";
            data: ListAuthOauthDeviceContextData;
            responses: ListAuthOauthDeviceContextResponses;
            errors: {};
        };
    };
    "/auth/organizations/{organization_id_or_slug}/config/": {
        GET: {
            operation: "listAuthOrganizationConfig";
            data: ListAuthOrganizationConfigData;
            responses: ListAuthOrganizationConfigResponses;
            errors: {};
        };
    };
    "/auth/organizations/{organization_id_or_slug}/demo/": {
        POST: {
            operation: "createAuthOrganizationDemo";
            data: CreateAuthOrganizationDemoData;
            responses: CreateAuthOrganizationDemoResponses;
            errors: {};
        };
    };
    "/auth/recovery/": {
        POST: {
            operation: "createAuthRecovery";
            data: CreateAuthRecoveryData;
            responses: CreateAuthRecoveryResponses;
            errors: CreateAuthRecoveryErrors;
        };
    };
    "/auth/recovery/confirm/": {
        GET: {
            operation: "listAuthRecoveryConfirm";
            data: ListAuthRecoveryConfirmData;
            responses: ListAuthRecoveryConfirmResponses;
            errors: ListAuthRecoveryConfirmErrors;
        };
        POST: {
            operation: "createAuthRecoveryConfirm";
            data: CreateAuthRecoveryConfirmData;
            responses: CreateAuthRecoveryConfirmResponses;
            errors: CreateAuthRecoveryConfirmErrors;
        };
    };
    "/auth/register/": {
        POST: {
            operation: "createAuthRegister";
            data: CreateAuthRegisterData;
            responses: CreateAuthRegisterResponses;
            errors: CreateAuthRegisterErrors;
        };
    };
    "/internal/seer/metric-breaches/": {
        POST: {
            operation: "createInternalSeerMetricBreach";
            data: CreateInternalSeerMetricBreachData;
            responses: CreateInternalSeerMetricBreachResponses;
            errors: CreateInternalSeerMetricBreachErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/": {
        DELETE: {
            operation: "deleteOrganization";
            data: DeleteOrganizationData;
            responses: DeleteOrganizationResponses;
            errors: {};
        };
    };
    "/organizations/{organization_id_or_slug}/agent-handoff/prompts/": {
        POST: {
            operation: "createOrganizationAgentHandoffPrompt";
            data: CreateOrganizationAgentHandoffPromptData;
            responses: CreateOrganizationAgentHandoffPromptResponses;
            errors: CreateOrganizationAgentHandoffPromptErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/agent/approve/": {
        POST: {
            operation: "createOrganizationAgentApprove";
            data: CreateOrganizationAgentApproveData;
            responses: CreateOrganizationAgentApproveResponses;
            errors: CreateOrganizationAgentApproveErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/agent/token/": {
        POST: {
            operation: "createOrganizationAgentToken";
            data: CreateOrganizationAgentTokenData;
            responses: CreateOrganizationAgentTokenResponses;
            errors: CreateOrganizationAgentTokenErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/alert-rule-detector/": {
        GET: {
            operation: "listOrganizationAlertRuleDetector";
            data: ListOrganizationAlertRuleDetectorData;
            responses: ListOrganizationAlertRuleDetectorResponses;
            errors: ListOrganizationAlertRuleDetectorErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/alert-rule-workflow/": {
        GET: {
            operation: "listOrganizationAlertRuleWorkflow";
            data: ListOrganizationAlertRuleWorkflowData;
            responses: ListOrganizationAlertRuleWorkflowResponses;
            errors: ListOrganizationAlertRuleWorkflowErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/classifiers/": {
        GET: {
            operation: "listOrganizationClassifiers";
            data: ListOrganizationClassifiersData;
            responses: ListOrganizationClassifiersResponses;
            errors: ListOrganizationClassifiersErrors;
        };
        POST: {
            operation: "createOrganizationClassifier";
            data: CreateOrganizationClassifierData;
            responses: CreateOrganizationClassifierResponses;
            errors: CreateOrganizationClassifierErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/classifiers/{classifier_id}/": {
        DELETE: {
            operation: "deleteOrganizationClassifier";
            data: DeleteOrganizationClassifierData;
            responses: DeleteOrganizationClassifierResponses;
            errors: DeleteOrganizationClassifierErrors;
        };
        GET: {
            operation: "getOrganizationClassifier";
            data: GetOrganizationClassifierData;
            responses: GetOrganizationClassifierResponses;
            errors: GetOrganizationClassifierErrors;
        };
        PUT: {
            operation: "updateOrganizationClassifier";
            data: UpdateOrganizationClassifierData;
            responses: UpdateOrganizationClassifierResponses;
            errors: UpdateOrganizationClassifierErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/classifiers/prebuilt/": {
        GET: {
            operation: "listOrganizationClassifiersPrebuilt";
            data: ListOrganizationClassifiersPrebuiltData;
            responses: ListOrganizationClassifiersPrebuiltResponses;
            errors: ListOrganizationClassifiersPrebuiltErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/code-mapping-prefixes/repo/": {
        GET: {
            operation: "listRepoCodeMappingPrefixes";
            data: ListRepoCodeMappingPrefixesData;
            responses: ListRepoCodeMappingPrefixesResponses;
            errors: ListRepoCodeMappingPrefixesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/dashboards/{dashboard_id}/favorite/": {
        PUT: {
            operation: "favoriteOrganizationDashboard";
            data: FavoriteOrganizationDashboardData;
            responses: FavoriteOrganizationDashboardResponses;
            errors: FavoriteOrganizationDashboardErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/dashboards/{dashboard_id}/revisions/{revision_id}/": {
        GET: {
            operation: "getOrganizationDashboardRevision";
            data: GetOrganizationDashboardRevisionData;
            responses: GetOrganizationDashboardRevisionResponses;
            errors: GetOrganizationDashboardRevisionErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/dashboards/{dashboard_id}/visit/": {
        POST: {
            operation: "visitOrganizationDashboard";
            data: VisitOrganizationDashboardData;
            responses: VisitOrganizationDashboardResponses;
            errors: VisitOrganizationDashboardErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/dashboards/starred/order/": {
        PUT: {
            operation: "reorderOrganizationStarredDashboards";
            data: ReorderOrganizationStarredDashboardsData;
            responses: ReorderOrganizationStarredDashboardsResponses;
            errors: ReorderOrganizationStarredDashboardsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/dashboards/widgets/": {
        POST: {
            operation: "validateOrganizationDashboardWidget";
            data: ValidateOrganizationDashboardWidgetData;
            responses: ValidateOrganizationDashboardWidgetResponses;
            errors: ValidateOrganizationDashboardWidgetErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/data-conditions/": {
        GET: {
            operation: "listOrganizationDataConditions";
            data: ListOrganizationDataConditionsData;
            responses: ListOrganizationDataConditionsResponses;
            errors: ListOrganizationDataConditionsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/data-export/{data_export_id}/": {
        GET: {
            operation: "getOrganizationDataExport";
            data: GetOrganizationDataExportData;
            responses: GetOrganizationDataExportResponses;
            errors: GetOrganizationDataExportErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/detector-types/": {
        GET: {
            operation: "listOrganizationDetectorTypes";
            data: ListOrganizationDetectorTypesData;
            responses: ListOrganizationDetectorTypesResponses;
            errors: ListOrganizationDetectorTypesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/detectors/{detector_id}/anomaly-data/": {
        GET: {
            operation: "listOrganizationDetectorAnomalyData";
            data: ListOrganizationDetectorAnomalyDataData;
            responses: ListOrganizationDetectorAnomalyDataResponses;
            errors: ListOrganizationDetectorAnomalyDataErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/detectors/count/": {
        GET: {
            operation: "listOrganizationDetectorsCount";
            data: ListOrganizationDetectorsCountData;
            responses: ListOrganizationDetectorsCountResponses;
            errors: ListOrganizationDetectorsCountErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/discover/homepage/": {
        DELETE: {
            operation: "deleteOrganizationDiscoverHomepageQuery";
            data: DeleteOrganizationDiscoverHomepageQueryData;
            responses: DeleteOrganizationDiscoverHomepageQueryResponses;
            errors: DeleteOrganizationDiscoverHomepageQueryErrors;
        };
        GET: {
            operation: "getOrganizationDiscoverHomepageQuery";
            data: GetOrganizationDiscoverHomepageQueryData;
            responses: GetOrganizationDiscoverHomepageQueryResponses;
            errors: GetOrganizationDiscoverHomepageQueryErrors;
        };
        PUT: {
            operation: "updateOrganizationDiscoverHomepageQuery";
            data: UpdateOrganizationDiscoverHomepageQueryData;
            responses: UpdateOrganizationDiscoverHomepageQueryResponses;
            errors: UpdateOrganizationDiscoverHomepageQueryErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/discover/saved/{query_id}/visit/": {
        POST: {
            operation: "visitOrganizationDiscoverSavedQuery";
            data: VisitOrganizationDiscoverSavedQueryData;
            responses: VisitOrganizationDiscoverSavedQueryResponses;
            errors: VisitOrganizationDiscoverSavedQueryErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/events-facets/": {
        GET: {
            operation: "organizationsEventsFacetsRetrieve";
            data: OrganizationsEventsFacetsRetrieveData;
            responses: OrganizationsEventsFacetsRetrieveResponses;
            errors: OrganizationsEventsFacetsRetrieveErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/events-meta/": {
        GET: {
            operation: "organizationsEventsMetaRetrieve";
            data: OrganizationsEventsMetaRetrieveData;
            responses: OrganizationsEventsMetaRetrieveResponses;
            errors: {};
        };
    };
    "/organizations/{organization_id_or_slug}/events-stats/": {
        GET: {
            operation: "organizationsEventsStatsRetrieve";
            data: OrganizationsEventsStatsRetrieveData;
            responses: OrganizationsEventsStatsRetrieveResponses;
            errors: OrganizationsEventsStatsRetrieveErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/events/{project_id_or_slug}:{event_id}/": {
        GET: {
            operation: "getOrganizationEvent";
            data: GetOrganizationEventData;
            responses: GetOrganizationEventResponses;
            errors: GetOrganizationEventErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/explore/all-queries/": {
        GET: {
            operation: "listOrganizationExploreAllQueries";
            data: ListOrganizationExploreAllQueriesData;
            responses: ListOrganizationExploreAllQueriesResponses;
            errors: ListOrganizationExploreAllQueriesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/explore/all-queries/starred/order/": {
        PUT: {
            operation: "updateOrganizationExploreAllQueriesStarredOrder";
            data: UpdateOrganizationExploreAllQueriesStarredOrderData;
            responses: UpdateOrganizationExploreAllQueriesStarredOrderResponses;
            errors: UpdateOrganizationExploreAllQueriesStarredOrderErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/explore/formulas/{id}/": {
        DELETE: {
            operation: "organizationsExploreFormulasDestroy";
            data: OrganizationsExploreFormulasDestroyData;
            responses: OrganizationsExploreFormulasDestroyResponses;
            errors: {};
        };
    };
    "/organizations/{organization_id_or_slug}/explore/saved/{id}/": {
        DELETE: {
            operation: "deleteOrganizationExploreSaved";
            data: DeleteOrganizationExploreSavedData;
            responses: DeleteOrganizationExploreSavedResponses;
            errors: DeleteOrganizationExploreSavedErrors;
        };
        GET: {
            operation: "getOrganizationExploreSaved";
            data: GetOrganizationExploreSavedData;
            responses: GetOrganizationExploreSavedResponses;
            errors: GetOrganizationExploreSavedErrors;
        };
        PUT: {
            operation: "updateOrganizationExploreSaved";
            data: UpdateOrganizationExploreSavedData;
            responses: UpdateOrganizationExploreSavedResponses;
            errors: UpdateOrganizationExploreSavedErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/explore/saved/{id}/visit/": {
        POST: {
            operation: "createOrganizationExploreSavedVisit";
            data: CreateOrganizationExploreSavedVisitData;
            responses: CreateOrganizationExploreSavedVisitResponses;
            errors: CreateOrganizationExploreSavedVisitErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/incident-groupopenperiod/": {
        GET: {
            operation: "listOrganizationIncidentGroupopenperiod";
            data: ListOrganizationIncidentGroupopenperiodData;
            responses: ListOrganizationIncidentGroupopenperiodResponses;
            errors: ListOrganizationIncidentGroupopenperiodErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/integrations/{integration_id}/serverless-functions/": {
        GET: {
            operation: "listOrganizationIntegrationServerlessFunctions";
            data: ListOrganizationIntegrationServerlessFunctionsData;
            responses: ListOrganizationIntegrationServerlessFunctionsResponses;
            errors: ListOrganizationIntegrationServerlessFunctionsErrors;
        };
        POST: {
            operation: "createOrganizationIntegrationServerlessFunction";
            data: CreateOrganizationIntegrationServerlessFunctionData;
            responses: CreateOrganizationIntegrationServerlessFunctionResponses;
            errors: CreateOrganizationIntegrationServerlessFunctionErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/investigation-workflows/runs/": {
        POST: {
            operation: "organizationsInvestigationWorkflowsRunsCreate";
            data: OrganizationsInvestigationWorkflowsRunsCreateData;
            responses: OrganizationsInvestigationWorkflowsRunsCreateResponses;
            errors: OrganizationsInvestigationWorkflowsRunsCreateErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/investigation-workflows/runs/{run_id}/": {
        GET: {
            operation: "organizationsInvestigationWorkflowsRunsRetrieve";
            data: OrganizationsInvestigationWorkflowsRunsRetrieveData;
            responses: OrganizationsInvestigationWorkflowsRunsRetrieveResponses;
            errors: {};
        };
    };
    "/organizations/{organization_id_or_slug}/investigation-workflows/runs/{run_id}/commands/": {
        POST: {
            operation: "organizationsInvestigationWorkflowsRunsCommandsCreate";
            data: OrganizationsInvestigationWorkflowsRunsCommandsCreateData;
            responses: OrganizationsInvestigationWorkflowsRunsCommandsCreateResponses;
            errors: OrganizationsInvestigationWorkflowsRunsCommandsCreateErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/investigations/": {
        POST: {
            operation: "createOrganizationInvestigation";
            data: CreateOrganizationInvestigationData;
            responses: CreateOrganizationInvestigationResponses;
            errors: CreateOrganizationInvestigationErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/investigations/{notebook_id}/orchestration/": {
        GET: {
            operation: "listOrganizationInvestigationOrchestration";
            data: ListOrganizationInvestigationOrchestrationData;
            responses: ListOrganizationInvestigationOrchestrationResponses;
            errors: ListOrganizationInvestigationOrchestrationErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/investigations/{notebook_id}/orchestration/commands/": {
        POST: {
            operation: "createOrganizationInvestigationOrchestrationCommand";
            data: CreateOrganizationInvestigationOrchestrationCommandData;
            responses: CreateOrganizationInvestigationOrchestrationCommandResponses;
            errors: CreateOrganizationInvestigationOrchestrationCommandErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/investigations/candidates/": {
        POST: {
            operation: "createOrganizationInvestigationsCandidate";
            data: CreateOrganizationInvestigationsCandidateData;
            responses: CreateOrganizationInvestigationsCandidateResponses;
            errors: CreateOrganizationInvestigationsCandidateErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/invite-requests/": {
        GET: {
            operation: "listOrganizationInviteRequests";
            data: ListOrganizationInviteRequestsData;
            responses: ListOrganizationInviteRequestsResponses;
            errors: ListOrganizationInviteRequestsErrors;
        };
        POST: {
            operation: "createOrganizationInviteRequest";
            data: CreateOrganizationInviteRequestData;
            responses: CreateOrganizationInviteRequestResponses;
            errors: CreateOrganizationInviteRequestErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/issues-metrics/": {
        GET: {
            operation: "listOrganizationIssuesMetrics";
            data: ListOrganizationIssuesMetricsData;
            responses: ListOrganizationIssuesMetricsResponses;
            errors: ListOrganizationIssuesMetricsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/issues-timeseries/": {
        GET: {
            operation: "listOrganizationIssuesTimeseries";
            data: ListOrganizationIssuesTimeseriesData;
            responses: ListOrganizationIssuesTimeseriesResponses;
            errors: ListOrganizationIssuesTimeseriesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/key-transactions/": {
        DELETE: {
            operation: "deleteOrganizationKeyTransaction";
            data: DeleteOrganizationKeyTransactionData;
            responses: DeleteOrganizationKeyTransactionResponses;
            errors: DeleteOrganizationKeyTransactionErrors;
        };
        GET: {
            operation: "listOrganizationKeyTransactionTeams";
            data: ListOrganizationKeyTransactionTeamsData;
            responses: ListOrganizationKeyTransactionTeamsResponses;
            errors: ListOrganizationKeyTransactionTeamsErrors;
        };
        POST: {
            operation: "createOrganizationKeyTransaction";
            data: CreateOrganizationKeyTransactionData;
            responses: CreateOrganizationKeyTransactionResponses;
            errors: CreateOrganizationKeyTransactionErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/key-transactions-list/": {
        GET: {
            operation: "listOrganizationTeamKeyTransactions";
            data: ListOrganizationTeamKeyTransactionsData;
            responses: ListOrganizationTeamKeyTransactionsResponses;
            errors: ListOrganizationTeamKeyTransactionsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/metrics-compatibility/": {
        GET: {
            operation: "getOrganizationMetricsCompatibility";
            data: GetOrganizationMetricsCompatibilityData;
            responses: GetOrganizationMetricsCompatibilityResponses;
            errors: GetOrganizationMetricsCompatibilityErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/metrics-compatibility-sums/": {
        GET: {
            operation: "getOrganizationMetricsCompatibilitySums";
            data: GetOrganizationMetricsCompatibilitySumsData;
            responses: GetOrganizationMetricsCompatibilitySumsResponses;
            errors: GetOrganizationMetricsCompatibilitySumsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/monitors/": {
        PUT: {
            operation: "updateOrganizationMonitors";
            data: UpdateOrganizationMonitorsData;
            responses: UpdateOrganizationMonitorsResponses;
            errors: UpdateOrganizationMonitorsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/monitors-count/": {
        GET: {
            operation: "getOrganizationMonitorCount";
            data: GetOrganizationMonitorCountData;
            responses: GetOrganizationMonitorCountResponses;
            errors: GetOrganizationMonitorCountErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/monitors/{monitor_id_or_slug}/environments/{environment}/": {
        DELETE: {
            operation: "deleteOrganizationMonitorEnvironment";
            data: DeleteOrganizationMonitorEnvironmentData;
            responses: DeleteOrganizationMonitorEnvironmentResponses;
            errors: DeleteOrganizationMonitorEnvironmentErrors;
        };
        PUT: {
            operation: "updateOrganizationMonitorEnvironment";
            data: UpdateOrganizationMonitorEnvironmentData;
            responses: UpdateOrganizationMonitorEnvironmentResponses;
            errors: UpdateOrganizationMonitorEnvironmentErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/": {
        GET: {
            operation: "listOrganizationNotebooks";
            data: ListOrganizationNotebooksData;
            responses: ListOrganizationNotebooksResponses;
            errors: ListOrganizationNotebooksErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/": {
        DELETE: {
            operation: "deleteOrganizationNotebook";
            data: DeleteOrganizationNotebookData;
            responses: DeleteOrganizationNotebookResponses;
            errors: DeleteOrganizationNotebookErrors;
        };
        PUT: {
            operation: "updateOrganizationNotebook";
            data: UpdateOrganizationNotebookData;
            responses: UpdateOrganizationNotebookResponses;
            errors: UpdateOrganizationNotebookErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/action-requests/{action_request_id}/apply/": {
        POST: {
            operation: "createOrganizationNotebookActionRequestApply";
            data: CreateOrganizationNotebookActionRequestApplyData;
            responses: CreateOrganizationNotebookActionRequestApplyResponses;
            errors: CreateOrganizationNotebookActionRequestApplyErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/action-requests/{action_request_id}/recheck/": {
        POST: {
            operation: "createOrganizationNotebookActionRequestRecheck";
            data: CreateOrganizationNotebookActionRequestRecheckData;
            responses: CreateOrganizationNotebookActionRequestRecheckResponses;
            errors: CreateOrganizationNotebookActionRequestRecheckErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/action-requests/{action_request_id}/retry-follow-up/": {
        POST: {
            operation: "createOrganizationNotebookActionRequestRetryFollowUp";
            data: CreateOrganizationNotebookActionRequestRetryFollowUpData;
            responses: CreateOrganizationNotebookActionRequestRetryFollowUpResponses;
            errors: CreateOrganizationNotebookActionRequestRetryFollowUpErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/blocks/{block_id}/executions/": {
        POST: {
            operation: "createOrganizationNotebookBlockExecution";
            data: CreateOrganizationNotebookBlockExecutionData;
            responses: CreateOrganizationNotebookBlockExecutionResponses;
            errors: CreateOrganizationNotebookBlockExecutionErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/blocks/{block_id}/executions/{execution_id}/": {
        DELETE: {
            operation: "deleteOrganizationNotebookBlockExecution";
            data: DeleteOrganizationNotebookBlockExecutionData;
            responses: DeleteOrganizationNotebookBlockExecutionResponses;
            errors: DeleteOrganizationNotebookBlockExecutionErrors;
        };
        GET: {
            operation: "getOrganizationNotebookBlockExecution";
            data: GetOrganizationNotebookBlockExecutionData;
            responses: GetOrganizationNotebookBlockExecutionResponses;
            errors: GetOrganizationNotebookBlockExecutionErrors;
        };
        PATCH: {
            operation: "updateOrganizationNotebookBlockExecution";
            data: UpdateOrganizationNotebookBlockExecutionData;
            responses: UpdateOrganizationNotebookBlockExecutionResponses;
            errors: UpdateOrganizationNotebookBlockExecutionErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/comment-counts/": {
        GET: {
            operation: "listOrganizationNotebookCommentCounts";
            data: ListOrganizationNotebookCommentCountsData;
            responses: ListOrganizationNotebookCommentCountsResponses;
            errors: ListOrganizationNotebookCommentCountsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/comments/": {
        GET: {
            operation: "listOrganizationNotebookComments";
            data: ListOrganizationNotebookCommentsData;
            responses: ListOrganizationNotebookCommentsResponses;
            errors: ListOrganizationNotebookCommentsErrors;
        };
        POST: {
            operation: "createOrganizationNotebookComment";
            data: CreateOrganizationNotebookCommentData;
            responses: CreateOrganizationNotebookCommentResponses;
            errors: CreateOrganizationNotebookCommentErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/comments/{comment_id}/": {
        DELETE: {
            operation: "deleteOrganizationNotebookComment";
            data: DeleteOrganizationNotebookCommentData;
            responses: DeleteOrganizationNotebookCommentResponses;
            errors: DeleteOrganizationNotebookCommentErrors;
        };
        PUT: {
            operation: "updateOrganizationNotebookComment";
            data: UpdateOrganizationNotebookCommentData;
            responses: UpdateOrganizationNotebookCommentResponses;
            errors: UpdateOrganizationNotebookCommentErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/duplicate/": {
        POST: {
            operation: "createOrganizationNotebookDuplicate";
            data: CreateOrganizationNotebookDuplicateData;
            responses: CreateOrganizationNotebookDuplicateResponses;
            errors: CreateOrganizationNotebookDuplicateErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/favorite/": {
        PUT: {
            operation: "updateOrganizationNotebookFavorite";
            data: UpdateOrganizationNotebookFavoriteData;
            responses: UpdateOrganizationNotebookFavoriteResponses;
            errors: UpdateOrganizationNotebookFavoriteErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/presence/": {
        PUT: {
            operation: "updateOrganizationNotebookPresence";
            data: UpdateOrganizationNotebookPresenceData;
            responses: UpdateOrganizationNotebookPresenceResponses;
            errors: UpdateOrganizationNotebookPresenceErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/workflow-runs/{workflow_run_id}/": {
        GET: {
            operation: "getWorkflowNotebookContext";
            data: GetWorkflowNotebookContextData;
            responses: GetWorkflowNotebookContextResponses;
            errors: {};
        };
        PATCH: {
            operation: "summarizeWorkflowNotebookBlock";
            data: SummarizeWorkflowNotebookBlockData;
            responses: SummarizeWorkflowNotebookBlockResponses;
            errors: {};
        };
        POST: {
            operation: "openWorkflowNotebook";
            data: OpenWorkflowNotebookData;
            responses: OpenWorkflowNotebookResponses;
            errors: {};
        };
        PUT: {
            operation: "finalizeWorkflowNotebook";
            data: FinalizeWorkflowNotebookData;
            responses: FinalizeWorkflowNotebookResponses;
            errors: {};
        };
    };
    "/organizations/{organization_id_or_slug}/notebooks/workflow-runs/{workflow_run_id}/writer/": {
        PUT: {
            operation: "registerWorkflowNotebookWriter";
            data: RegisterWorkflowNotebookWriterData;
            responses: RegisterWorkflowNotebookWriterResponses;
            errors: {};
        };
    };
    "/organizations/{organization_id_or_slug}/onboarding/agent/runs/": {
        POST: {
            operation: "organizationsOnboardingAgentRunsCreate";
            data: OrganizationsOnboardingAgentRunsCreateData;
            responses: OrganizationsOnboardingAgentRunsCreateResponses;
            errors: OrganizationsOnboardingAgentRunsCreateErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/onboarding/agent/runs/{run_id}/": {
        DELETE: {
            operation: "organizationsOnboardingAgentRunsDestroy";
            data: OrganizationsOnboardingAgentRunsDestroyData;
            responses: OrganizationsOnboardingAgentRunsDestroyResponses;
            errors: OrganizationsOnboardingAgentRunsDestroyErrors;
        };
        GET: {
            operation: "organizationsOnboardingAgentRunsRetrieve";
            data: OrganizationsOnboardingAgentRunsRetrieveData;
            responses: OrganizationsOnboardingAgentRunsRetrieveResponses;
            errors: OrganizationsOnboardingAgentRunsRetrieveErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/onboarding/agent/status/": {
        POST: {
            operation: "organizationsOnboardingAgentStatusCreate";
            data: OrganizationsOnboardingAgentStatusCreateData;
            responses: OrganizationsOnboardingAgentStatusCreateResponses;
            errors: OrganizationsOnboardingAgentStatusCreateErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/processing-errors/": {
        GET: {
            operation: "listOrganizationProcessingErrors";
            data: ListOrganizationProcessingErrorsData;
            responses: ListOrganizationProcessingErrorsResponses;
            errors: ListOrganizationProcessingErrorsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/profiling/chunk-attachments/": {
        GET: {
            operation: "listOrganizationProfilingChunkAttachments";
            data: ListOrganizationProfilingChunkAttachmentsData;
            responses: ListOrganizationProfilingChunkAttachmentsResponses;
            errors: ListOrganizationProfilingChunkAttachmentsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/prompts-activity/": {
        GET: {
            operation: "listOrganizationPromptsActivity";
            data: ListOrganizationPromptsActivityData;
            responses: ListOrganizationPromptsActivityResponses;
            errors: ListOrganizationPromptsActivityErrors;
        };
        PUT: {
            operation: "updateOrganizationPromptsActivity";
            data: UpdateOrganizationPromptsActivityData;
            responses: UpdateOrganizationPromptsActivityResponses;
            errors: UpdateOrganizationPromptsActivityErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/releases/{version}/assemble/": {
        POST: {
            operation: "createOrganizationReleaseAssemble";
            data: CreateOrganizationReleaseAssembleData;
            responses: CreateOrganizationReleaseAssembleResponses;
            errors: CreateOrganizationReleaseAssembleErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/releases/stats/": {
        GET: {
            operation: "listOrganizationReleasesStats";
            data: ListOrganizationReleasesStatsData;
            responses: ListOrganizationReleasesStatsResponses;
            errors: ListOrganizationReleasesStatsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/replays-events-meta/": {
        GET: {
            operation: "listOrganizationReplayEvents";
            data: ListOrganizationReplayEventsData;
            responses: ListOrganizationReplayEventsResponses;
            errors: ListOrganizationReplayEventsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/sampling/effective-sample-rate/": {
        GET: {
            operation: "listOrganizationSamplingEffectiveSampleRate";
            data: ListOrganizationSamplingEffectiveSampleRateData;
            responses: ListOrganizationSamplingEffectiveSampleRateResponses;
            errors: ListOrganizationSamplingEffectiveSampleRateErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/scim/v2/Users/{member_id}": {
        PUT: {
            operation: "replaceOrganizationScimV2User";
            data: ReplaceOrganizationScimV2UserData;
            responses: ReplaceOrganizationScimV2UserResponses;
            errors: ReplaceOrganizationScimV2UserErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/seer/nav-links/": {
        GET: {
            operation: "listOrganizationNavLinks";
            data: ListOrganizationNavLinksData;
            responses: ListOrganizationNavLinksResponses;
            errors: ListOrganizationNavLinksErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/seer/workflows/configs/": {
        GET: {
            operation: "listOrganizationSeerWorkflowsConfigs";
            data: ListOrganizationSeerWorkflowsConfigsData;
            responses: ListOrganizationSeerWorkflowsConfigsResponses;
            errors: ListOrganizationSeerWorkflowsConfigsErrors;
        };
        POST: {
            operation: "createOrganizationSeerWorkflowsConfig";
            data: CreateOrganizationSeerWorkflowsConfigData;
            responses: CreateOrganizationSeerWorkflowsConfigResponses;
            errors: CreateOrganizationSeerWorkflowsConfigErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/seer/workflows/configs/{config_id}/": {
        DELETE: {
            operation: "deleteOrganizationSeerWorkflowsConfig";
            data: DeleteOrganizationSeerWorkflowsConfigData;
            responses: DeleteOrganizationSeerWorkflowsConfigResponses;
            errors: {};
        };
        GET: {
            operation: "getOrganizationSeerWorkflowsConfig";
            data: GetOrganizationSeerWorkflowsConfigData;
            responses: GetOrganizationSeerWorkflowsConfigResponses;
            errors: {};
        };
        PUT: {
            operation: "updateOrganizationSeerWorkflowsConfig";
            data: UpdateOrganizationSeerWorkflowsConfigData;
            responses: UpdateOrganizationSeerWorkflowsConfigResponses;
            errors: UpdateOrganizationSeerWorkflowsConfigErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/seer/workflows/manual-run/": {
        POST: {
            operation: "createOrganizationSeerWorkflowsManualRun";
            data: CreateOrganizationSeerWorkflowsManualRunData;
            responses: CreateOrganizationSeerWorkflowsManualRunResponses;
            errors: CreateOrganizationSeerWorkflowsManualRunErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/seer/workflows/runs/": {
        GET: {
            operation: "listOrganizationSeerWorkflowsRuns";
            data: ListOrganizationSeerWorkflowsRunsData;
            responses: ListOrganizationSeerWorkflowsRunsResponses;
            errors: ListOrganizationSeerWorkflowsRunsErrors;
        };
        POST: {
            operation: "createOrganizationSeerWorkflowsRun";
            data: CreateOrganizationSeerWorkflowsRunData;
            responses: CreateOrganizationSeerWorkflowsRunResponses;
            errors: CreateOrganizationSeerWorkflowsRunErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/service-accounts/": {
        GET: {
            operation: "listOrganizationServiceAccounts";
            data: ListOrganizationServiceAccountsData;
            responses: ListOrganizationServiceAccountsResponses;
            errors: ListOrganizationServiceAccountsErrors;
        };
        POST: {
            operation: "createOrganizationServiceAccount";
            data: CreateOrganizationServiceAccountData;
            responses: CreateOrganizationServiceAccountResponses;
            errors: CreateOrganizationServiceAccountErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/": {
        DELETE: {
            operation: "deleteOrganizationServiceAccount";
            data: DeleteOrganizationServiceAccountData;
            responses: DeleteOrganizationServiceAccountResponses;
            errors: DeleteOrganizationServiceAccountErrors;
        };
        GET: {
            operation: "getOrganizationServiceAccount";
            data: GetOrganizationServiceAccountData;
            responses: GetOrganizationServiceAccountResponses;
            errors: GetOrganizationServiceAccountErrors;
        };
        PUT: {
            operation: "updateOrganizationServiceAccount";
            data: UpdateOrganizationServiceAccountData;
            responses: UpdateOrganizationServiceAccountResponses;
            errors: UpdateOrganizationServiceAccountErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/tokens/": {
        GET: {
            operation: "listOrganizationServiceAccountTokens";
            data: ListOrganizationServiceAccountTokensData;
            responses: ListOrganizationServiceAccountTokensResponses;
            errors: ListOrganizationServiceAccountTokensErrors;
        };
        POST: {
            operation: "createOrganizationServiceAccountToken";
            data: CreateOrganizationServiceAccountTokenData;
            responses: CreateOrganizationServiceAccountTokenResponses;
            errors: CreateOrganizationServiceAccountTokenErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/tokens/{token_id}/": {
        DELETE: {
            operation: "deleteOrganizationServiceAccountToken";
            data: DeleteOrganizationServiceAccountTokenData;
            responses: DeleteOrganizationServiceAccountTokenResponses;
            errors: DeleteOrganizationServiceAccountTokenErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/viewer-context/": {
        POST: {
            operation: "createOrganizationServiceAccountViewerContext";
            data: CreateOrganizationServiceAccountViewerContextData;
            responses: CreateOrganizationServiceAccountViewerContextResponses;
            errors: CreateOrganizationServiceAccountViewerContextErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/tags/{key}/values/": {
        GET: {
            operation: "listOrganizationTagValues";
            data: ListOrganizationTagValuesData;
            responses: ListOrganizationTagValuesResponses;
            errors: ListOrganizationTagValuesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/trace-items/attributes/{key}/values/": {
        GET: {
            operation: "listOrganizationTraceItemAttributeValues";
            data: ListOrganizationTraceItemAttributeValuesData;
            responses: ListOrganizationTraceItemAttributeValuesResponses;
            errors: ListOrganizationTraceItemAttributeValuesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/trace-items/attributes/ranked/": {
        GET: {
            operation: "listOrganizationTraceItemRankedAttributes";
            data: ListOrganizationTraceItemRankedAttributesData;
            responses: ListOrganizationTraceItemRankedAttributesResponses;
            errors: ListOrganizationTraceItemRankedAttributesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/trace-items/attributes/validate/": {
        POST: {
            operation: "validateOrganizationTraceItemAttributes";
            data: ValidateOrganizationTraceItemAttributesData;
            responses: ValidateOrganizationTraceItemAttributesResponses;
            errors: ValidateOrganizationTraceItemAttributesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/trace-items/metrics/{metric}/context/": {
        PUT: {
            operation: "updateOrganizationTraceItemMetricContext";
            data: UpdateOrganizationTraceItemMetricContextData;
            responses: UpdateOrganizationTraceItemMetricContextResponses;
            errors: UpdateOrganizationTraceItemMetricContextErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/traces/": {
        GET: {
            operation: "listOrganizationTraces";
            data: ListOrganizationTracesData;
            responses: ListOrganizationTracesResponses;
            errors: ListOrganizationTracesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/uptime/": {
        GET: {
            operation: "listOrganizationUptime";
            data: ListOrganizationUptimeData;
            responses: ListOrganizationUptimeResponses;
            errors: ListOrganizationUptimeErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/workflows/{workflow_id}/group-history/": {
        GET: {
            operation: "listOrganizationWorkflowGroupHistory";
            data: ListOrganizationWorkflowGroupHistoryData;
            responses: ListOrganizationWorkflowGroupHistoryResponses;
            errors: ListOrganizationWorkflowGroupHistoryErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/workflows/{workflow_id}/project-scope/": {
        GET: {
            operation: "getOrganizationWorkflowProjectScope";
            data: GetOrganizationWorkflowProjectScopeData;
            responses: GetOrganizationWorkflowProjectScopeResponses;
            errors: GetOrganizationWorkflowProjectScopeErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/workflows/{workflow_id}/stats/": {
        GET: {
            operation: "listOrganizationWorkflowStats";
            data: ListOrganizationWorkflowStatsData;
            responses: ListOrganizationWorkflowStatsResponses;
            errors: ListOrganizationWorkflowStatsErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/workflows/preview/": {
        POST: {
            operation: "createOrganizationWorkflowsPreview";
            data: CreateOrganizationWorkflowsPreviewData;
            responses: CreateOrganizationWorkflowsPreviewResponses;
            errors: CreateOrganizationWorkflowsPreviewErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/ai/code-explanation/": {
        POST: {
            operation: "explainProjectAiCode";
            data: ExplainProjectAiCodeData;
            responses: ExplainProjectAiCodeResponses;
            errors: ExplainProjectAiCodeErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/events/{event_id}/attachments/{attachment_id}/": {
        DELETE: {
            operation: "deleteProjectEventAttachment";
            data: DeleteProjectEventAttachmentData;
            responses: DeleteProjectEventAttachmentResponses;
            errors: {};
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/files/dsyms/": {
        DELETE: {
            operation: "deleteProjectFilesDsyms";
            data: DeleteProjectFilesDsymsData;
            responses: DeleteProjectFilesDsymsResponses;
            errors: {};
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/monitors/{monitor_id_or_slug}/environments/{environment}/": {
        DELETE: {
            operation: "deleteProjectMonitorEnvironment";
            data: DeleteProjectMonitorEnvironmentData;
            responses: DeleteProjectMonitorEnvironmentResponses;
            errors: DeleteProjectMonitorEnvironmentErrors;
        };
        PUT: {
            operation: "updateProjectMonitorEnvironment";
            data: UpdateProjectMonitorEnvironmentData;
            responses: UpdateProjectMonitorEnvironmentResponses;
            errors: UpdateProjectMonitorEnvironmentErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/monitors/{monitor_id_or_slug}/processing-errors/": {
        DELETE: {
            operation: "deleteProjectMonitorProcessingErrors";
            data: DeleteProjectMonitorProcessingErrorsData;
            responses: DeleteProjectMonitorProcessingErrorsResponses;
            errors: DeleteProjectMonitorProcessingErrorsErrors;
        };
        GET: {
            operation: "listProjectMonitorProcessingErrors";
            data: ListProjectMonitorProcessingErrorsData;
            responses: ListProjectMonitorProcessingErrorsResponses;
            errors: ListProjectMonitorProcessingErrorsErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/overview/": {
        GET: {
            operation: "listProjectOverview";
            data: ListProjectOverviewData;
            responses: ListProjectOverviewResponses;
            errors: ListProjectOverviewErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/performance/configure/": {
        GET: {
            operation: "listProjectPerformanceConfigure";
            data: ListProjectPerformanceConfigureData;
            responses: ListProjectPerformanceConfigureResponses;
            errors: ListProjectPerformanceConfigureErrors;
        };
        POST: {
            operation: "createProjectPerformanceConfigure";
            data: CreateProjectPerformanceConfigureData;
            responses: CreateProjectPerformanceConfigureResponses;
            errors: CreateProjectPerformanceConfigureErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/processing-errors/": {
        DELETE: {
            operation: "deleteProjectProcessingErrors";
            data: DeleteProjectProcessingErrorsData;
            responses: DeleteProjectProcessingErrorsResponses;
            errors: DeleteProjectProcessingErrorsErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/processing-errors/{uuid}/": {
        DELETE: {
            operation: "deleteProjectProcessingError";
            data: DeleteProjectProcessingErrorData;
            responses: DeleteProjectProcessingErrorResponses;
            errors: DeleteProjectProcessingErrorErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/": {
        POST: {
            operation: "createProjectRelease";
            data: CreateProjectReleaseData;
            responses: CreateProjectReleaseResponses;
            errors: CreateProjectReleaseErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/{version}/": {
        DELETE: {
            operation: "deleteProjectRelease";
            data: DeleteProjectReleaseData;
            responses: DeleteProjectReleaseResponses;
            errors: DeleteProjectReleaseErrors;
        };
        GET: {
            operation: "getProjectRelease";
            data: GetProjectReleaseData;
            responses: GetProjectReleaseResponses;
            errors: GetProjectReleaseErrors;
        };
        PUT: {
            operation: "updateProjectRelease";
            data: UpdateProjectReleaseData;
            responses: UpdateProjectReleaseResponses;
            errors: UpdateProjectReleaseErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/{version}/repositories/": {
        GET: {
            operation: "listProjectReleaseRepositories";
            data: ListProjectReleaseRepositoriesData;
            responses: ListProjectReleaseRepositoriesResponses;
            errors: ListProjectReleaseRepositoriesErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/{version}/stats/": {
        GET: {
            operation: "listProjectReleaseStats";
            data: ListProjectReleaseStatsData;
            responses: ListProjectReleaseStatsResponses;
            errors: ListProjectReleaseStatsErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/replays/{replay_id}/": {
        GET: {
            operation: "getProjectReplay";
            data: GetProjectReplayData;
            responses: GetProjectReplayResponses;
            errors: GetProjectReplayErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/replays/{replay_id}/videos/{segment_id}/": {
        GET: {
            operation: "getProjectReplayVideo";
            data: GetProjectReplayVideoData;
            responses: GetProjectReplayVideoResponses;
            errors: GetProjectReplayVideoErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/replays/{replay_id}/viewed-by/": {
        POST: {
            operation: "createProjectReplayViewedBy";
            data: CreateProjectReplayViewedByData;
            responses: CreateProjectReplayViewedByResponses;
            errors: CreateProjectReplayViewedByErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/repo-path-parsing/": {
        POST: {
            operation: "createProjectRepoPathParsing";
            data: CreateProjectRepoPathParsingData;
            responses: CreateProjectRepoPathParsingResponses;
            errors: CreateProjectRepoPathParsingErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/tags/": {
        GET: {
            operation: "listProjectTags";
            data: ListProjectTagsData;
            responses: ListProjectTagsResponses;
            errors: ListProjectTagsErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/tags/{key}/": {
        DELETE: {
            operation: "deleteProjectTag";
            data: DeleteProjectTagData;
            responses: DeleteProjectTagResponses;
            errors: DeleteProjectTagErrors;
        };
        GET: {
            operation: "getProjectTag";
            data: GetProjectTagData;
            responses: GetProjectTagResponses;
            errors: GetProjectTagErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/transfer/": {
        POST: {
            operation: "createProjectTransfer";
            data: CreateProjectTransferData;
            responses: CreateProjectTransferResponses;
            errors: CreateProjectTransferErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/": {
        POST: {
            operation: "createProjectUptime";
            data: CreateProjectUptimeData;
            responses: CreateProjectUptimeResponses;
            errors: CreateProjectUptimeErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/": {
        DELETE: {
            operation: "deleteProjectUptime";
            data: DeleteProjectUptimeData;
            responses: DeleteProjectUptimeResponses;
            errors: DeleteProjectUptimeErrors;
        };
        GET: {
            operation: "getProjectUptime";
            data: GetProjectUptimeData;
            responses: GetProjectUptimeResponses;
            errors: GetProjectUptimeErrors;
        };
        PUT: {
            operation: "updateProjectUptime";
            data: UpdateProjectUptimeData;
            responses: UpdateProjectUptimeResponses;
            errors: UpdateProjectUptimeErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/response-captures/": {
        DELETE: {
            operation: "deleteProjectUptimeResponseCaptures";
            data: DeleteProjectUptimeResponseCapturesData;
            responses: DeleteProjectUptimeResponseCapturesResponses;
            errors: DeleteProjectUptimeResponseCapturesErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/response-captures/{capture_id}/": {
        DELETE: {
            operation: "deleteProjectUptimeResponseCapture";
            data: DeleteProjectUptimeResponseCaptureData;
            responses: DeleteProjectUptimeResponseCaptureResponses;
            errors: DeleteProjectUptimeResponseCaptureErrors;
        };
        GET: {
            operation: "getProjectUptimeResponseCapture";
            data: GetProjectUptimeResponseCaptureData;
            responses: GetProjectUptimeResponseCaptureResponses;
            errors: GetProjectUptimeResponseCaptureErrors;
        };
    };
    "/projects/{organization_id_or_slug}/{project_id_or_slug}/user-issue/": {
        POST: {
            operation: "createProjectUserIssue";
            data: CreateProjectUserIssueData;
            responses: CreateProjectUserIssueResponses;
            errors: CreateProjectUserIssueErrors;
        };
    };
    "/sentry-app-installations/{uuid}/": {
        DELETE: {
            operation: "deleteSentryAppInstallation";
            data: DeleteSentryAppInstallationData;
            responses: DeleteSentryAppInstallationResponses;
            errors: DeleteSentryAppInstallationErrors;
        };
        GET: {
            operation: "getSentryAppInstallation";
            data: GetSentryAppInstallationData;
            responses: GetSentryAppInstallationResponses;
            errors: GetSentryAppInstallationErrors;
        };
        PUT: {
            operation: "updateSentryAppInstallation";
            data: UpdateSentryAppInstallationData;
            responses: UpdateSentryAppInstallationResponses;
            errors: UpdateSentryAppInstallationErrors;
        };
    };
    "/sentry-apps/{sentry_app_id_or_slug}/features/": {
        GET: {
            operation: "listSentryAppFeatures";
            data: ListSentryAppFeaturesData;
            responses: ListSentryAppFeaturesResponses;
            errors: ListSentryAppFeaturesErrors;
        };
    };
    "/sentry-apps/{sentry_app_id_or_slug}/stats/": {
        GET: {
            operation: "listSentryAppStats";
            data: ListSentryAppStatsData;
            responses: ListSentryAppStatsResponses;
            errors: ListSentryAppStatsErrors;
        };
    };
    "/users/{user_id}/": {
        DELETE: {
            operation: "deleteUser";
            data: DeleteUserData;
            responses: DeleteUserResponses;
            errors: {};
        };
    };
    "/users/{user_id}/display-preferences/": {
        GET: {
            operation: "retrieveUserDisplayPreferences";
            data: RetrieveUserDisplayPreferencesData;
            responses: RetrieveUserDisplayPreferencesResponses;
            errors: RetrieveUserDisplayPreferencesErrors;
        };
        PUT: {
            operation: "updateUserDisplayPreferences";
            data: UpdateUserDisplayPreferencesData;
            responses: UpdateUserDisplayPreferencesResponses;
            errors: UpdateUserDisplayPreferencesErrors;
        };
    };
    "/users/{user_id}/organizations/": {
        GET: {
            operation: "listUserOrganizations";
            data: ListUserOrganizationsData;
            responses: ListUserOrganizationsResponses;
            errors: ListUserOrganizationsErrors;
        };
    };
    "/wizard/{wizard_hash}/session/": {
        GET: {
            operation: "listWizardSession";
            data: ListWizardSessionData;
            responses: ListWizardSessionResponses;
            errors: ListWizardSessionErrors;
        };
        POST: {
            operation: "createWizardSession";
            data: CreateWizardSessionData;
            responses: CreateWizardSessionResponses;
            errors: CreateWizardSessionErrors;
        };
        PUT: {
            operation: "updateWizardSession";
            data: UpdateWizardSessionData;
            responses: UpdateWizardSessionResponses;
            errors: UpdateWizardSessionErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/issues/{issue_id}/hashes/": {
        PUT: {
            operation: "unmergeOrganizationIssueHashes";
            data: UnmergeOrganizationIssueHashesData;
            responses: UnmergeOrganizationIssueHashesResponses;
            errors: UnmergeOrganizationIssueHashesErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/issues/{issue_id}/impact/assess/": {
        POST: {
            operation: "createOrganizationIssueImpactAssessment";
            data: CreateOrganizationIssueImpactAssessmentData;
            responses: CreateOrganizationIssueImpactAssessmentResponses;
            errors: CreateOrganizationIssueImpactAssessmentErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/issues/{issue_id}/notes/{note_id}/": {
        DELETE: {
            operation: "organizationsNotesDestroy";
            data: OrganizationsNotesDestroyData;
            responses: OrganizationsNotesDestroyResponses;
            errors: {};
        };
        PUT: {
            operation: "organizationsNotesUpdate";
            data: OrganizationsNotesUpdateData;
            responses: OrganizationsNotesUpdateResponses;
            errors: OrganizationsNotesUpdateErrors;
        };
    };
    "/organizations/{organization_id_or_slug}/issues/{issue_id}/related/": {
        GET: {
            operation: "listOrganizationIssueRelatedIssues";
            data: ListOrganizationIssueRelatedIssuesData;
            responses: ListOrganizationIssueRelatedIssuesResponses;
            errors: ListOrganizationIssueRelatedIssuesErrors;
        };
    };
}
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type ActionRequestApplyValidator = {
    /**
     * Run every check without applying, to see whether the apply would work.
     */
    dryRun?: boolean;
    /**
     * The action the user saw. If the request's action is different, the apply fails with `action_changed`.
     */
    action?: {
        [key: string]: unknown;
    };
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type ActionRequestRecheckValidator = {
    /**
     * The action the user saw. If the request's action is different, the recheck fails with `action_changed`.
     */
    action?: {
        [key: string]: unknown;
    };
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type ActionRequestRetryFollowUpValidator = {
    /**
     * The action the user saw. If the request's action is different, the retry fails with `action_changed`.
     */
    action?: {
        [key: string]: unknown;
    };
};
type ActionSettings = {
    prompt?: string;
    /**
     * * `agentic_triage`
     */
    skill?: 'agentic_triage';
};
type AddHypothesisCommandValidator = {
    /**
     * Discriminator identifying this source or command variant.
     *
     * * `add_hypothesis`
     */
    type: 'add_hypothesis';
    /**
     * Hypothesis to investigate, up to 300 characters.
     */
    statement: string;
    /**
     * Optional rationale for the hypothesis, up to 1,000 characters.
     */
    rationale?: string | null;
};
type AgentApprovalRequest = {
    sessionId: string;
    scopes: Array<string>;
};
type AgentApprovalResponse = {
    /**
     * * `approved`
     */
    status: 'approved';
    scopes: Array<string>;
    expiresAt: string;
};
type AgentHandoff = {
    handoffId: string;
    code: string;
    prompt: string;
    guideUrl: string;
    expiresAt: string;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AgentHandoffRequest = {
    /**
     * * `add_feature`
     * * `create_project`
     * * `guided_next_steps`
     * * `onboarding`
     */
    flow?: 'add_feature' | 'create_project' | 'guided_next_steps' | 'onboarding';
    disable_ip_pinning?: boolean;
    context?: {
        [key: string]: unknown;
    } | null;
};
type AgentTokenRequest = {
    sessionId: string;
    requestedScopes?: Array<string>;
};
type AgentTokenResponse = {
    token: string;
    expiresAt: string;
    scopes: Array<string>;
};
type AgenticOnboardingRun = {
    schemaVersion: number;
    runId: string;
    channelId: string;
    onboardingCode?: string;
    clientRunId: string;
    createdAt: string;
    updatedAt: string;
    sequence: number;
    expiresAt: string;
    continueUpdates: boolean;
    runStatus: 'active' | 'completed' | 'failed' | 'cancelled';
    stages: Array<{
        stage: 'connect_mcp' | 'analyze_project' | 'create_project' | 'instrument_app' | 'plan_test_error' | 'send_verification_error' | 'receive_verification_error' | 'prepare_production' | 'check_stack_trace_quality';
        status: 'active' | 'waiting' | 'completed' | 'skipped' | 'bypassed' | 'failed' | null;
        eventNote: string | null;
        extra: {
            [key: string]: unknown;
        } | null;
    }>;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AgenticOnboardingRunRequest = {
    client_run_id: string;
    onboarding_code?: string;
    /**
     * * `onboarding`
     * * `project_creation`
     */
    origin?: 'onboarding' | 'project_creation';
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AgenticOnboardingStatusRequest = {
    schema_version: number;
    run_token: string;
    /**
     * * `connect_mcp`
     * * `analyze_project`
     * * `create_project`
     * * `instrument_app`
     * * `plan_test_error`
     * * `send_verification_error`
     * * `receive_verification_error`
     * * `prepare_production`
     * * `check_stack_trace_quality`
     * * `connect_agent`
     */
    stage: 'connect_mcp' | 'analyze_project' | 'create_project' | 'instrument_app' | 'plan_test_error' | 'send_verification_error' | 'receive_verification_error' | 'prepare_production' | 'check_stack_trace_quality' | 'connect_agent';
    /**
     * * `active`
     * * `waiting`
     * * `completed`
     * * `skipped`
     * * `failed`
     */
    status: 'active' | 'waiting' | 'completed' | 'skipped' | 'failed';
    /**
     * * `completed`
     * * `failed`
     */
    run_status?: 'completed' | 'failed';
    event_note?: string;
    extra?: {
        [key: string]: unknown;
    };
};
type AggregateField = {
    chartType?: number;
    yAxes?: Array<string>;
    /**
     * Ordered fill(...) and smooth(...) expressions. Use an empty list to clear the pipeline.
     */
    transformations?: Array<string>;
    groupBy?: string;
};
type AlertPreviewResponse = Array<{
    results: Array<{
        groupId: string;
        triggeredAt: string;
        isThrottled: boolean;
    }>;
}>;
type AlertRuleDetector = {
    ruleId: string | null;
    alertRuleId: string | null;
    detectorId: string;
};
type AlertRuleWorkflow = {
    ruleId: string | null;
    alertRuleId: string | null;
    workflowId: string;
};
type AnomalyThresholdDataResponse = {
    data: Array<{
        external_alert_id: number;
        timestamp: number;
        value: number;
        yhat_lower: number;
        yhat_upper: number;
    }>;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AuthDemoLoginRequest = {
    next_uri?: string | null;
};
type AuthDetail = {
    detail: string;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AuthLoginRequest = {
    username: string;
    password: string;
    org_slug?: string | null;
};
type AuthMfaChallenge = {
    method: 'u2f';
    challenge: {
        webAuthnAuthenticationData: string;
    };
} | {
    method: 'sms';
    expiresIn: number;
};
type AuthMfaRequired = {
    mfaRequired: boolean;
    mfaMethods: Array<{
        id: 'totp' | 'sms' | 'recovery';
    } | {
        id: 'u2f';
    }>;
};
type AuthOrganizationConfig = {
    authenticated: boolean;
    memberAuthenticated: boolean;
    canRegister: boolean;
    joinRequestUrl: string | null;
    loginMethod: 'demo' | 'password' | 'sso';
    ssoRequired: boolean;
    organization: {
        avatarUrl: string | null;
        name: string;
        slug: string;
    };
    provider: {
        key: string;
        name: string;
    } | null;
    warnings: Array<string>;
};
type AuthRecoveryAccepted = {
    detail: string;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AuthRecoveryConfirmRequest = {
    user_id: number;
    token: string;
    password: string;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AuthRecoveryRequest = {
    user: string;
};
type AuthRecoveryTokenResponse = {
    valid: boolean;
};
type AuthSuccess = {
    nextUri: string;
    user: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
        /**
         * Sentry staff permissions granted to the user, such as users.admin. Empty for most users
         */
        permissions: Array<string>;
        /**
         * The user's preferences. Only included for the requesting user
         */
        options?: {
            /**
             * UI theme: "light", "dark" or "system". Defaults to "system"
             */
            theme: 'light' | 'dark' | 'system';
            /**
             * Palette used in dark mode. Defaults to `default`
             */
            themeVariantDark: 'default' | 'ash' | 'midnight';
            /**
             * UI language code, such as `en`
             */
            language: string;
            /**
             * Stack trace frame order: -1 for the default (most recent first), 1 for most recent last, 2 for most recent first
             */
            stacktraceOrder: -1 | 1 | 2;
            /**
             * Event shown by default on issue details: "recommended", "latest" or "oldest"
             */
            defaultIssueEvent: 'recommended' | 'latest' | 'oldest';
            /**
             * Time zone for displayed dates, such as `UTC`
             */
            timezone: string;
            /**
             * Whether times are shown in 24-hour format
             */
            clock24Hours: boolean;
            /**
             * Whether the user prefers the streamlined issue details UI, or null if they haven't chosen
             */
            prefersIssueDetailsStreamlinedUI: boolean | null;
        };
        /**
         * Account flags. Only included for the requesting user
         */
        flags?: {
            /**
             * Whether to ask the user for newsletter consent
             */
            newsletter_consent_prompt: boolean;
        };
    };
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AuthTwoFactorChallengeRequest = {
    method: string;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AuthTwoFactorRequest = {
    method: string;
    otp?: string;
    response?: AuthWebAuthnResponse;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type AuthWebAuthnResponse = {
    key_handle: string;
    client_data: string;
    authenticator_data: string;
    signature_data: string;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type BlockExecutionResumeValidator = {
    /**
     * ID of the pending user input returned by execution polling.
     */
    inputId: string;
    /**
     * Answer to the pending input. Any JSON value is accepted, including strings, arrays, objects, and null.
     */
    responseData: unknown;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type BlockExecutionStartValidator = {
    /**
     * Current notebook version from the latest detail response. Stale versions return 409.
     */
    notebookVersion: number;
    /**
     * Current block version from the latest block response. Stale versions return 409.
     */
    version: number;
    /**
     * Client-generated UUID for retry-safe submission. Reuse the same ID only for the same request.
     */
    requestId?: string;
};
type CancelCommandValidator = {
    /**
     * Discriminator identifying this source or command variant.
     *
     * * `cancel`
     */
    type: 'cancel';
    /**
     * Optional reason for cancelling the workflow, up to 1,000 characters.
     */
    reason?: string | null;
};
type CheckinProcessingError = Array<{
    id: string;
    /**
     * See `CheckinItem` for definition
     */
    checkin: {
        ts: string;
        partition: number;
        /**
         * check_in.
         *
         * A message that contains a monitor check-in payload.
         */
        message: {
            message_type: 'check_in';
            payload: Blob | File;
            start_time: number | number;
            project_id: number;
            sdk?: string | null;
            retention_days: number;
        };
        payload: {
            check_in_id: string;
            monitor_slug: string;
            status: string;
            environment?: string;
            duration?: number;
            monitor_config?: {
                [key: string]: unknown;
            };
            contexts?: {
                trace?: {
                    trace_id: string;
                };
            };
        };
    };
    errors: Array<{
        type: 0;
        existingEnvironment: string;
    } | {
        type: 1;
    } | {
        type: 2;
        guid: string;
    } | {
        type: 3;
        duration: string;
    } | {
        type: 4;
    } | {
        type: 5;
        errors: {
            [key: string]: Array<string>;
        };
    } | {
        type: 6;
    } | {
        type: 7;
    } | {
        type: 8;
        errors: {
            [key: string]: Array<string>;
        };
    } | {
        type: 9;
        reason: string;
    } | {
        type: 10;
        reason: string;
    } | {
        type: 11;
    } | {
        type: 12;
    } | {
        type: 13;
        reason: string;
    } | {
        type: 14;
    } | {
        type: 15;
    }>;
}>;
type CodeExplanationRequest = {
    code: string;
    language?: string;
};
type CodeExplanationResponse = {
    summary: string;
};
type Commit = {
    id: string;
    repository?: string | null;
    message?: string | null;
    author_name?: string | null;
    author_email?: string | null;
    timestamp?: string | null;
    patch_set?: Array<CommitPatchSet> | null;
};
type CommitPatchSet = {
    path: string;
    type: string;
};
type ConfigValidator = {
    /**
     * Currently supports "crontab" or "interval"
     *
     * * `crontab`
     * * `interval`
     */
    schedule_type?: 'crontab' | 'interval';
    /**
     * Varies depending on the schedule_type. Is either a crontab string, or a 2 element tuple for intervals (e.g. [1, 'day'])
     */
    schedule: unknown;
    /**
     * How long (in minutes) after the expected checkin time will we wait until we consider the checkin to have been missed.
     */
    checkin_margin?: number | null;
    /**
     * How long (in minutes) is the checkin allowed to run for in CheckInStatus.IN_PROGRESS before it is considered failed. Maximum 10080 (7 days).
     */
    max_runtime?: number | null;
    /**
     * tz database style timezone string
     *
     * * `Africa/Abidjan`
     * * `Africa/Accra`
     * * `Africa/Addis_Ababa`
     * * `Africa/Algiers`
     * * `Africa/Asmara`
     * * `Africa/Asmera`
     * * `Africa/Bamako`
     * * `Africa/Bangui`
     * * `Africa/Banjul`
     * * `Africa/Bissau`
     * * `Africa/Blantyre`
     * * `Africa/Brazzaville`
     * * `Africa/Bujumbura`
     * * `Africa/Cairo`
     * * `Africa/Casablanca`
     * * `Africa/Ceuta`
     * * `Africa/Conakry`
     * * `Africa/Dakar`
     * * `Africa/Dar_es_Salaam`
     * * `Africa/Djibouti`
     * * `Africa/Douala`
     * * `Africa/El_Aaiun`
     * * `Africa/Freetown`
     * * `Africa/Gaborone`
     * * `Africa/Harare`
     * * `Africa/Johannesburg`
     * * `Africa/Juba`
     * * `Africa/Kampala`
     * * `Africa/Khartoum`
     * * `Africa/Kigali`
     * * `Africa/Kinshasa`
     * * `Africa/Lagos`
     * * `Africa/Libreville`
     * * `Africa/Lome`
     * * `Africa/Luanda`
     * * `Africa/Lubumbashi`
     * * `Africa/Lusaka`
     * * `Africa/Malabo`
     * * `Africa/Maputo`
     * * `Africa/Maseru`
     * * `Africa/Mbabane`
     * * `Africa/Mogadishu`
     * * `Africa/Monrovia`
     * * `Africa/Nairobi`
     * * `Africa/Ndjamena`
     * * `Africa/Niamey`
     * * `Africa/Nouakchott`
     * * `Africa/Ouagadougou`
     * * `Africa/Porto-Novo`
     * * `Africa/Sao_Tome`
     * * `Africa/Timbuktu`
     * * `Africa/Tripoli`
     * * `Africa/Tunis`
     * * `Africa/Windhoek`
     * * `America/Adak`
     * * `America/Anchorage`
     * * `America/Anguilla`
     * * `America/Antigua`
     * * `America/Araguaina`
     * * `America/Argentina/Buenos_Aires`
     * * `America/Argentina/Catamarca`
     * * `America/Argentina/ComodRivadavia`
     * * `America/Argentina/Cordoba`
     * * `America/Argentina/Jujuy`
     * * `America/Argentina/La_Rioja`
     * * `America/Argentina/Mendoza`
     * * `America/Argentina/Rio_Gallegos`
     * * `America/Argentina/Salta`
     * * `America/Argentina/San_Juan`
     * * `America/Argentina/San_Luis`
     * * `America/Argentina/Tucuman`
     * * `America/Argentina/Ushuaia`
     * * `America/Aruba`
     * * `America/Asuncion`
     * * `America/Atikokan`
     * * `America/Atka`
     * * `America/Bahia`
     * * `America/Bahia_Banderas`
     * * `America/Barbados`
     * * `America/Belem`
     * * `America/Belize`
     * * `America/Blanc-Sablon`
     * * `America/Boa_Vista`
     * * `America/Bogota`
     * * `America/Boise`
     * * `America/Buenos_Aires`
     * * `America/Cambridge_Bay`
     * * `America/Campo_Grande`
     * * `America/Cancun`
     * * `America/Caracas`
     * * `America/Catamarca`
     * * `America/Cayenne`
     * * `America/Cayman`
     * * `America/Chicago`
     * * `America/Chihuahua`
     * * `America/Ciudad_Juarez`
     * * `America/Coral_Harbour`
     * * `America/Cordoba`
     * * `America/Costa_Rica`
     * * `America/Coyhaique`
     * * `America/Creston`
     * * `America/Cuiaba`
     * * `America/Curacao`
     * * `America/Danmarkshavn`
     * * `America/Dawson`
     * * `America/Dawson_Creek`
     * * `America/Denver`
     * * `America/Detroit`
     * * `America/Dominica`
     * * `America/Edmonton`
     * * `America/Eirunepe`
     * * `America/El_Salvador`
     * * `America/Ensenada`
     * * `America/Fort_Nelson`
     * * `America/Fort_Wayne`
     * * `America/Fortaleza`
     * * `America/Glace_Bay`
     * * `America/Godthab`
     * * `America/Goose_Bay`
     * * `America/Grand_Turk`
     * * `America/Grenada`
     * * `America/Guadeloupe`
     * * `America/Guatemala`
     * * `America/Guayaquil`
     * * `America/Guyana`
     * * `America/Halifax`
     * * `America/Havana`
     * * `America/Hermosillo`
     * * `America/Indiana/Indianapolis`
     * * `America/Indiana/Knox`
     * * `America/Indiana/Marengo`
     * * `America/Indiana/Petersburg`
     * * `America/Indiana/Tell_City`
     * * `America/Indiana/Vevay`
     * * `America/Indiana/Vincennes`
     * * `America/Indiana/Winamac`
     * * `America/Indianapolis`
     * * `America/Inuvik`
     * * `America/Iqaluit`
     * * `America/Jamaica`
     * * `America/Jujuy`
     * * `America/Juneau`
     * * `America/Kentucky/Louisville`
     * * `America/Kentucky/Monticello`
     * * `America/Knox_IN`
     * * `America/Kralendijk`
     * * `America/La_Paz`
     * * `America/Lima`
     * * `America/Los_Angeles`
     * * `America/Louisville`
     * * `America/Lower_Princes`
     * * `America/Maceio`
     * * `America/Managua`
     * * `America/Manaus`
     * * `America/Marigot`
     * * `America/Martinique`
     * * `America/Matamoros`
     * * `America/Mazatlan`
     * * `America/Mendoza`
     * * `America/Menominee`
     * * `America/Merida`
     * * `America/Metlakatla`
     * * `America/Mexico_City`
     * * `America/Miquelon`
     * * `America/Moncton`
     * * `America/Monterrey`
     * * `America/Montevideo`
     * * `America/Montreal`
     * * `America/Montserrat`
     * * `America/Nassau`
     * * `America/New_York`
     * * `America/Nipigon`
     * * `America/Nome`
     * * `America/Noronha`
     * * `America/North_Dakota/Beulah`
     * * `America/North_Dakota/Center`
     * * `America/North_Dakota/New_Salem`
     * * `America/Nuuk`
     * * `America/Ojinaga`
     * * `America/Panama`
     * * `America/Pangnirtung`
     * * `America/Paramaribo`
     * * `America/Phoenix`
     * * `America/Port-au-Prince`
     * * `America/Port_of_Spain`
     * * `America/Porto_Acre`
     * * `America/Porto_Velho`
     * * `America/Puerto_Rico`
     * * `America/Punta_Arenas`
     * * `America/Rainy_River`
     * * `America/Rankin_Inlet`
     * * `America/Recife`
     * * `America/Regina`
     * * `America/Resolute`
     * * `America/Rio_Branco`
     * * `America/Rosario`
     * * `America/Santa_Isabel`
     * * `America/Santarem`
     * * `America/Santiago`
     * * `America/Santo_Domingo`
     * * `America/Sao_Paulo`
     * * `America/Scoresbysund`
     * * `America/Shiprock`
     * * `America/Sitka`
     * * `America/St_Barthelemy`
     * * `America/St_Johns`
     * * `America/St_Kitts`
     * * `America/St_Lucia`
     * * `America/St_Thomas`
     * * `America/St_Vincent`
     * * `America/Swift_Current`
     * * `America/Tegucigalpa`
     * * `America/Thule`
     * * `America/Thunder_Bay`
     * * `America/Tijuana`
     * * `America/Toronto`
     * * `America/Tortola`
     * * `America/Vancouver`
     * * `America/Virgin`
     * * `America/Whitehorse`
     * * `America/Winnipeg`
     * * `America/Yakutat`
     * * `America/Yellowknife`
     * * `Antarctica/Casey`
     * * `Antarctica/Davis`
     * * `Antarctica/DumontDUrville`
     * * `Antarctica/Macquarie`
     * * `Antarctica/Mawson`
     * * `Antarctica/McMurdo`
     * * `Antarctica/Palmer`
     * * `Antarctica/Rothera`
     * * `Antarctica/South_Pole`
     * * `Antarctica/Syowa`
     * * `Antarctica/Troll`
     * * `Antarctica/Vostok`
     * * `Arctic/Longyearbyen`
     * * `Asia/Aden`
     * * `Asia/Almaty`
     * * `Asia/Amman`
     * * `Asia/Anadyr`
     * * `Asia/Aqtau`
     * * `Asia/Aqtobe`
     * * `Asia/Ashgabat`
     * * `Asia/Ashkhabad`
     * * `Asia/Atyrau`
     * * `Asia/Baghdad`
     * * `Asia/Bahrain`
     * * `Asia/Baku`
     * * `Asia/Bangkok`
     * * `Asia/Barnaul`
     * * `Asia/Beirut`
     * * `Asia/Bishkek`
     * * `Asia/Brunei`
     * * `Asia/Calcutta`
     * * `Asia/Chita`
     * * `Asia/Choibalsan`
     * * `Asia/Chongqing`
     * * `Asia/Chungking`
     * * `Asia/Colombo`
     * * `Asia/Dacca`
     * * `Asia/Damascus`
     * * `Asia/Dhaka`
     * * `Asia/Dili`
     * * `Asia/Dubai`
     * * `Asia/Dushanbe`
     * * `Asia/Famagusta`
     * * `Asia/Gaza`
     * * `Asia/Harbin`
     * * `Asia/Hebron`
     * * `Asia/Ho_Chi_Minh`
     * * `Asia/Hong_Kong`
     * * `Asia/Hovd`
     * * `Asia/Irkutsk`
     * * `Asia/Istanbul`
     * * `Asia/Jakarta`
     * * `Asia/Jayapura`
     * * `Asia/Jerusalem`
     * * `Asia/Kabul`
     * * `Asia/Kamchatka`
     * * `Asia/Karachi`
     * * `Asia/Kashgar`
     * * `Asia/Kathmandu`
     * * `Asia/Katmandu`
     * * `Asia/Khandyga`
     * * `Asia/Kolkata`
     * * `Asia/Krasnoyarsk`
     * * `Asia/Kuala_Lumpur`
     * * `Asia/Kuching`
     * * `Asia/Kuwait`
     * * `Asia/Macao`
     * * `Asia/Macau`
     * * `Asia/Magadan`
     * * `Asia/Makassar`
     * * `Asia/Manila`
     * * `Asia/Muscat`
     * * `Asia/Nicosia`
     * * `Asia/Novokuznetsk`
     * * `Asia/Novosibirsk`
     * * `Asia/Omsk`
     * * `Asia/Oral`
     * * `Asia/Phnom_Penh`
     * * `Asia/Pontianak`
     * * `Asia/Pyongyang`
     * * `Asia/Qatar`
     * * `Asia/Qostanay`
     * * `Asia/Qyzylorda`
     * * `Asia/Rangoon`
     * * `Asia/Riyadh`
     * * `Asia/Saigon`
     * * `Asia/Sakhalin`
     * * `Asia/Samarkand`
     * * `Asia/Seoul`
     * * `Asia/Shanghai`
     * * `Asia/Singapore`
     * * `Asia/Srednekolymsk`
     * * `Asia/Taipei`
     * * `Asia/Tashkent`
     * * `Asia/Tbilisi`
     * * `Asia/Tehran`
     * * `Asia/Tel_Aviv`
     * * `Asia/Thimbu`
     * * `Asia/Thimphu`
     * * `Asia/Tokyo`
     * * `Asia/Tomsk`
     * * `Asia/Ujung_Pandang`
     * * `Asia/Ulaanbaatar`
     * * `Asia/Ulan_Bator`
     * * `Asia/Urumqi`
     * * `Asia/Ust-Nera`
     * * `Asia/Vientiane`
     * * `Asia/Vladivostok`
     * * `Asia/Yakutsk`
     * * `Asia/Yangon`
     * * `Asia/Yekaterinburg`
     * * `Asia/Yerevan`
     * * `Atlantic/Azores`
     * * `Atlantic/Bermuda`
     * * `Atlantic/Canary`
     * * `Atlantic/Cape_Verde`
     * * `Atlantic/Faeroe`
     * * `Atlantic/Faroe`
     * * `Atlantic/Jan_Mayen`
     * * `Atlantic/Madeira`
     * * `Atlantic/Reykjavik`
     * * `Atlantic/South_Georgia`
     * * `Atlantic/St_Helena`
     * * `Atlantic/Stanley`
     * * `Australia/ACT`
     * * `Australia/Adelaide`
     * * `Australia/Brisbane`
     * * `Australia/Broken_Hill`
     * * `Australia/Canberra`
     * * `Australia/Currie`
     * * `Australia/Darwin`
     * * `Australia/Eucla`
     * * `Australia/Hobart`
     * * `Australia/LHI`
     * * `Australia/Lindeman`
     * * `Australia/Lord_Howe`
     * * `Australia/Melbourne`
     * * `Australia/NSW`
     * * `Australia/North`
     * * `Australia/Perth`
     * * `Australia/Queensland`
     * * `Australia/South`
     * * `Australia/Sydney`
     * * `Australia/Tasmania`
     * * `Australia/Victoria`
     * * `Australia/West`
     * * `Australia/Yancowinna`
     * * `Brazil/Acre`
     * * `Brazil/DeNoronha`
     * * `Brazil/East`
     * * `Brazil/West`
     * * `CET`
     * * `CST6CDT`
     * * `Canada/Atlantic`
     * * `Canada/Central`
     * * `Canada/Eastern`
     * * `Canada/Mountain`
     * * `Canada/Newfoundland`
     * * `Canada/Pacific`
     * * `Canada/Saskatchewan`
     * * `Canada/Yukon`
     * * `Chile/Continental`
     * * `Chile/EasterIsland`
     * * `Cuba`
     * * `EET`
     * * `EST`
     * * `EST5EDT`
     * * `Egypt`
     * * `Eire`
     * * `Etc/GMT`
     * * `Etc/GMT+0`
     * * `Etc/GMT+1`
     * * `Etc/GMT+10`
     * * `Etc/GMT+11`
     * * `Etc/GMT+12`
     * * `Etc/GMT+2`
     * * `Etc/GMT+3`
     * * `Etc/GMT+4`
     * * `Etc/GMT+5`
     * * `Etc/GMT+6`
     * * `Etc/GMT+7`
     * * `Etc/GMT+8`
     * * `Etc/GMT+9`
     * * `Etc/GMT-0`
     * * `Etc/GMT-1`
     * * `Etc/GMT-10`
     * * `Etc/GMT-11`
     * * `Etc/GMT-12`
     * * `Etc/GMT-13`
     * * `Etc/GMT-14`
     * * `Etc/GMT-2`
     * * `Etc/GMT-3`
     * * `Etc/GMT-4`
     * * `Etc/GMT-5`
     * * `Etc/GMT-6`
     * * `Etc/GMT-7`
     * * `Etc/GMT-8`
     * * `Etc/GMT-9`
     * * `Etc/GMT0`
     * * `Etc/Greenwich`
     * * `Etc/UCT`
     * * `Etc/UTC`
     * * `Etc/Universal`
     * * `Etc/Zulu`
     * * `Europe/Amsterdam`
     * * `Europe/Andorra`
     * * `Europe/Astrakhan`
     * * `Europe/Athens`
     * * `Europe/Belfast`
     * * `Europe/Belgrade`
     * * `Europe/Berlin`
     * * `Europe/Bratislava`
     * * `Europe/Brussels`
     * * `Europe/Bucharest`
     * * `Europe/Budapest`
     * * `Europe/Busingen`
     * * `Europe/Chisinau`
     * * `Europe/Copenhagen`
     * * `Europe/Dublin`
     * * `Europe/Gibraltar`
     * * `Europe/Guernsey`
     * * `Europe/Helsinki`
     * * `Europe/Isle_of_Man`
     * * `Europe/Istanbul`
     * * `Europe/Jersey`
     * * `Europe/Kaliningrad`
     * * `Europe/Kiev`
     * * `Europe/Kirov`
     * * `Europe/Kyiv`
     * * `Europe/Lisbon`
     * * `Europe/Ljubljana`
     * * `Europe/London`
     * * `Europe/Luxembourg`
     * * `Europe/Madrid`
     * * `Europe/Malta`
     * * `Europe/Mariehamn`
     * * `Europe/Minsk`
     * * `Europe/Monaco`
     * * `Europe/Moscow`
     * * `Europe/Nicosia`
     * * `Europe/Oslo`
     * * `Europe/Paris`
     * * `Europe/Podgorica`
     * * `Europe/Prague`
     * * `Europe/Riga`
     * * `Europe/Rome`
     * * `Europe/Samara`
     * * `Europe/San_Marino`
     * * `Europe/Sarajevo`
     * * `Europe/Saratov`
     * * `Europe/Simferopol`
     * * `Europe/Skopje`
     * * `Europe/Sofia`
     * * `Europe/Stockholm`
     * * `Europe/Tallinn`
     * * `Europe/Tirane`
     * * `Europe/Tiraspol`
     * * `Europe/Ulyanovsk`
     * * `Europe/Uzhgorod`
     * * `Europe/Vaduz`
     * * `Europe/Vatican`
     * * `Europe/Vienna`
     * * `Europe/Vilnius`
     * * `Europe/Volgograd`
     * * `Europe/Warsaw`
     * * `Europe/Zagreb`
     * * `Europe/Zaporozhye`
     * * `Europe/Zurich`
     * * `GB`
     * * `GB-Eire`
     * * `GMT`
     * * `GMT+0`
     * * `GMT-0`
     * * `GMT0`
     * * `Greenwich`
     * * `HST`
     * * `Hongkong`
     * * `Iceland`
     * * `Indian/Antananarivo`
     * * `Indian/Chagos`
     * * `Indian/Christmas`
     * * `Indian/Cocos`
     * * `Indian/Comoro`
     * * `Indian/Kerguelen`
     * * `Indian/Mahe`
     * * `Indian/Maldives`
     * * `Indian/Mauritius`
     * * `Indian/Mayotte`
     * * `Indian/Reunion`
     * * `Iran`
     * * `Israel`
     * * `Jamaica`
     * * `Japan`
     * * `Kwajalein`
     * * `Libya`
     * * `MET`
     * * `MST`
     * * `MST7MDT`
     * * `Mexico/BajaNorte`
     * * `Mexico/BajaSur`
     * * `Mexico/General`
     * * `NZ`
     * * `NZ-CHAT`
     * * `Navajo`
     * * `PRC`
     * * `PST8PDT`
     * * `Pacific/Apia`
     * * `Pacific/Auckland`
     * * `Pacific/Bougainville`
     * * `Pacific/Chatham`
     * * `Pacific/Chuuk`
     * * `Pacific/Easter`
     * * `Pacific/Efate`
     * * `Pacific/Enderbury`
     * * `Pacific/Fakaofo`
     * * `Pacific/Fiji`
     * * `Pacific/Funafuti`
     * * `Pacific/Galapagos`
     * * `Pacific/Gambier`
     * * `Pacific/Guadalcanal`
     * * `Pacific/Guam`
     * * `Pacific/Honolulu`
     * * `Pacific/Johnston`
     * * `Pacific/Kanton`
     * * `Pacific/Kiritimati`
     * * `Pacific/Kosrae`
     * * `Pacific/Kwajalein`
     * * `Pacific/Majuro`
     * * `Pacific/Marquesas`
     * * `Pacific/Midway`
     * * `Pacific/Nauru`
     * * `Pacific/Niue`
     * * `Pacific/Norfolk`
     * * `Pacific/Noumea`
     * * `Pacific/Pago_Pago`
     * * `Pacific/Palau`
     * * `Pacific/Pitcairn`
     * * `Pacific/Pohnpei`
     * * `Pacific/Ponape`
     * * `Pacific/Port_Moresby`
     * * `Pacific/Rarotonga`
     * * `Pacific/Saipan`
     * * `Pacific/Samoa`
     * * `Pacific/Tahiti`
     * * `Pacific/Tarawa`
     * * `Pacific/Tongatapu`
     * * `Pacific/Truk`
     * * `Pacific/Wake`
     * * `Pacific/Wallis`
     * * `Pacific/Yap`
     * * `Poland`
     * * `Portugal`
     * * `ROC`
     * * `ROK`
     * * `Singapore`
     * * `Turkey`
     * * `UCT`
     * * `US/Alaska`
     * * `US/Aleutian`
     * * `US/Arizona`
     * * `US/Central`
     * * `US/East-Indiana`
     * * `US/Eastern`
     * * `US/Hawaii`
     * * `US/Indiana-Starke`
     * * `US/Michigan`
     * * `US/Mountain`
     * * `US/Pacific`
     * * `US/Samoa`
     * * `UTC`
     * * `Universal`
     * * `W-SU`
     * * `WET`
     * * `Zulu`
     * * `localtime`
     */
    timezone?: 'Africa/Abidjan' | 'Africa/Accra' | 'Africa/Addis_Ababa' | 'Africa/Algiers' | 'Africa/Asmara' | 'Africa/Asmera' | 'Africa/Bamako' | 'Africa/Bangui' | 'Africa/Banjul' | 'Africa/Bissau' | 'Africa/Blantyre' | 'Africa/Brazzaville' | 'Africa/Bujumbura' | 'Africa/Cairo' | 'Africa/Casablanca' | 'Africa/Ceuta' | 'Africa/Conakry' | 'Africa/Dakar' | 'Africa/Dar_es_Salaam' | 'Africa/Djibouti' | 'Africa/Douala' | 'Africa/El_Aaiun' | 'Africa/Freetown' | 'Africa/Gaborone' | 'Africa/Harare' | 'Africa/Johannesburg' | 'Africa/Juba' | 'Africa/Kampala' | 'Africa/Khartoum' | 'Africa/Kigali' | 'Africa/Kinshasa' | 'Africa/Lagos' | 'Africa/Libreville' | 'Africa/Lome' | 'Africa/Luanda' | 'Africa/Lubumbashi' | 'Africa/Lusaka' | 'Africa/Malabo' | 'Africa/Maputo' | 'Africa/Maseru' | 'Africa/Mbabane' | 'Africa/Mogadishu' | 'Africa/Monrovia' | 'Africa/Nairobi' | 'Africa/Ndjamena' | 'Africa/Niamey' | 'Africa/Nouakchott' | 'Africa/Ouagadougou' | 'Africa/Porto-Novo' | 'Africa/Sao_Tome' | 'Africa/Timbuktu' | 'Africa/Tripoli' | 'Africa/Tunis' | 'Africa/Windhoek' | 'America/Adak' | 'America/Anchorage' | 'America/Anguilla' | 'America/Antigua' | 'America/Araguaina' | 'America/Argentina/Buenos_Aires' | 'America/Argentina/Catamarca' | 'America/Argentina/ComodRivadavia' | 'America/Argentina/Cordoba' | 'America/Argentina/Jujuy' | 'America/Argentina/La_Rioja' | 'America/Argentina/Mendoza' | 'America/Argentina/Rio_Gallegos' | 'America/Argentina/Salta' | 'America/Argentina/San_Juan' | 'America/Argentina/San_Luis' | 'America/Argentina/Tucuman' | 'America/Argentina/Ushuaia' | 'America/Aruba' | 'America/Asuncion' | 'America/Atikokan' | 'America/Atka' | 'America/Bahia' | 'America/Bahia_Banderas' | 'America/Barbados' | 'America/Belem' | 'America/Belize' | 'America/Blanc-Sablon' | 'America/Boa_Vista' | 'America/Bogota' | 'America/Boise' | 'America/Buenos_Aires' | 'America/Cambridge_Bay' | 'America/Campo_Grande' | 'America/Cancun' | 'America/Caracas' | 'America/Catamarca' | 'America/Cayenne' | 'America/Cayman' | 'America/Chicago' | 'America/Chihuahua' | 'America/Ciudad_Juarez' | 'America/Coral_Harbour' | 'America/Cordoba' | 'America/Costa_Rica' | 'America/Coyhaique' | 'America/Creston' | 'America/Cuiaba' | 'America/Curacao' | 'America/Danmarkshavn' | 'America/Dawson' | 'America/Dawson_Creek' | 'America/Denver' | 'America/Detroit' | 'America/Dominica' | 'America/Edmonton' | 'America/Eirunepe' | 'America/El_Salvador' | 'America/Ensenada' | 'America/Fort_Nelson' | 'America/Fort_Wayne' | 'America/Fortaleza' | 'America/Glace_Bay' | 'America/Godthab' | 'America/Goose_Bay' | 'America/Grand_Turk' | 'America/Grenada' | 'America/Guadeloupe' | 'America/Guatemala' | 'America/Guayaquil' | 'America/Guyana' | 'America/Halifax' | 'America/Havana' | 'America/Hermosillo' | 'America/Indiana/Indianapolis' | 'America/Indiana/Knox' | 'America/Indiana/Marengo' | 'America/Indiana/Petersburg' | 'America/Indiana/Tell_City' | 'America/Indiana/Vevay' | 'America/Indiana/Vincennes' | 'America/Indiana/Winamac' | 'America/Indianapolis' | 'America/Inuvik' | 'America/Iqaluit' | 'America/Jamaica' | 'America/Jujuy' | 'America/Juneau' | 'America/Kentucky/Louisville' | 'America/Kentucky/Monticello' | 'America/Knox_IN' | 'America/Kralendijk' | 'America/La_Paz' | 'America/Lima' | 'America/Los_Angeles' | 'America/Louisville' | 'America/Lower_Princes' | 'America/Maceio' | 'America/Managua' | 'America/Manaus' | 'America/Marigot' | 'America/Martinique' | 'America/Matamoros' | 'America/Mazatlan' | 'America/Mendoza' | 'America/Menominee' | 'America/Merida' | 'America/Metlakatla' | 'America/Mexico_City' | 'America/Miquelon' | 'America/Moncton' | 'America/Monterrey' | 'America/Montevideo' | 'America/Montreal' | 'America/Montserrat' | 'America/Nassau' | 'America/New_York' | 'America/Nipigon' | 'America/Nome' | 'America/Noronha' | 'America/North_Dakota/Beulah' | 'America/North_Dakota/Center' | 'America/North_Dakota/New_Salem' | 'America/Nuuk' | 'America/Ojinaga' | 'America/Panama' | 'America/Pangnirtung' | 'America/Paramaribo' | 'America/Phoenix' | 'America/Port-au-Prince' | 'America/Port_of_Spain' | 'America/Porto_Acre' | 'America/Porto_Velho' | 'America/Puerto_Rico' | 'America/Punta_Arenas' | 'America/Rainy_River' | 'America/Rankin_Inlet' | 'America/Recife' | 'America/Regina' | 'America/Resolute' | 'America/Rio_Branco' | 'America/Rosario' | 'America/Santa_Isabel' | 'America/Santarem' | 'America/Santiago' | 'America/Santo_Domingo' | 'America/Sao_Paulo' | 'America/Scoresbysund' | 'America/Shiprock' | 'America/Sitka' | 'America/St_Barthelemy' | 'America/St_Johns' | 'America/St_Kitts' | 'America/St_Lucia' | 'America/St_Thomas' | 'America/St_Vincent' | 'America/Swift_Current' | 'America/Tegucigalpa' | 'America/Thule' | 'America/Thunder_Bay' | 'America/Tijuana' | 'America/Toronto' | 'America/Tortola' | 'America/Vancouver' | 'America/Virgin' | 'America/Whitehorse' | 'America/Winnipeg' | 'America/Yakutat' | 'America/Yellowknife' | 'Antarctica/Casey' | 'Antarctica/Davis' | 'Antarctica/DumontDUrville' | 'Antarctica/Macquarie' | 'Antarctica/Mawson' | 'Antarctica/McMurdo' | 'Antarctica/Palmer' | 'Antarctica/Rothera' | 'Antarctica/South_Pole' | 'Antarctica/Syowa' | 'Antarctica/Troll' | 'Antarctica/Vostok' | 'Arctic/Longyearbyen' | 'Asia/Aden' | 'Asia/Almaty' | 'Asia/Amman' | 'Asia/Anadyr' | 'Asia/Aqtau' | 'Asia/Aqtobe' | 'Asia/Ashgabat' | 'Asia/Ashkhabad' | 'Asia/Atyrau' | 'Asia/Baghdad' | 'Asia/Bahrain' | 'Asia/Baku' | 'Asia/Bangkok' | 'Asia/Barnaul' | 'Asia/Beirut' | 'Asia/Bishkek' | 'Asia/Brunei' | 'Asia/Calcutta' | 'Asia/Chita' | 'Asia/Choibalsan' | 'Asia/Chongqing' | 'Asia/Chungking' | 'Asia/Colombo' | 'Asia/Dacca' | 'Asia/Damascus' | 'Asia/Dhaka' | 'Asia/Dili' | 'Asia/Dubai' | 'Asia/Dushanbe' | 'Asia/Famagusta' | 'Asia/Gaza' | 'Asia/Harbin' | 'Asia/Hebron' | 'Asia/Ho_Chi_Minh' | 'Asia/Hong_Kong' | 'Asia/Hovd' | 'Asia/Irkutsk' | 'Asia/Istanbul' | 'Asia/Jakarta' | 'Asia/Jayapura' | 'Asia/Jerusalem' | 'Asia/Kabul' | 'Asia/Kamchatka' | 'Asia/Karachi' | 'Asia/Kashgar' | 'Asia/Kathmandu' | 'Asia/Katmandu' | 'Asia/Khandyga' | 'Asia/Kolkata' | 'Asia/Krasnoyarsk' | 'Asia/Kuala_Lumpur' | 'Asia/Kuching' | 'Asia/Kuwait' | 'Asia/Macao' | 'Asia/Macau' | 'Asia/Magadan' | 'Asia/Makassar' | 'Asia/Manila' | 'Asia/Muscat' | 'Asia/Nicosia' | 'Asia/Novokuznetsk' | 'Asia/Novosibirsk' | 'Asia/Omsk' | 'Asia/Oral' | 'Asia/Phnom_Penh' | 'Asia/Pontianak' | 'Asia/Pyongyang' | 'Asia/Qatar' | 'Asia/Qostanay' | 'Asia/Qyzylorda' | 'Asia/Rangoon' | 'Asia/Riyadh' | 'Asia/Saigon' | 'Asia/Sakhalin' | 'Asia/Samarkand' | 'Asia/Seoul' | 'Asia/Shanghai' | 'Asia/Singapore' | 'Asia/Srednekolymsk' | 'Asia/Taipei' | 'Asia/Tashkent' | 'Asia/Tbilisi' | 'Asia/Tehran' | 'Asia/Tel_Aviv' | 'Asia/Thimbu' | 'Asia/Thimphu' | 'Asia/Tokyo' | 'Asia/Tomsk' | 'Asia/Ujung_Pandang' | 'Asia/Ulaanbaatar' | 'Asia/Ulan_Bator' | 'Asia/Urumqi' | 'Asia/Ust-Nera' | 'Asia/Vientiane' | 'Asia/Vladivostok' | 'Asia/Yakutsk' | 'Asia/Yangon' | 'Asia/Yekaterinburg' | 'Asia/Yerevan' | 'Atlantic/Azores' | 'Atlantic/Bermuda' | 'Atlantic/Canary' | 'Atlantic/Cape_Verde' | 'Atlantic/Faeroe' | 'Atlantic/Faroe' | 'Atlantic/Jan_Mayen' | 'Atlantic/Madeira' | 'Atlantic/Reykjavik' | 'Atlantic/South_Georgia' | 'Atlantic/St_Helena' | 'Atlantic/Stanley' | 'Australia/ACT' | 'Australia/Adelaide' | 'Australia/Brisbane' | 'Australia/Broken_Hill' | 'Australia/Canberra' | 'Australia/Currie' | 'Australia/Darwin' | 'Australia/Eucla' | 'Australia/Hobart' | 'Australia/LHI' | 'Australia/Lindeman' | 'Australia/Lord_Howe' | 'Australia/Melbourne' | 'Australia/NSW' | 'Australia/North' | 'Australia/Perth' | 'Australia/Queensland' | 'Australia/South' | 'Australia/Sydney' | 'Australia/Tasmania' | 'Australia/Victoria' | 'Australia/West' | 'Australia/Yancowinna' | 'Brazil/Acre' | 'Brazil/DeNoronha' | 'Brazil/East' | 'Brazil/West' | 'CET' | 'CST6CDT' | 'Canada/Atlantic' | 'Canada/Central' | 'Canada/Eastern' | 'Canada/Mountain' | 'Canada/Newfoundland' | 'Canada/Pacific' | 'Canada/Saskatchewan' | 'Canada/Yukon' | 'Chile/Continental' | 'Chile/EasterIsland' | 'Cuba' | 'EET' | 'EST' | 'EST5EDT' | 'Egypt' | 'Eire' | 'Etc/GMT' | 'Etc/GMT+0' | 'Etc/GMT+1' | 'Etc/GMT+10' | 'Etc/GMT+11' | 'Etc/GMT+12' | 'Etc/GMT+2' | 'Etc/GMT+3' | 'Etc/GMT+4' | 'Etc/GMT+5' | 'Etc/GMT+6' | 'Etc/GMT+7' | 'Etc/GMT+8' | 'Etc/GMT+9' | 'Etc/GMT-0' | 'Etc/GMT-1' | 'Etc/GMT-10' | 'Etc/GMT-11' | 'Etc/GMT-12' | 'Etc/GMT-13' | 'Etc/GMT-14' | 'Etc/GMT-2' | 'Etc/GMT-3' | 'Etc/GMT-4' | 'Etc/GMT-5' | 'Etc/GMT-6' | 'Etc/GMT-7' | 'Etc/GMT-8' | 'Etc/GMT-9' | 'Etc/GMT0' | 'Etc/Greenwich' | 'Etc/UCT' | 'Etc/UTC' | 'Etc/Universal' | 'Etc/Zulu' | 'Europe/Amsterdam' | 'Europe/Andorra' | 'Europe/Astrakhan' | 'Europe/Athens' | 'Europe/Belfast' | 'Europe/Belgrade' | 'Europe/Berlin' | 'Europe/Bratislava' | 'Europe/Brussels' | 'Europe/Bucharest' | 'Europe/Budapest' | 'Europe/Busingen' | 'Europe/Chisinau' | 'Europe/Copenhagen' | 'Europe/Dublin' | 'Europe/Gibraltar' | 'Europe/Guernsey' | 'Europe/Helsinki' | 'Europe/Isle_of_Man' | 'Europe/Istanbul' | 'Europe/Jersey' | 'Europe/Kaliningrad' | 'Europe/Kiev' | 'Europe/Kirov' | 'Europe/Kyiv' | 'Europe/Lisbon' | 'Europe/Ljubljana' | 'Europe/London' | 'Europe/Luxembourg' | 'Europe/Madrid' | 'Europe/Malta' | 'Europe/Mariehamn' | 'Europe/Minsk' | 'Europe/Monaco' | 'Europe/Moscow' | 'Europe/Nicosia' | 'Europe/Oslo' | 'Europe/Paris' | 'Europe/Podgorica' | 'Europe/Prague' | 'Europe/Riga' | 'Europe/Rome' | 'Europe/Samara' | 'Europe/San_Marino' | 'Europe/Sarajevo' | 'Europe/Saratov' | 'Europe/Simferopol' | 'Europe/Skopje' | 'Europe/Sofia' | 'Europe/Stockholm' | 'Europe/Tallinn' | 'Europe/Tirane' | 'Europe/Tiraspol' | 'Europe/Ulyanovsk' | 'Europe/Uzhgorod' | 'Europe/Vaduz' | 'Europe/Vatican' | 'Europe/Vienna' | 'Europe/Vilnius' | 'Europe/Volgograd' | 'Europe/Warsaw' | 'Europe/Zagreb' | 'Europe/Zaporozhye' | 'Europe/Zurich' | 'GB' | 'GB-Eire' | 'GMT' | 'GMT+0' | 'GMT-0' | 'GMT0' | 'Greenwich' | 'HST' | 'Hongkong' | 'Iceland' | 'Indian/Antananarivo' | 'Indian/Chagos' | 'Indian/Christmas' | 'Indian/Cocos' | 'Indian/Comoro' | 'Indian/Kerguelen' | 'Indian/Mahe' | 'Indian/Maldives' | 'Indian/Mauritius' | 'Indian/Mayotte' | 'Indian/Reunion' | 'Iran' | 'Israel' | 'Jamaica' | 'Japan' | 'Kwajalein' | 'Libya' | 'MET' | 'MST' | 'MST7MDT' | 'Mexico/BajaNorte' | 'Mexico/BajaSur' | 'Mexico/General' | 'NZ' | 'NZ-CHAT' | 'Navajo' | 'PRC' | 'PST8PDT' | 'Pacific/Apia' | 'Pacific/Auckland' | 'Pacific/Bougainville' | 'Pacific/Chatham' | 'Pacific/Chuuk' | 'Pacific/Easter' | 'Pacific/Efate' | 'Pacific/Enderbury' | 'Pacific/Fakaofo' | 'Pacific/Fiji' | 'Pacific/Funafuti' | 'Pacific/Galapagos' | 'Pacific/Gambier' | 'Pacific/Guadalcanal' | 'Pacific/Guam' | 'Pacific/Honolulu' | 'Pacific/Johnston' | 'Pacific/Kanton' | 'Pacific/Kiritimati' | 'Pacific/Kosrae' | 'Pacific/Kwajalein' | 'Pacific/Majuro' | 'Pacific/Marquesas' | 'Pacific/Midway' | 'Pacific/Nauru' | 'Pacific/Niue' | 'Pacific/Norfolk' | 'Pacific/Noumea' | 'Pacific/Pago_Pago' | 'Pacific/Palau' | 'Pacific/Pitcairn' | 'Pacific/Pohnpei' | 'Pacific/Ponape' | 'Pacific/Port_Moresby' | 'Pacific/Rarotonga' | 'Pacific/Saipan' | 'Pacific/Samoa' | 'Pacific/Tahiti' | 'Pacific/Tarawa' | 'Pacific/Tongatapu' | 'Pacific/Truk' | 'Pacific/Wake' | 'Pacific/Wallis' | 'Pacific/Yap' | 'Poland' | 'Portugal' | 'ROC' | 'ROK' | 'Singapore' | 'Turkey' | 'UCT' | 'US/Alaska' | 'US/Aleutian' | 'US/Arizona' | 'US/Central' | 'US/East-Indiana' | 'US/Eastern' | 'US/Hawaii' | 'US/Indiana-Starke' | 'US/Michigan' | 'US/Mountain' | 'US/Pacific' | 'US/Samoa' | 'UTC' | 'Universal' | 'W-SU' | 'WET' | 'Zulu' | 'localtime' | '';
    /**
     * How many consecutive missed or failed check-ins in a row before creating a new issue.
     */
    failure_issue_threshold?: number | null;
    /**
     * How many successful check-ins in a row before resolving an issue.
     */
    recovery_threshold?: number | null;
};
type CreateProjectReleaseResponse = {
    /**
     * Version control reference, such as a commit SHA or tag
     */
    ref?: string | null;
    /**
     * Release URL
     */
    url?: string | null;
    /**
     * When the release went live (ISO 8601)
     */
    dateReleased?: string | null;
    /**
     * When the release was created (ISO 8601)
     */
    dateCreated?: string | null;
    /**
     * When the release started (ISO 8601)
     */
    dateStarted?: string | null;
    /**
     * Release owner
     */
    owner?: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * Most recent commit in the release
     */
    lastCommit?: {
        /**
         * Commit SHA
         */
        id: string;
        /**
         * Commit message
         */
        message: string | null;
        /**
         * When the commit was made (ISO 8601)
         */
        dateCreated: string;
        /**
         * Pull request the commit belongs to
         */
        pullRequest: {
            /**
             * Number or key of the pull request in the provider
             */
            id: string;
            /**
             * Title of the pull request
             */
            title: string | null;
            /**
             * Description of the pull request
             */
            message: string | null;
            /**
             * When Sentry recorded the pull request (ISO 8601)
             */
            dateCreated: string;
            /**
             * When the pull request was merged (ISO 8601). Null when it isn't merged
             */
            mergedAt: string | null;
            /**
             * State of the pull request: merged, open, closed, draft or unknown. Null when not known
             */
            status: 'merged' | 'open' | 'closed' | 'draft' | 'unknown' | null;
            /**
             * Repository of the pull request
             */
            repository: {
                /**
                 * URL of the repository
                 */
                url?: string | null;
                /**
                 * Provider of the repository, with its id and name
                 */
                provider?: {
                    [key: string]: string;
                };
                /**
                 * Status of the repository
                 */
                status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                /**
                 * ID of the repository's integration. Null for repositories added without an integration
                 */
                integrationId?: string | null;
                /**
                 * Identifier of the repository in the provider, such as owner/name
                 */
                externalSlug?: string | null;
                /**
                 * ID of the repository in the provider
                 */
                externalId?: string | null;
                /**
                 * Settings of the repository. Only set when expand includes settings. Null when it has none
                 */
                settings?: {
                    /**
                     * Whether AI code review is on for the repository
                     */
                    enabledCodeReview: boolean;
                    /**
                     * Pull request events that start a code review: on_new_commit or on_ready_for_review
                     */
                    codeReviewTriggers: Array<string>;
                } | null;
                /**
                 * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                 */
                projects?: Array<{
                    /**
                     * ID of the project
                     */
                    id: string;
                    /**
                     * Slug of the project
                     */
                    slug: string;
                    /**
                     * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                     */
                    source: string;
                    /**
                     * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                     */
                    sourceRoots: Array<string>;
                }>;
                /**
                 * ID of the repository
                 */
                id: string;
                /**
                 * Name of the repository, such as owner/name
                 */
                name: string;
                /**
                 * When the repository was added to Sentry (ISO 8601)
                 */
                dateCreated: string;
            };
            /**
             * Author of the pull request, or an empty object when it has none
             */
            author: {
                /**
                 * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                 */
                identities?: Array<{
                    /**
                     * SSO identity ID
                     */
                    id: string;
                    /**
                     * User's identifier at the auth provider
                     */
                    name: string;
                    /**
                     * Organization the auth provider belongs to
                     */
                    organization: {
                        /**
                         * Organization slug
                         */
                        slug: string;
                        /**
                         * Organization name
                         */
                        name: string;
                    };
                    /**
                     * Auth provider of the identity
                     */
                    provider: {
                        /**
                         * Auth provider key, such as google or saml2
                         */
                        id: string;
                        /**
                         * Display name of the auth provider
                         */
                        name: string;
                    };
                    /**
                     * When the identity was last verified by signing in through the auth provider
                     */
                    dateVerified: string;
                    /**
                     * When the identity was last synced from the auth provider
                     */
                    dateSynced: string;
                }>;
                /**
                 * User avatar
                 */
                avatar?: {
                    /**
                     * Avatar type
                     */
                    avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                    /**
                     * ID of the uploaded avatar image, or null
                     */
                    avatarUuid?: string | null;
                    /**
                     * URL of the avatar image, or null if none is set
                     */
                    avatarUrl?: string | null;
                };
                /**
                 * Two-factor authenticators of the user, without backup methods such as recovery codes
                 */
                authenticators?: Array<{
                    /**
                     * Authenticator ID
                     */
                    id: string;
                    /**
                     * Authenticator type, such as totp, sms, u2f or recovery
                     */
                    type: string;
                    /**
                     * Display name of the authenticator type
                     */
                    name: string;
                    /**
                     * When the authenticator was added
                     */
                    dateCreated: string;
                    /**
                     * When the authenticator was last used, or null
                     */
                    dateUsed: string | null;
                }>;
                /**
                 * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                 */
                canReset2fa?: boolean;
                /**
                 * User ID
                 */
                id: string;
                /**
                 * Display name: the user's name, or their email or username if no name is set
                 */
                name: string;
                /**
                 * Username
                 */
                username: string;
                /**
                 * Primary email address
                 */
                email: string;
                /**
                 * Gravatar URL for the primary email address
                 */
                avatarUrl: string;
                /**
                 * Whether the account is active
                 */
                isActive: boolean;
                /**
                 * Whether the account is suspended. Suspended users can't sign in
                 */
                isSuspended: boolean;
                /**
                 * Whether the user has a password set
                 */
                hasPasswordAuth: boolean;
                /**
                 * Whether the account is managed, which stops the user from changing their username, password and similar details
                 */
                isManaged: boolean;
                /**
                 * When the account was created
                 */
                dateJoined: string;
                /**
                 * When the user last signed in, or null
                 */
                lastLogin: string | null;
                /**
                 * Whether the user has two-factor authentication enabled
                 */
                has2fa: boolean;
                /**
                 * When the user was last active, or null
                 */
                lastActive: string | null;
                /**
                 * Whether the user is a superuser
                 */
                isSuperuser: boolean;
                /**
                 * Whether the user has staff status
                 */
                isStaff: boolean;
                /**
                 * Deprecated. Always an empty object
                 */
                experiments: {
                    [key: string]: string;
                };
                /**
                 * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                 */
                emails: Array<{
                    /**
                     * Email ID
                     */
                    id: string;
                    /**
                     * Email address
                     */
                    email: string;
                    /**
                     * Whether the email address is verified
                     */
                    is_verified: boolean;
                }>;
            } | {
                /**
                 * Commit author name
                 */
                name: string | null;
                /**
                 * Commit author email
                 */
                email: string;
            } | {
                [key: string]: unknown;
            };
            /**
             * URL of the pull request in the provider, or null when the provider can't build one
             */
            externalUrl: string | null;
        } | null;
        /**
         * How the commit was found as a suspect commit: via commit in release or via SCM integration. Empty for other commits
         */
        suspectCommitType: string;
        /**
         * Repository the commit belongs to
         */
        repository?: {
            /**
             * URL of the repository
             */
            url?: string | null;
            /**
             * Provider of the repository, with its id and name
             */
            provider?: {
                [key: string]: string;
            };
            /**
             * Status of the repository
             */
            status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
            /**
             * ID of the repository's integration. Null for repositories added without an integration
             */
            integrationId?: string | null;
            /**
             * Identifier of the repository in the provider, such as owner/name
             */
            externalSlug?: string | null;
            /**
             * ID of the repository in the provider
             */
            externalId?: string | null;
            /**
             * Settings of the repository. Only set when expand includes settings. Null when it has none
             */
            settings?: {
                /**
                 * Whether AI code review is on for the repository
                 */
                enabledCodeReview: boolean;
                /**
                 * Pull request events that start a code review: on_new_commit or on_ready_for_review
                 */
                codeReviewTriggers: Array<string>;
            } | null;
            /**
             * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
             */
            projects?: Array<{
                /**
                 * ID of the project
                 */
                id: string;
                /**
                 * Slug of the project
                 */
                slug: string;
                /**
                 * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                 */
                source: string;
                /**
                 * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                 */
                sourceRoots: Array<string>;
            }>;
            /**
             * ID of the repository
             */
            id: string;
            /**
             * Name of the repository, such as owner/name
             */
            name: string;
            /**
             * When the repository was added to Sentry (ISO 8601)
             */
            dateCreated: string;
        };
        /**
         * Author of the commit: a Sentry user when the email matches one, otherwise the name and email from the commit
         */
        author?: {
            /**
             * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
             */
            identities?: Array<{
                /**
                 * SSO identity ID
                 */
                id: string;
                /**
                 * User's identifier at the auth provider
                 */
                name: string;
                /**
                 * Organization the auth provider belongs to
                 */
                organization: {
                    /**
                     * Organization slug
                     */
                    slug: string;
                    /**
                     * Organization name
                     */
                    name: string;
                };
                /**
                 * Auth provider of the identity
                 */
                provider: {
                    /**
                     * Auth provider key, such as google or saml2
                     */
                    id: string;
                    /**
                     * Display name of the auth provider
                     */
                    name: string;
                };
                /**
                 * When the identity was last verified by signing in through the auth provider
                 */
                dateVerified: string;
                /**
                 * When the identity was last synced from the auth provider
                 */
                dateSynced: string;
            }>;
            /**
             * User avatar
             */
            avatar?: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Two-factor authenticators of the user, without backup methods such as recovery codes
             */
            authenticators?: Array<{
                /**
                 * Authenticator ID
                 */
                id: string;
                /**
                 * Authenticator type, such as totp, sms, u2f or recovery
                 */
                type: string;
                /**
                 * Display name of the authenticator type
                 */
                name: string;
                /**
                 * When the authenticator was added
                 */
                dateCreated: string;
                /**
                 * When the authenticator was last used, or null
                 */
                dateUsed: string | null;
            }>;
            /**
             * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
             */
            canReset2fa?: boolean;
            /**
             * User ID
             */
            id: string;
            /**
             * Display name: the user's name, or their email or username if no name is set
             */
            name: string;
            /**
             * Username
             */
            username: string;
            /**
             * Primary email address
             */
            email: string;
            /**
             * Gravatar URL for the primary email address
             */
            avatarUrl: string;
            /**
             * Whether the account is active
             */
            isActive: boolean;
            /**
             * Whether the account is suspended. Suspended users can't sign in
             */
            isSuspended: boolean;
            /**
             * Whether the user has a password set
             */
            hasPasswordAuth: boolean;
            /**
             * Whether the account is managed, which stops the user from changing their username, password and similar details
             */
            isManaged: boolean;
            /**
             * When the account was created
             */
            dateJoined: string;
            /**
             * When the user last signed in, or null
             */
            lastLogin: string | null;
            /**
             * Whether the user has two-factor authentication enabled
             */
            has2fa: boolean;
            /**
             * When the user was last active, or null
             */
            lastActive: string | null;
            /**
             * Whether the user is a superuser
             */
            isSuperuser: boolean;
            /**
             * Whether the user has staff status
             */
            isStaff: boolean;
            /**
             * Deprecated. Always an empty object
             */
            experiments: {
                [key: string]: string;
            };
            /**
             * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
             */
            emails: Array<{
                /**
                 * Email ID
                 */
                id: string;
                /**
                 * Email address
                 */
                email: string;
                /**
                 * Whether the email address is verified
                 */
                is_verified: boolean;
            }>;
        } | {
            /**
             * Commit author name
             */
            name: string | null;
            /**
             * Commit author email
             */
            email: string;
        } | {
            [key: string]: unknown;
        };
    } | null;
    /**
     * Most recent deploy of the release
     */
    lastDeploy?: {
        /**
         * When the deploy started (ISO 8601)
         */
        dateStarted?: string | null;
        /**
         * URL of the deploy
         */
        url?: string | null;
        /**
         * ID of the deploy
         */
        id: string;
        /**
         * Environment the release was deployed to
         */
        environment: string;
        /**
         * When the deploy finished (ISO 8601)
         */
        dateFinished: string;
        /**
         * Name of the deploy
         */
        name: string | null;
    } | null;
    /**
     * When the release received its first event (ISO 8601)
     */
    firstEvent?: string | null;
    /**
     * When the release received its most recent event (ISO 8601)
     */
    lastEvent?: string | null;
    /**
     * Session bounds and neighboring release versions in the current project, when a project is requested
     */
    currentProjectMeta?: {
        /**
         * Start of the release's sessions in the project (ISO 8601)
         */
        sessionsLowerBound?: string | null;
        /**
         * End of the release's sessions in the project (ISO 8601)
         */
        sessionsUpperBound?: string | null;
        /**
         * Version of the next release in the project
         */
        nextReleaseVersion?: string | null;
        /**
         * Version of the previous release in the project
         */
        prevReleaseVersion?: string | null;
        /**
         * Version of the first release in the project
         */
        firstReleaseVersion?: string | null;
        /**
         * Version of the latest release in the project
         */
        lastReleaseVersion?: string | null;
    } | null;
    /**
     * User agent of the client that created the release
     */
    userAgent?: string | null;
    /**
     * Adoption stage of the release in each project, keyed by project slug
     */
    adoptionStages?: {
        [key: string]: {
            /**
             * Adoption stage of the release
             */
            stage: 'adopted' | 'low_adoption' | 'replaced';
            /**
             * When the release was adopted (ISO 8601)
             */
            adopted: string | null;
            /**
             * When the release stopped being adopted (ISO 8601)
             */
            unadopted: string | null;
        };
    } | null;
    /**
     * Release ID
     */
    id: number;
    /**
     * Version of the release
     */
    version: string;
    /**
     * Number of new issues first seen in the release
     */
    newGroups: number;
    /**
     * Release status
     */
    status: 'open' | 'archived';
    /**
     * Shortened release version
     */
    shortVersion: string;
    /**
     * Parsed version information
     */
    versionInfo: {
        /**
         * Human-readable version, such as 1.0.0 (123)
         */
        description?: string;
        /**
         * Package name parsed from the release version, such as com.example.app
         */
        package: string | null;
        /**
         * Parsed version: the raw string, plus major, minor, patch, pre, buildCode and components when it's a semantic version
         */
        version: {
            /**
             * Major version
             */
            major?: number;
            /**
             * Minor version
             */
            minor?: number;
            /**
             * Patch version
             */
            patch?: number;
            /**
             * Pre-release identifier, such as rc1
             */
            pre?: string | null;
            /**
             * Build code, such as 123
             */
            buildCode?: string | null;
            /**
             * Number of version components given
             */
            components?: number;
            /**
             * Version string the release was created with
             */
            raw: string;
        };
        /**
         * Build hash parsed from the release version
         */
        buildHash: string | null;
    } | null;
    /**
     * Extra data stored on the release
     */
    data: {
        [key: string]: unknown;
    };
    /**
     * Number of commits in the release
     */
    commitCount: number;
    /**
     * Number of deploys of the release
     */
    deployCount: number;
    /**
     * Authors of the release's commits
     */
    authors: Array<{
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | {
        /**
         * Commit author name
         */
        name: string | null;
        /**
         * Commit author email
         */
        email: string;
    }>;
    /**
     * Projects in the release
     */
    projects: Array<{
        /**
         * Release health data for the project. Only included when health data is requested
         */
        healthData?: {
            /**
             * Median session duration in seconds
             */
            durationP50?: number | null;
            /**
             * 90th percentile session duration in seconds
             */
            durationP90?: number | null;
            /**
             * Percentage of users who didn't experience a crash
             */
            crashFreeUsers?: number | null;
            /**
             * Percentage of sessions that didn't crash
             */
            crashFreeSessions?: number | null;
            /**
             * Total number of users in the release
             */
            totalUsers?: number | null;
            /**
             * Number of users in the release over the last 24 hours
             */
            totalUsers24h?: number | null;
            /**
             * Number of users in the project over the last 24 hours
             */
            totalProjectUsers24h?: number | null;
            /**
             * Total number of sessions in the release
             */
            totalSessions?: number | null;
            /**
             * Number of sessions in the release over the last 24 hours
             */
            totalSessions24h?: number | null;
            /**
             * Number of sessions in the project over the last 24 hours
             */
            totalProjectSessions24h?: number | null;
            /**
             * Percentage of the project's users over the last 24 hours that were on the release
             */
            adoption?: number | null;
            /**
             * Percentage of the project's sessions over the last 24 hours that were on the release
             */
            sessionsAdoption?: number | null;
            /**
             * Number of crashed sessions
             */
            sessionsCrashed: number;
            /**
             * Number of sessions with errors
             */
            sessionsErrored: number;
            /**
             * Whether the release has session data
             */
            hasHealthData: boolean;
            /**
             * Session or user counts over time, keyed by stats period
             */
            stats: {
                [key: string]: Array<Array<number>>;
            };
        } | null;
        /**
         * When the release was released in the project (ISO 8601)
         */
        dateReleased?: string | null;
        /**
         * When the release was created (ISO 8601)
         */
        dateCreated?: string | null;
        /**
         * When work on the release started (ISO 8601)
         */
        dateStarted?: string | null;
        /**
         * ID of the project
         */
        id: number;
        /**
         * Slug of the project
         */
        slug: string;
        /**
         * Name of the project
         */
        name: string;
        /**
         * Platform of the project
         */
        platform: string | null;
        /**
         * Platforms of the project
         */
        platforms: Array<string> | null;
        /**
         * Whether the release has session data in the project
         */
        hasHealthData: boolean;
        /**
         * Number of new issues first seen in the release in the project
         */
        newGroups: number;
    }>;
};
type CreateServiceAccountResponse = {
    id: string;
    name: string;
    scopes: Array<string>;
    projectIds: Array<string>;
    allProjects: boolean;
    ownerKind: string | null;
    dateCreated: string;
};
type CreateServiceAccountTokenResponse = {
    id: string;
    name: string;
    scopes: Array<string>;
    tokenLastCharacters: string;
    dateCreated: string;
    dateLastUsed: string | null;
    dateExpires: string | null;
    token?: string;
};
type CreateTelemetryClassifierResponse = {
    id: string;
    projectId: string;
    name: string;
    resultAttribute: string;
    dataset: 'conversation' | 'trace_spans';
    filterQuery: string;
    status: 'disabled' | 'enabled';
    prebuiltClassifierKey: string | null;
    naturalLanguagePrompt: string | null;
    outputType: 'binary' | 'choice' | 'score';
    binaryThreshold: number | null;
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    dateAdded: string;
    dateUpdated: string;
};
type CronSchedule = {
    crontab: string;
    timezone?: string;
};
type CrossEvent = {
    /**
     * The search query for this cross-event entry.
     */
    query: string;
    /**
     * The event type this cross-event query targets.
     *
     * * `spans`
     * * `logs`
     * * `metrics`
     */
    type: 'spans' | 'logs' | 'metrics';
    /**
     * The metric configuration (only used when type is metrics).
     */
    metric?: Metric | null;
};
type CsrfTokenResponse = {
    detail: string;
    session: {
        todoEmailVerification?: boolean | null;
        todo2faVerification?: boolean | null;
        todoPasswordReset?: boolean | null;
        todo2faSetup?: boolean | null;
        userId?: string | null;
        sessionCsrfToken?: string | null;
        sessionExpiryDate?: string | null;
        sessionOrgs?: Array<string> | null;
    };
};
type DashboardDetailsModel = {
    /**
     * Saved environment filter for the dashboard
     */
    environment?: Array<string>;
    /**
     * Saved relative time range, such as 24h
     */
    period?: string;
    /**
     * Whether the saved time range is shown in UTC
     */
    utc?: string;
    /**
     * Whether the saved start time was outside data retention and was moved forward
     */
    expired?: boolean;
    /**
     * Saved start of the time range (ISO 8601)
     */
    start?: string;
    /**
     * Saved end of the time range (ISO 8601)
     */
    end?: string;
    /**
     * ID of the dashboard
     */
    id: string;
    /**
     * Title of the dashboard
     */
    title: string;
    /**
     * When the dashboard was created (ISO 8601)
     */
    dateCreated: string;
    /**
     * User who created the dashboard
     */
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * Widgets on the dashboard
     */
    widgets: Array<{
        /**
         * ID of the widget
         */
        id: string;
        /**
         * Title of the widget
         */
        title: string;
        /**
         * Description of the widget
         */
        description: string | null;
        /**
         * How the widget is displayed, such as line, area, bar, table or big_number
         */
        displayType: string | null;
        /**
         * Thresholds that color the widget's values
         */
        thresholds: {
            /**
             * Whether higher (+) or lower (-) values are better. Empty when unset
             */
            preferredPolarity?: string;
            /**
             * Time window the thresholds apply to, as a stats period such as 5m, 1h or 1d
             */
            timeWindow?: string;
            /**
             * Threshold maximums, keyed max1 and max2
             */
            max_values: {
                [key: string]: number;
            };
            /**
             * Unit of the threshold values
             */
            unit: string;
        } | null;
        /**
         * Time interval for the widget's series, such as 5m
         */
        interval: string;
        /**
         * When the widget was created (ISO 8601)
         */
        dateCreated: string;
        /**
         * ID of the dashboard the widget belongs to
         */
        dashboardId: string;
        /**
         * Queries that provide the widget's data
         */
        queries: Array<{
            /**
             * ID of the widget query
             */
            id: string;
            /**
             * Name of the query, used as the series name
             */
            name: string;
            /**
             * Fields the query selects
             */
            fields: Array<string>;
            /**
             * Aggregate functions the query computes
             */
            aggregates: Array<string>;
            /**
             * Transformations applied to aggregates, keyed by the aggregate's index
             */
            transformations: {
                [key: string]: Array<string>;
            };
            /**
             * Columns the query groups by
             */
            columns: Array<string>;
            /**
             * Aliases shown in place of field names in table headers
             */
            fieldAliases: Array<string>;
            /**
             * Search query that filters the data
             */
            conditions: string;
            /**
             * Field the results are sorted by
             */
            orderby: string;
            /**
             * ID of the widget the query belongs to
             */
            widgetId: string;
            /**
             * On-demand metric extraction settings for the query
             */
            onDemand: Array<{
                /**
                 * Whether on-demand metric extraction is enabled for the query
                 */
                enabled: boolean;
                /**
                 * On-demand extraction state, such as enabled:enrolled or disabled:high-cardinality
                 */
                extractionState: string;
                /**
                 * ID of the widget query
                 */
                dashboardWidgetQueryId: number;
            }>;
            /**
             * Whether the query is hidden from the UI
             */
            isHidden: boolean;
            /**
             * Index of the aggregate shown by Big Number widgets
             */
            selectedAggregate: number | null;
            /**
             * Dashboards linked from fields in the query's results
             */
            linkedDashboards: Array<{
                /**
                 * Field that links to the dashboard
                 */
                field: string;
                /**
                 * ID of the linked dashboard
                 */
                dashboardId: number;
            }>;
        }>;
        /**
         * Maximum number of series or rows the widget shows
         */
        limit: number | null;
        /**
         * Dataset the widget queries, such as error-events, spans, logs or issue
         */
        widgetType: string | null;
        /**
         * Position and size of the widget on the dashboard grid
         */
        layout: {
            [key: string]: number;
        } | null;
        /**
         * Y-axis range: auto or dataMin
         */
        axisRange: string | null;
        /**
         * Legend style: default or breakdown
         */
        legendType: 'default' | 'breakdown' | null;
        /**
         * Whether the widget's dataset was chosen by the user or inferred
         */
        datasetSource: string | null;
        /**
         * Explore URLs for each query, for widgets that query transactions
         */
        exploreUrls?: Array<string> | null;
        /**
         * Parts of each query that were dropped when the widget was migrated from transactions to spans
         */
        changedReason: Array<{
            /**
             * Sort orders that were dropped when the widget was migrated from transactions to spans
             */
            orderby: Array<{
                [key: string]: string;
            }> | null;
            /**
             * Equations that were dropped when the widget was migrated from transactions to spans
             */
            equations: Array<{
                [key: string]: string | Array<string>;
            }> | null;
            /**
             * Columns that were dropped when the widget was migrated from transactions to spans
             */
            selected_columns: Array<string>;
        }> | null;
    }>;
    /**
     * Saved project filter for the dashboard. [-1] means all projects
     */
    projects: Array<number>;
    /**
     * Saved release and global filters for the dashboard
     */
    filters: {
        /**
         * Saved release filter
         */
        release?: Array<string>;
        /**
         * Saved release ID filter
         */
        releaseId?: Array<string>;
        /**
         * Saved global filters applied to every widget
         */
        globalFilter?: Array<{
            /**
             * Widget dataset the filter applies to, such as error-events, transaction-like, spans or logs
             */
            dataset: string;
            /**
             * Tag or attribute being filtered
             */
            tag: {
                /**
                 * Key of the tag or attribute the filter applies to
                 */
                key: string;
                /**
                 * Display name of the tag or attribute
                 */
                name: string;
                /**
                 * Kind of the field, such as tag, measurement or field
                 */
                kind?: string;
            };
            /**
             * Filter condition in search syntax, such as browser.name:[Chrome]
             */
            value: string;
            /**
             * Whether the filter comes from a link and isn't saved by the user
             */
            isTemporary?: boolean;
        }>;
    };
    /**
     * Edit permissions for the dashboard
     */
    permissions: {
        /**
         * Whether everyone in the organization can edit the dashboard
         */
        isEditableByEveryone: boolean;
        /**
         * IDs of the teams that can edit the dashboard
         */
        teamsWithEditAccess: Array<number>;
    } | null;
    /**
     * Whether the requesting user favorited the dashboard
     */
    isFavorited: boolean;
    /**
     * ID of the prebuilt dashboard this dashboard comes from
     */
    prebuiltId: number | null;
    /**
     * Query priority for the dashboard: normal or faster
     */
    queryPriority: string;
};
type DashboardFavoriteRequest = {
    /**
     * `true` to star the dashboard for the requesting user, `false` to unstar it.
     */
    shouldFavorite: boolean;
};
type DashboardStarredOrder = {
    /**
     * IDs of the requesting user's starred dashboards, in their new order.
     */
    dashboard_ids: Array<number>;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type DashboardWidget = {
    /**
     * ID of an existing widget. Omit it to create a new widget.
     */
    id?: string;
    /**
     * Title of the widget.
     */
    title?: string;
    /**
     * Description of the widget, shown as a tooltip, up to 350 characters. For a text widget, its markdown content, up to 15,000 characters.
     */
    description?: string | null;
    /**
     * Thresholds that color the widget's values.
     */
    thresholds?: {
        [key: string]: unknown;
    } | null;
    /**
     * How the widget is displayed, such as line, area, bar, table or big_number.
     */
    display_type?: 'line' | 'area' | 'bar' | 'table' | 'big_number' | 'details' | 'categorical_bar' | 'text' | 'heatmap';
    /**
     * Time interval for the widget's series, such as 5m.
     */
    interval?: string;
    /**
     * Queries that provide the widget's data, one per series. All queries on a widget share the same `aggregates`, `columns`, and `orderby`. To plot several aggregates, put them in one query's `aggregates`.
     */
    queries?: Array<DashboardWidgetQuery>;
    /**
     * Dataset the widget queries: `spans` for most widgets, `error-events` for errors, `logs`, `tracemetrics` for application metrics, or `issue` for issues. `discover` and `transaction-like` are deprecated. Text widgets have none.
     *
     * * `discover`
     * * `issue`
     * * `metrics`
     * * `error-events`
     * * `transaction-like`
     * * `spans`
     * * `logs`
     * * `tracemetrics`
     * * `preprod-app-size`
     */
    widget_type?: 'discover' | 'issue' | 'metrics' | 'error-events' | 'transaction-like' | 'spans' | 'logs' | 'tracemetrics' | 'preprod-app-size' | null;
    /**
     * Maximum number of series or rows the widget shows. Required on charts with group-by columns. At most 20 for tables, 25 for categorical bar charts, and 10 for other charts.
     */
    limit?: number | null;
    /**
     * Position and size of the widget on the dashboard grid.
     */
    layout?: WidgetLayout | null;
    /**
     * Y-axis range: auto or dataMin.
     *
     * * `auto`
     * * `dataMin`
     */
    axis_range?: 'auto' | 'dataMin' | null;
    /**
     * Legend style: default or breakdown.
     *
     * * `default`
     * * `breakdown`
     */
    legend_type?: 'default' | 'breakdown' | null;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type DashboardWidgetQuery = {
    /**
     * ID of an existing query. Omit it to create a new query.
     */
    id?: string;
    /**
     * Every field the query selects: its `columns` and `aggregates`. Tables list all of them in display order. Charts list the aggregates and any group-by columns.
     */
    fields?: Array<string>;
    /**
     * Aggregate functions or `equation|<expr>` expressions to compute, such as `count()` or `p95(span.duration)`. Charts plot them on the Y axis, and tables show them as columns. Which functions are valid depends on the widget's dataset.
     *
     * - In `spans` and `logs`, refer to a numeric custom attribute as `tags[<name>,number]`, such as `p95(tags[queue_wait_ms,number])`. A bare custom attribute is a string, so numeric aggregates over it fail.
     * - `issue` charts take only `count(new_issues)` or `count(resolved_issues)`. Issue tables take none.
     * - `tracemetrics` aggregates take four arguments: `func(value, metric_name, metric_type, metric_unit)`, such as `p95(value, my.app.latency, distribution, millisecond)`. `metric_type` is `counter`, `gauge`, or `distribution`. Use `none` as the unit when the metric has none. Each type supports only these functions:
     * - `counter`: `sum`, `per_second`, `per_minute`
     * - `gauge`: `avg`, `min`, `max`, `per_second`, `per_minute`
     * - `distribution`: `p50`, `p75`, `p90`, `p95`, `p99`, `avg`, `min`, `max`, `sum`, `count`, `per_second`, `per_minute`
     */
    aggregates?: Array<string> | null;
    transformations?: {
        [key: string]: Array<string>;
    };
    /**
     * Non-aggregate fields to group by. They identify the rows of a table and split a chart into one series per group.
     */
    columns?: Array<string> | null;
    /**
     * Display names for `fields`, in the same order. An empty string keeps the field's name.
     */
    field_aliases?: Array<string> | null;
    /**
     * Legend name for this query's series. Queries on one widget differ only by `name` and `conditions`.
     */
    name?: string;
    /**
     * Filter in [Sentry search syntax](https://docs.sentry.io/concepts/search/), such as `level:error transaction:/checkout*`. Terms are ANDed; use parentheses with `OR` for other logic. An empty string matches everything.
     */
    conditions?: string;
    /**
     * Field, aggregate, or `equation|<expr>` to sort by, with a leading `-` for descending. An empty string means no explicit sort. `issue` widgets sort only by `date`, `new`, `trends`, `freq`, or `user`, with no `-`.
     */
    orderby?: string;
    is_hidden?: boolean;
    on_demand_extraction?: DashboardWidgetQueryOnDemand;
    on_demand_extraction_disabled?: boolean;
    selected_aggregate?: number | null;
    linked_dashboards?: Array<LinkedDashboard> | null;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type DashboardWidgetQueryOnDemand = {
    extraction_state?: string;
    enabled?: boolean;
};
type DashboardWidgetValidationResponse = {
    /**
     * Warnings about the widget that don't block saving it.
     */
    warnings: {
        /**
         * One entry per widget query, in order. Null indicates no warning.
         */
        queries: Array<string | null>;
        /**
         * Widget query columns mapped to their warnings.
         */
        columns: {
            [key: string]: string;
        };
    };
};
type DetectorCountResponse = {
    active: number;
    inactive: number;
    total: number;
};
type DiscoverHomepageQuery = {
    /**
     * The saved projects filter for this query.
     */
    projects?: Array<number>;
    /**
     * The dataset you would like to query. Note: `discover` is a **deprecated** value. The allowed values are: `error-events`, `transaction-like`
     *
     * * `discover`
     * * `error-events`
     * * `transaction-like`
     */
    queryDataset?: 'discover' | 'error-events' | 'transaction-like';
    /**
     * The saved start time for this saved query.
     */
    start?: string | null;
    /**
     * The saved end time for this saved query.
     */
    end?: string | null;
    /**
     * The saved time range period for this saved query.
     */
    range?: string | null;
    /**
     * The fields, functions, or equations that can be requested for the query. At most 20 fields can be selected per request. Each field can be one of the following types:
     * - A built-in key field. See possible fields in the [properties table](/product/sentry-basics/search/searchable-properties/#properties-table), under any field that is an event property.
     * - example: `field=transaction`
     * - A tag. Tags should use the `tag[]` formatting to avoid ambiguity with any fields
     * - example: `field=tag[isEnterprise]`
     * - A function which will be in the format of `function_name(parameters,...)`. See possible functions in the [query builder documentation](/product/discover-queries/query-builder/#stacking-functions).
     * - when a function is included, Discover will group by any tags or fields
     * - example: `field=count_if(transaction.duration,greater,300)`
     * - An equation when prefixed with `equation|`. Read more about [equations here](/product/discover-queries/query-builder/query-equations/).
     * - example: `field=equation|count_if(transaction.duration,greater,300) / count() * 100`
     *
     */
    fields?: Array<string> | null;
    /**
     * How to order the query results. Must be something in the `field` list, excluding equations.
     */
    orderby?: string | null;
    /**
     * Time-bucket granularity in seconds for the saved query.
     */
    rollup?: number | null;
    /**
     * Aggregate functions to apply, each as a `[function, column, alias]` triple.
     */
    aggregations?: Array<Array<unknown>> | null;
    /**
     * Columns to group results by.
     */
    groupby?: Array<string> | null;
    /**
     * Filter conditions, each as a `[column, operator, value]` triple.
     */
    conditions?: Array<Array<unknown>> | null;
    /**
     * Maximum number of rows to return, from `0` to `1000`.
     */
    limit?: number | null;
    /**
     * Saved query schema version. `1` for the legacy shape, `2` for the current one.
     */
    version?: number | null;
    /**
     * The name of environments to filter by.
     */
    environment?: Array<string> | null;
    /**
     * Filters results by using [query syntax](/product/sentry-basics/search/).
     */
    query?: string | null;
    /**
     * Rendered column widths, in the same order as the query's fields.
     */
    widths?: Array<string> | null;
    /**
     * Aggregate functions to be plotted on the chart.
     */
    yAxis?: Array<string> | null;
    /**
     * Visualization type for saved query chart. Allowed values are:
     * - default
     * - previous
     * - top5
     * - daily
     * - dailytop5
     * - bar
     *
     */
    display?: string | null;
    /**
     * Number of top events' timeseries to be visualized.
     */
    topEvents?: number | null;
    /**
     * Resolution of the time series.
     */
    interval?: string | null;
};
type DiscoverSavedQueryModel = {
    /**
     * Names of the environments the query filters by
     */
    environment?: Array<string>;
    /**
     * Search query that filters the results
     */
    query?: string;
    /**
     * Fields, functions or equations the query requests
     */
    fields?: Array<string>;
    /**
     * Rendered column widths, in the same order as the query's fields
     */
    widths?: Array<string>;
    /**
     * Filter conditions, each as a [column, operator, value] triple
     */
    conditions?: Array<string>;
    /**
     * Aggregate functions to apply, each as a [function, column, alias] triple
     */
    aggregations?: Array<string>;
    /**
     * Saved relative time range, such as 14d
     */
    range?: string;
    /**
     * Saved start time (ISO 8601)
     */
    start?: string;
    /**
     * Saved end time (ISO 8601)
     */
    end?: string;
    /**
     * How the query results are ordered
     */
    orderby?: string;
    /**
     * Maximum number of rows to return
     */
    limit?: string;
    /**
     * Aggregate functions plotted on the chart
     */
    yAxis?: Array<string>;
    /**
     * Chart type for the saved query, such as default, top5, daily or bar
     */
    display?: string;
    /**
     * Number of top events' time series to show
     */
    topEvents?: number;
    /**
     * Resolution of the time series
     */
    interval?: string;
    /**
     * Explore query this saved query was migrated to. Null when there's none
     */
    exploreQuery?: {
        /**
         * Names of the environments the query filters by
         */
        environment?: Array<string>;
        /**
         * Queries shown in Explore
         */
        query?: Array<{
            /**
             * Fields shown in the samples table
             */
            fields?: Array<string> | null;
            /**
             * Field the samples are sorted by
             */
            orderby?: string | null;
            /**
             * Fields the aggregates are grouped by
             */
            groupby?: Array<string> | null;
            /**
             * Search query that filters the results
             */
            query?: string | null;
            /**
             * Charts shown for the query
             */
            visualize?: Array<{
                /**
                 * Chart type used to plot the aggregates
                 */
                chartType?: number;
                /**
                 * Transformations applied to the plotted series
                 */
                transformations?: Array<string>;
                /**
                 * Aggregates to plot
                 */
                yAxes: Array<string>;
            }> | null;
            /**
             * Aggregates and group-by fields shown in aggregate mode
             */
            aggregateField?: Array<{
                /**
                 * Chart type used to plot the aggregates
                 */
                chartType?: number;
                /**
                 * Aggregates to plot
                 */
                yAxes?: Array<string>;
                /**
                 * Field to group the aggregates by
                 */
                groupBy?: string;
                /**
                 * Transformations applied to the plotted series
                 */
                transformations?: Array<string>;
            }> | null;
            /**
             * Field the aggregate results are sorted by
             */
            aggregateOrderby?: string | null;
            /**
             * Metric the query reads, for metric queries
             */
            metric?: {
                /**
                 * Unit of the metric. Null when it has none
                 */
                unit?: string | null;
                /**
                 * Name of the metric
                 */
                name: string;
                /**
                 * Type of the metric
                 */
                type: 'counter' | 'gauge' | 'distribution' | 'histogram';
            } | null;
            /**
             * Whether the search query ignores letter case
             */
            caseInsensitive?: boolean;
            /**
             * Whether the query shows samples or aggregates
             */
            mode: 'samples' | 'aggregate';
        }>;
        /**
         * Relative time range of the query, such as 14d
         */
        statsPeriod?: string;
        /**
         * Start of the absolute time range (ISO 8601)
         */
        start?: string;
        /**
         * End of the absolute time range (ISO 8601)
         */
        end?: string;
        /**
         * Resolution of the time series
         */
        interval?: string;
        /**
         * ID of the Explore query
         */
        id: string;
        /**
         * Name of the Explore query
         */
        name: string;
        /**
         * IDs of the projects the query covers
         */
        projects: Array<number>;
        /**
         * Dataset the query reads
         */
        dataset: 'spans' | 'logs' | 'segment_spans' | 'metrics' | 'replays' | 'ai_conversations';
        /**
         * Whether the query's time range is outside the retention period
         */
        expired: boolean;
        /**
         * Whether Sentry provides the query
         */
        isPrebuilt: boolean;
        /**
         * Parts of the Discover query dropped by the migration. Null when none were
         */
        changedReason: {
            /**
             * Sort orders dropped when the query was migrated. Null when none were
             */
            orderby: Array<{
                [key: string]: string;
            }> | null;
            /**
             * Equations dropped when the query was migrated. Null when none were
             */
            equations: Array<{
                [key: string]: string | Array<string>;
            }> | null;
            /**
             * Columns dropped when the query was migrated
             */
            columns: Array<string>;
        } | null;
    } | null;
    /**
     * When the requesting user last viewed the query (ISO 8601)
     */
    lastVisited?: string | null;
    /**
     * Whether the requesting user starred the query
     */
    starred?: boolean;
    /**
     * Position of the query in the requesting user's starred list. Null when it isn't starred
     */
    position?: number | null;
    /**
     * ID of the saved query
     */
    id: string;
    /**
     * Name of the saved query
     */
    name: string;
    /**
     * IDs of the projects the query filters by. [-1] means all projects
     */
    projects: Array<number>;
    /**
     * Schema version of the saved query: 1 for the legacy shape, 2 for the current one
     */
    version: number;
    /**
     * Dataset the query runs on, such as error-events or transaction-like
     */
    queryDataset: string;
    /**
     * How the dataset was chosen: unknown, inferred, user or forced
     */
    datasetSource: string;
    /**
     * Whether the saved time range is outside data retention
     */
    expired: boolean;
    /**
     * When the saved query was created (ISO 8601)
     */
    dateCreated: string;
    /**
     * When the saved query was last updated (ISO 8601)
     */
    dateUpdated: string;
    /**
     * User who created the saved query
     */
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
};
type ExploreSavedQuery = {
    /**
     * The user-defined saved query name.
     */
    name: string;
    /**
     * The Explore query definitions to save.
     */
    query: Array<Query>;
    /**
     * The saved projects filter for this query.
     */
    projects?: Array<number>;
    /**
     * The dataset you would like to query. Supported values: `spans`, `logs`, `metrics`, `replays`, `ai_conversations`.
     *
     * * `spans`
     * * `logs`
     * * `segment_spans`
     * * `metrics`
     * * `replays`
     * * `ai_conversations`
     */
    dataset?: 'spans' | 'logs' | 'segment_spans' | 'metrics' | 'replays' | 'ai_conversations';
    /**
     * The saved start time for this saved query.
     */
    start?: string | null;
    /**
     * The saved end time for this saved query.
     */
    end?: string | null;
    /**
     * The saved time range period for this saved query.
     */
    statsPeriod?: string | null;
    /**
     * The name of environments to filter by.
     */
    environment?: Array<string> | null;
    /**
     * Resolution of the time series.
     */
    interval?: string | null;
    /**
     * Optional cross-event queries across event types. Max 2 entries.
     */
    crossEvents?: Array<CrossEvent> | null;
    /**
     * Agent names to filter conversations by.
     */
    agent?: Array<string> | null;
    /**
     * Whether to only show conversations with errors.
     */
    errorsOnly?: boolean | null;
    /**
     * The query priority. Supported values: `normal`, `faster`.
     *
     * * `normal`
     * * `faster`
     */
    queryPriority?: 'normal' | 'faster' | null;
};
type ExploreSavedQueryModel = {
    /**
     * Saved environment filter
     */
    environment?: Array<string>;
    /**
     * Searches, fields and charts saved in the query
     */
    query?: Array<{
        /**
         * Fields shown in the samples table
         */
        fields?: Array<string> | null;
        /**
         * Field the samples are sorted by
         */
        orderby?: string | null;
        /**
         * Fields the aggregates are grouped by
         */
        groupby?: Array<string> | null;
        /**
         * Search query that filters the results
         */
        query?: string | null;
        /**
         * Charts shown for the query
         */
        visualize?: Array<{
            /**
             * Chart type used to plot the aggregates
             */
            chartType?: number;
            /**
             * Transformations applied to the plotted series
             */
            transformations?: Array<string>;
            /**
             * Aggregates to plot
             */
            yAxes: Array<string>;
        }> | null;
        /**
         * Aggregates and group-by fields shown in aggregate mode
         */
        aggregateField?: Array<{
            /**
             * Chart type used to plot the aggregates
             */
            chartType?: number;
            /**
             * Aggregates to plot
             */
            yAxes?: Array<string>;
            /**
             * Field to group the aggregates by
             */
            groupBy?: string;
            /**
             * Transformations applied to the plotted series
             */
            transformations?: Array<string>;
        }> | null;
        /**
         * Field the aggregate results are sorted by
         */
        aggregateOrderby?: string | null;
        /**
         * Metric the query reads, for metric queries
         */
        metric?: {
            /**
             * Unit of the metric. Null when it has none
             */
            unit?: string | null;
            /**
             * Name of the metric
             */
            name: string;
            /**
             * Type of the metric
             */
            type: 'counter' | 'gauge' | 'distribution' | 'histogram';
        } | null;
        /**
         * Whether the search query ignores letter case
         */
        caseInsensitive?: boolean;
        /**
         * Whether the query shows samples or aggregates
         */
        mode: 'samples' | 'aggregate';
    }>;
    /**
     * Saved relative time range, such as `24h`
     */
    statsPeriod?: string;
    /**
     * Saved absolute start time (ISO 8601)
     */
    start?: string;
    /**
     * Saved absolute end time (ISO 8601)
     */
    end?: string;
    /**
     * Saved resolution of the time series
     */
    interval?: string;
    /**
     * Saved queries across other event types
     */
    crossEvents?: Array<{
        /**
         * Metric the cross-event query reads, for metric queries
         */
        metric?: {
            /**
             * Unit of the metric. Null when it has none
             */
            unit?: string | null;
            /**
             * Name of the metric
             */
            name: string;
            /**
             * Type of the metric
             */
            type: 'counter' | 'gauge' | 'distribution' | 'histogram';
        } | null;
        /**
         * Search query of the cross-event query
         */
        query: string;
        /**
         * Event type the cross-event query targets
         */
        type: 'spans' | 'logs' | 'metrics';
    }>;
    /**
     * Agent names that filter AI conversations
     */
    agent?: Array<string>;
    /**
     * Whether only AI conversations with errors are shown
     */
    errorsOnly?: boolean;
    /**
     * ID of the saved query
     */
    id: string;
    /**
     * Name of the saved query
     */
    name: string;
    /**
     * IDs of the projects the query filters by. `[-1]` means all projects
     */
    projects: Array<number>;
    /**
     * Dataset the query reads
     */
    dataset: 'spans' | 'logs' | 'segment_spans' | 'metrics' | 'replays' | 'ai_conversations';
    /**
     * Whether the saved start time is outside the data retention period
     */
    expired: boolean;
    /**
     * When the query was created (ISO 8601)
     */
    dateAdded: string;
    /**
     * When the query was last edited (ISO 8601)
     */
    dateUpdated: string;
    /**
     * When the requesting user last opened the query. Null when they haven't
     */
    lastVisited: string | null;
    /**
     * User who created the query. Null when a token created it or the user is gone
     */
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * Whether the requesting user starred the query
     */
    starred: boolean;
    /**
     * Position in the requesting user's starred list. Null when not starred
     */
    position: number | null;
    /**
     * Whether Sentry provides the query
     */
    isPrebuilt: boolean;
    /**
     * What was dropped when the query was migrated from Discover. Null when it wasn't migrated
     */
    changedReason: {
        /**
         * Sort orders dropped when the query was migrated. Null when none were
         */
        orderby: Array<{
            [key: string]: string;
        }> | null;
        /**
         * Equations dropped when the query was migrated. Null when none were
         */
        equations: Array<{
            [key: string]: string | Array<string>;
        }> | null;
        /**
         * Columns dropped when the query was migrated
         */
        columns: Array<string>;
    } | null;
    /**
     * Whether to run the query faster but at lower accuracy or a balance of accuracy and speed
     */
    queryPriority: string;
};
type ExportedDataResponse = {
    id: number;
    user: {
        id: string;
        email: string;
        username: string;
    } | null;
    dateCreated: string;
    dateFinished: string | null;
    dateExpired: string | null;
    query: {
        type: string;
        info: {
            [key: string]: unknown;
        };
    };
    status: 'EARLY' | 'VALID' | 'EXPIRED';
    checksum: string | null;
    fileName: string | null;
    export_format: string | null;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type FavoriteUpdateValidator = {
    /**
     * Whether this investigation is a favorite for the authenticated user.
     */
    shouldFavorite: boolean;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type FinalizerWrite = {
    /**
     * Writer attempt that completed this notebook revision.
     */
    writerRunId: number;
    /**
     * Content revision returned by the final notebook read.
     */
    revision: string;
    /**
     * Completed finalizer to deliver.
     *
     * * `metadata`
     * * `nextSteps`
     */
    section: 'metadata' | 'nextSteps';
    /**
     * Structured metadata or suggestions produced by this finalizer.
     */
    result: {
        [key: string]: unknown;
    };
};
type GetProjectReplay = {
    /**
     * The replay
     */
    data: {
        /**
         * Replay ID
         */
        id?: string;
        /**
         * ID of the project the replay belongs to
         */
        project_id?: string;
        /**
         * IDs of traces linked to the replay
         */
        trace_ids?: Array<string>;
        /**
         * IDs of errors linked to the replay
         */
        error_ids?: Array<string>;
        /**
         * Environment of the replay
         */
        environment?: string | null;
        /**
         * Replay tags
         */
        tags?: {
            [key: string]: Array<string>;
        } | Array<string>;
        /**
         * User metadata
         */
        user?: {
            /**
             * ID of the user
             */
            id?: string | null;
            /**
             * Username of the user
             */
            username?: string | null;
            /**
             * Email address of the user
             */
            email?: string | null;
            /**
             * IP address of the user
             */
            ip?: string | null;
            /**
             * Name to display for the user: the username, email, ID or IP address, whichever is set first
             */
            display_name?: string | null;
            /**
             * Geographic location of the user
             */
            geo?: {
                /**
                 * City of the user
                 */
                city?: string | null;
                /**
                 * Country code of the user
                 */
                country_code?: string | null;
                /**
                 * Region of the user
                 */
                region?: string | null;
                /**
                 * Subdivision of the user's country, such as a state or province
                 */
                subdivision?: string | null;
            };
        };
        /**
         * SDK metadata
         */
        sdk?: {
            /**
             * Name of the SDK that recorded the replay
             */
            name?: string | null;
            /**
             * Version of the SDK that recorded the replay
             */
            version?: string | null;
        };
        /**
         * Operating system metadata
         */
        os?: {
            /**
             * Name of the operating system
             */
            name?: string | null;
            /**
             * Version of the operating system
             */
            version?: string | null;
        };
        /**
         * Browser metadata
         */
        browser?: {
            /**
             * Name of the browser
             */
            name?: string | null;
            /**
             * Version of the browser
             */
            version?: string | null;
        };
        /**
         * Device metadata
         */
        device?: {
            /**
             * Name of the device
             */
            name?: string | null;
            /**
             * Brand of the device
             */
            brand?: string | null;
            /**
             * Model of the device
             */
            model?: string | null;
            /**
             * Family of the device
             */
            family?: string | null;
        };
        /**
         * Over-the-air update metadata
         */
        ota_updates?: {
            /**
             * Channel of the over-the-air update
             */
            channel?: string | null;
            /**
             * Runtime version of the over-the-air update
             */
            runtime_version?: string | null;
            /**
             * ID of the over-the-air update
             */
            update_id?: string | null;
        };
        /**
         * Whether the replay is archived
         */
        is_archived?: boolean | null;
        /**
         * URLs visited during the replay
         */
        urls?: Array<string> | null;
        /**
         * Names of the replay's segments
         */
        segment_names?: Array<string> | null;
        /**
         * Clicks recorded during the replay, one object per click
         */
        clicks?: Array<{
            /**
             * Alt text of the clicked element
             */
            'click.alt': string | null;
            /**
             * ARIA label of the clicked element
             */
            'click.label': string | null;
            /**
             * CSS classes of the clicked element
             */
            'click.classes': Array<string> | null;
            /**
             * Name of the frontend component that was clicked
             */
            'click.component_name': string | null;
            /**
             * ID of the clicked element
             */
            'click.id': string | null;
            /**
             * Role of the clicked element
             */
            'click.role': string | null;
            /**
             * HTML tag of the clicked element
             */
            'click.tag': string | null;
            /**
             * Test ID of the clicked element
             */
            'click.testid': string | null;
            /**
             * Text of the clicked element
             */
            'click.text': string | null;
            /**
             * Title of the clicked element
             */
            'click.title': string | null;
        }>;
        /**
         * Number of dead clicks
         */
        count_dead_clicks?: number | null;
        /**
         * Number of rage clicks
         */
        count_rage_clicks?: number | null;
        /**
         * Number of errors linked to the replay
         */
        count_errors?: number | null;
        /**
         * Replay duration in seconds
         */
        duration?: number | null;
        /**
         * When the replay finished (ISO 8601)
         */
        finished_at?: string | null;
        /**
         * When the replay started (ISO 8601)
         */
        started_at?: string | null;
        /**
         * Replay activity score
         */
        activity?: number | null;
        /**
         * Number of URLs visited during the replay
         */
        count_urls?: number | null;
        /**
         * Recording mode of the replay, such as session or buffer
         */
        replay_type?: string;
        /**
         * Number of recording segments
         */
        count_segments?: number | null;
        /**
         * Platform of the replay
         */
        platform?: string | null;
        /**
         * Releases associated with the replay
         */
        releases?: Array<string>;
        /**
         * Distribution of the replay
         */
        dist?: string | null;
        /**
         * Number of warning events linked to the replay
         */
        count_warnings?: number | null;
        /**
         * Number of info events linked to the replay
         */
        count_infos?: number | null;
        /**
         * Whether the requesting user has viewed the replay
         */
        has_viewed?: boolean;
    };
};
type GetReplayVideo = Blob | File;
type GroupImpactAssessmentResponse = {
    runId: string;
};
type IncidentGroupOpenPeriod = {
    incidentId: string | null;
    incidentIdentifier: string | null;
    groupId: string;
    openPeriodId: string;
};
type InvestigationActionRequestApplyResponse = {
    /**
     * A step Seer suggests. `primary` marks the recommended next step after a run, and `anchor`
     * puts a request under a block or hypothesis. `action` is Seer's payload, or null when it's
     * only advice. `canApply` says whether this viewer can apply it now, and `cannotApplyReason`
     * says why not. What's in `appliedDetails` depends on the action kind, and `appliedBy` is null
     * when Sentry applied it automatically. `followUp` is what Seer did with the re-check or re-run
     * Sentry sent for this request.
     */
    actionRequest: {
        /**
         * The action request ID
         */
        id: string;
        /**
         * The agent's key for the request
         */
        key: string;
        /**
         * The report revision that suggested it
         */
        reportRevision: number;
        /**
         * Whether it's the recommended next step
         */
        primary: boolean;
        /**
         * The block or hypothesis the request is under, if any
         */
        anchor: {
            /**
             * block or hypothesis
             */
            type: string;
            /**
             * The agent's ID for the block or hypothesis
             */
            id: string;
            /**
             * The ID of the block the request is under, if it still exists
             */
            blockId: string | null;
        } | null;
        /**
         * A short title for the step
         */
        title: string;
        /**
         * Why the agent suggests it
         */
        rationale: string;
        /**
         * What the step would change, if the agent said
         */
        impact: string | null;
        /**
         * suggested, applied, failed, superseded, or withdrawn
         */
        state: string;
        /**
         * Why the request is in its state, if there's a reason
         */
        reason: string | null;
        /**
         * The agent's action payload, or null when the request is only advice
         */
        action: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        } | null;
        /**
         * Whether the requesting user can apply it now
         */
        canApply: boolean;
        /**
         * Why the requesting user can't apply it, if they can't
         */
        cannotApplyReason: 'investigation_archived' | 'not_suggested' | 'unsupported_action' | 'no_access' | 'not_target_detector' | 'detector_not_found' | 'permission_denied' | 'dynamic_detector' | null;
        /**
         * The user who applied it. Null when Sentry applied it
         */
        appliedBy: {
            /**
             * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
             */
            identities?: Array<{
                /**
                 * SSO identity ID
                 */
                id: string;
                /**
                 * User's identifier at the auth provider
                 */
                name: string;
                /**
                 * Organization the auth provider belongs to
                 */
                organization: {
                    /**
                     * Organization slug
                     */
                    slug: string;
                    /**
                     * Organization name
                     */
                    name: string;
                };
                /**
                 * Auth provider of the identity
                 */
                provider: {
                    /**
                     * Auth provider key, such as google or saml2
                     */
                    id: string;
                    /**
                     * Display name of the auth provider
                     */
                    name: string;
                };
                /**
                 * When the identity was last verified by signing in through the auth provider
                 */
                dateVerified: string;
                /**
                 * When the identity was last synced from the auth provider
                 */
                dateSynced: string;
            }>;
            /**
             * User avatar
             */
            avatar?: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Two-factor authenticators of the user, without backup methods such as recovery codes
             */
            authenticators?: Array<{
                /**
                 * Authenticator ID
                 */
                id: string;
                /**
                 * Authenticator type, such as totp, sms, u2f or recovery
                 */
                type: string;
                /**
                 * Display name of the authenticator type
                 */
                name: string;
                /**
                 * When the authenticator was added
                 */
                dateCreated: string;
                /**
                 * When the authenticator was last used, or null
                 */
                dateUsed: string | null;
            }>;
            /**
             * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
             */
            canReset2fa?: boolean;
            /**
             * User ID
             */
            id: string;
            /**
             * Display name: the user's name, or their email or username if no name is set
             */
            name: string;
            /**
             * Username
             */
            username: string;
            /**
             * Primary email address
             */
            email: string;
            /**
             * Gravatar URL for the primary email address
             */
            avatarUrl: string;
            /**
             * Whether the account is active
             */
            isActive: boolean;
            /**
             * Whether the account is suspended. Suspended users can't sign in
             */
            isSuspended: boolean;
            /**
             * Whether the user has a password set
             */
            hasPasswordAuth: boolean;
            /**
             * Whether the account is managed, which stops the user from changing their username, password and similar details
             */
            isManaged: boolean;
            /**
             * When the account was created
             */
            dateJoined: string;
            /**
             * When the user last signed in, or null
             */
            lastLogin: string | null;
            /**
             * Whether the user has two-factor authentication enabled
             */
            has2fa: boolean;
            /**
             * When the user was last active, or null
             */
            lastActive: string | null;
            /**
             * Whether the user is a superuser
             */
            isSuperuser: boolean;
            /**
             * Whether the user has staff status
             */
            isStaff: boolean;
            /**
             * Deprecated. Always an empty object
             */
            experiments: {
                [key: string]: string;
            };
            /**
             * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
             */
            emails: Array<{
                /**
                 * Email ID
                 */
                id: string;
                /**
                 * Email address
                 */
                email: string;
                /**
                 * Whether the email address is verified
                 */
                is_verified: boolean;
            }>;
        } | null;
        /**
         * What applying it changed. The fields depend on the action
         */
        appliedDetails: {
            /**
             * The ID of the monitor that was changed
             */
            detectorId: string;
            /**
             * The name of the monitor that was changed
             */
            detectorName: string;
            /**
             * The monitor settings that were changed
             */
            fields: Array<string>;
        } | {
            /**
             * The telemetry provider that was connected
             */
            provider: 'datadog' | 'gcp' | 'grafana';
        } | null;
        /**
         * When it was applied
         */
        dateApplied: string | null;
        /**
         * What went wrong, if applying it failed
         */
        error: {
            /**
             * The error code
             */
            code: 'already_applied' | 'withdrawn' | 'stale' | 'validation_failed' | 'action_changed' | 'not_stale' | 'not_retryable';
            /**
             * The current values of the settings the action would change
             */
            current?: {
                [key: string]: number | number | string | null;
            };
            /**
             * Messages that explain the error
             */
            messages?: Array<string>;
        } | null;
        /**
         * The re-check or re-run Sentry sent the agent, if any
         */
        followUp: {
            /**
             * Where the follow-up is
             */
            status: 'accepted' | 'dispatched' | 'acknowledged' | 'failed';
            /**
             * Why the agent turned down or dropped the follow-up, if it did
             */
            reason: 'workflow_version_conflict' | 'idempotency_conflict' | 'invalid_command_target' | 'action_requests_report_changed' | 'run_cancelled' | 'run_failed' | 'provider_not_connected' | 'provider_already_used' | null;
            /**
             * What the agent did with a re-run. Null for a re-check
             */
            rerun: 'started' | 'held' | 'skipped' | null;
            /**
             * Whether the requesting user can send it again
             */
            retryable: boolean;
        } | null;
        /**
         * When the agent suggested it
         */
        dateCreated: string;
    };
};
type InvestigationActionRequestRecheckResponse = {
    /**
     * A step Seer suggests. `primary` marks the recommended next step after a run, and `anchor`
     * puts a request under a block or hypothesis. `action` is Seer's payload, or null when it's
     * only advice. `canApply` says whether this viewer can apply it now, and `cannotApplyReason`
     * says why not. What's in `appliedDetails` depends on the action kind, and `appliedBy` is null
     * when Sentry applied it automatically. `followUp` is what Seer did with the re-check or re-run
     * Sentry sent for this request.
     */
    actionRequest: {
        /**
         * The action request ID
         */
        id: string;
        /**
         * The agent's key for the request
         */
        key: string;
        /**
         * The report revision that suggested it
         */
        reportRevision: number;
        /**
         * Whether it's the recommended next step
         */
        primary: boolean;
        /**
         * The block or hypothesis the request is under, if any
         */
        anchor: {
            /**
             * block or hypothesis
             */
            type: string;
            /**
             * The agent's ID for the block or hypothesis
             */
            id: string;
            /**
             * The ID of the block the request is under, if it still exists
             */
            blockId: string | null;
        } | null;
        /**
         * A short title for the step
         */
        title: string;
        /**
         * Why the agent suggests it
         */
        rationale: string;
        /**
         * What the step would change, if the agent said
         */
        impact: string | null;
        /**
         * suggested, applied, failed, superseded, or withdrawn
         */
        state: string;
        /**
         * Why the request is in its state, if there's a reason
         */
        reason: string | null;
        /**
         * The agent's action payload, or null when the request is only advice
         */
        action: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        } | null;
        /**
         * Whether the requesting user can apply it now
         */
        canApply: boolean;
        /**
         * Why the requesting user can't apply it, if they can't
         */
        cannotApplyReason: 'investigation_archived' | 'not_suggested' | 'unsupported_action' | 'no_access' | 'not_target_detector' | 'detector_not_found' | 'permission_denied' | 'dynamic_detector' | null;
        /**
         * The user who applied it. Null when Sentry applied it
         */
        appliedBy: {
            /**
             * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
             */
            identities?: Array<{
                /**
                 * SSO identity ID
                 */
                id: string;
                /**
                 * User's identifier at the auth provider
                 */
                name: string;
                /**
                 * Organization the auth provider belongs to
                 */
                organization: {
                    /**
                     * Organization slug
                     */
                    slug: string;
                    /**
                     * Organization name
                     */
                    name: string;
                };
                /**
                 * Auth provider of the identity
                 */
                provider: {
                    /**
                     * Auth provider key, such as google or saml2
                     */
                    id: string;
                    /**
                     * Display name of the auth provider
                     */
                    name: string;
                };
                /**
                 * When the identity was last verified by signing in through the auth provider
                 */
                dateVerified: string;
                /**
                 * When the identity was last synced from the auth provider
                 */
                dateSynced: string;
            }>;
            /**
             * User avatar
             */
            avatar?: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Two-factor authenticators of the user, without backup methods such as recovery codes
             */
            authenticators?: Array<{
                /**
                 * Authenticator ID
                 */
                id: string;
                /**
                 * Authenticator type, such as totp, sms, u2f or recovery
                 */
                type: string;
                /**
                 * Display name of the authenticator type
                 */
                name: string;
                /**
                 * When the authenticator was added
                 */
                dateCreated: string;
                /**
                 * When the authenticator was last used, or null
                 */
                dateUsed: string | null;
            }>;
            /**
             * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
             */
            canReset2fa?: boolean;
            /**
             * User ID
             */
            id: string;
            /**
             * Display name: the user's name, or their email or username if no name is set
             */
            name: string;
            /**
             * Username
             */
            username: string;
            /**
             * Primary email address
             */
            email: string;
            /**
             * Gravatar URL for the primary email address
             */
            avatarUrl: string;
            /**
             * Whether the account is active
             */
            isActive: boolean;
            /**
             * Whether the account is suspended. Suspended users can't sign in
             */
            isSuspended: boolean;
            /**
             * Whether the user has a password set
             */
            hasPasswordAuth: boolean;
            /**
             * Whether the account is managed, which stops the user from changing their username, password and similar details
             */
            isManaged: boolean;
            /**
             * When the account was created
             */
            dateJoined: string;
            /**
             * When the user last signed in, or null
             */
            lastLogin: string | null;
            /**
             * Whether the user has two-factor authentication enabled
             */
            has2fa: boolean;
            /**
             * When the user was last active, or null
             */
            lastActive: string | null;
            /**
             * Whether the user is a superuser
             */
            isSuperuser: boolean;
            /**
             * Whether the user has staff status
             */
            isStaff: boolean;
            /**
             * Deprecated. Always an empty object
             */
            experiments: {
                [key: string]: string;
            };
            /**
             * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
             */
            emails: Array<{
                /**
                 * Email ID
                 */
                id: string;
                /**
                 * Email address
                 */
                email: string;
                /**
                 * Whether the email address is verified
                 */
                is_verified: boolean;
            }>;
        } | null;
        /**
         * What applying it changed. The fields depend on the action
         */
        appliedDetails: {
            /**
             * The ID of the monitor that was changed
             */
            detectorId: string;
            /**
             * The name of the monitor that was changed
             */
            detectorName: string;
            /**
             * The monitor settings that were changed
             */
            fields: Array<string>;
        } | {
            /**
             * The telemetry provider that was connected
             */
            provider: 'datadog' | 'gcp' | 'grafana';
        } | null;
        /**
         * When it was applied
         */
        dateApplied: string | null;
        /**
         * What went wrong, if applying it failed
         */
        error: {
            /**
             * The error code
             */
            code: 'already_applied' | 'withdrawn' | 'stale' | 'validation_failed' | 'action_changed' | 'not_stale' | 'not_retryable';
            /**
             * The current values of the settings the action would change
             */
            current?: {
                [key: string]: number | number | string | null;
            };
            /**
             * Messages that explain the error
             */
            messages?: Array<string>;
        } | null;
        /**
         * The re-check or re-run Sentry sent the agent, if any
         */
        followUp: {
            /**
             * Where the follow-up is
             */
            status: 'accepted' | 'dispatched' | 'acknowledged' | 'failed';
            /**
             * Why the agent turned down or dropped the follow-up, if it did
             */
            reason: 'workflow_version_conflict' | 'idempotency_conflict' | 'invalid_command_target' | 'action_requests_report_changed' | 'run_cancelled' | 'run_failed' | 'provider_not_connected' | 'provider_already_used' | null;
            /**
             * What the agent did with a re-run. Null for a re-check
             */
            rerun: 'started' | 'held' | 'skipped' | null;
            /**
             * Whether the requesting user can send it again
             */
            retryable: boolean;
        } | null;
        /**
         * When the agent suggested it
         */
        dateCreated: string;
    };
};
type InvestigationActionRequestRetryFollowUpResponse = {
    /**
     * A step Seer suggests. `primary` marks the recommended next step after a run, and `anchor`
     * puts a request under a block or hypothesis. `action` is Seer's payload, or null when it's
     * only advice. `canApply` says whether this viewer can apply it now, and `cannotApplyReason`
     * says why not. What's in `appliedDetails` depends on the action kind, and `appliedBy` is null
     * when Sentry applied it automatically. `followUp` is what Seer did with the re-check or re-run
     * Sentry sent for this request.
     */
    actionRequest: {
        /**
         * The action request ID
         */
        id: string;
        /**
         * The agent's key for the request
         */
        key: string;
        /**
         * The report revision that suggested it
         */
        reportRevision: number;
        /**
         * Whether it's the recommended next step
         */
        primary: boolean;
        /**
         * The block or hypothesis the request is under, if any
         */
        anchor: {
            /**
             * block or hypothesis
             */
            type: string;
            /**
             * The agent's ID for the block or hypothesis
             */
            id: string;
            /**
             * The ID of the block the request is under, if it still exists
             */
            blockId: string | null;
        } | null;
        /**
         * A short title for the step
         */
        title: string;
        /**
         * Why the agent suggests it
         */
        rationale: string;
        /**
         * What the step would change, if the agent said
         */
        impact: string | null;
        /**
         * suggested, applied, failed, superseded, or withdrawn
         */
        state: string;
        /**
         * Why the request is in its state, if there's a reason
         */
        reason: string | null;
        /**
         * The agent's action payload, or null when the request is only advice
         */
        action: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        } | null;
        /**
         * Whether the requesting user can apply it now
         */
        canApply: boolean;
        /**
         * Why the requesting user can't apply it, if they can't
         */
        cannotApplyReason: 'investigation_archived' | 'not_suggested' | 'unsupported_action' | 'no_access' | 'not_target_detector' | 'detector_not_found' | 'permission_denied' | 'dynamic_detector' | null;
        /**
         * The user who applied it. Null when Sentry applied it
         */
        appliedBy: {
            /**
             * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
             */
            identities?: Array<{
                /**
                 * SSO identity ID
                 */
                id: string;
                /**
                 * User's identifier at the auth provider
                 */
                name: string;
                /**
                 * Organization the auth provider belongs to
                 */
                organization: {
                    /**
                     * Organization slug
                     */
                    slug: string;
                    /**
                     * Organization name
                     */
                    name: string;
                };
                /**
                 * Auth provider of the identity
                 */
                provider: {
                    /**
                     * Auth provider key, such as google or saml2
                     */
                    id: string;
                    /**
                     * Display name of the auth provider
                     */
                    name: string;
                };
                /**
                 * When the identity was last verified by signing in through the auth provider
                 */
                dateVerified: string;
                /**
                 * When the identity was last synced from the auth provider
                 */
                dateSynced: string;
            }>;
            /**
             * User avatar
             */
            avatar?: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Two-factor authenticators of the user, without backup methods such as recovery codes
             */
            authenticators?: Array<{
                /**
                 * Authenticator ID
                 */
                id: string;
                /**
                 * Authenticator type, such as totp, sms, u2f or recovery
                 */
                type: string;
                /**
                 * Display name of the authenticator type
                 */
                name: string;
                /**
                 * When the authenticator was added
                 */
                dateCreated: string;
                /**
                 * When the authenticator was last used, or null
                 */
                dateUsed: string | null;
            }>;
            /**
             * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
             */
            canReset2fa?: boolean;
            /**
             * User ID
             */
            id: string;
            /**
             * Display name: the user's name, or their email or username if no name is set
             */
            name: string;
            /**
             * Username
             */
            username: string;
            /**
             * Primary email address
             */
            email: string;
            /**
             * Gravatar URL for the primary email address
             */
            avatarUrl: string;
            /**
             * Whether the account is active
             */
            isActive: boolean;
            /**
             * Whether the account is suspended. Suspended users can't sign in
             */
            isSuspended: boolean;
            /**
             * Whether the user has a password set
             */
            hasPasswordAuth: boolean;
            /**
             * Whether the account is managed, which stops the user from changing their username, password and similar details
             */
            isManaged: boolean;
            /**
             * When the account was created
             */
            dateJoined: string;
            /**
             * When the user last signed in, or null
             */
            lastLogin: string | null;
            /**
             * Whether the user has two-factor authentication enabled
             */
            has2fa: boolean;
            /**
             * When the user was last active, or null
             */
            lastActive: string | null;
            /**
             * Whether the user is a superuser
             */
            isSuperuser: boolean;
            /**
             * Whether the user has staff status
             */
            isStaff: boolean;
            /**
             * Deprecated. Always an empty object
             */
            experiments: {
                [key: string]: string;
            };
            /**
             * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
             */
            emails: Array<{
                /**
                 * Email ID
                 */
                id: string;
                /**
                 * Email address
                 */
                email: string;
                /**
                 * Whether the email address is verified
                 */
                is_verified: boolean;
            }>;
        } | null;
        /**
         * What applying it changed. The fields depend on the action
         */
        appliedDetails: {
            /**
             * The ID of the monitor that was changed
             */
            detectorId: string;
            /**
             * The name of the monitor that was changed
             */
            detectorName: string;
            /**
             * The monitor settings that were changed
             */
            fields: Array<string>;
        } | {
            /**
             * The telemetry provider that was connected
             */
            provider: 'datadog' | 'gcp' | 'grafana';
        } | null;
        /**
         * When it was applied
         */
        dateApplied: string | null;
        /**
         * What went wrong, if applying it failed
         */
        error: {
            /**
             * The error code
             */
            code: 'already_applied' | 'withdrawn' | 'stale' | 'validation_failed' | 'action_changed' | 'not_stale' | 'not_retryable';
            /**
             * The current values of the settings the action would change
             */
            current?: {
                [key: string]: number | number | string | null;
            };
            /**
             * Messages that explain the error
             */
            messages?: Array<string>;
        } | null;
        /**
         * The re-check or re-run Sentry sent the agent, if any
         */
        followUp: {
            /**
             * Where the follow-up is
             */
            status: 'accepted' | 'dispatched' | 'acknowledged' | 'failed';
            /**
             * Why the agent turned down or dropped the follow-up, if it did
             */
            reason: 'workflow_version_conflict' | 'idempotency_conflict' | 'invalid_command_target' | 'action_requests_report_changed' | 'run_cancelled' | 'run_failed' | 'provider_not_connected' | 'provider_already_used' | null;
            /**
             * What the agent did with a re-run. Null for a re-check
             */
            rerun: 'started' | 'held' | 'skipped' | null;
            /**
             * Whether the requesting user can send it again
             */
            retryable: boolean;
        } | null;
        /**
         * When the agent suggested it
         */
        dateCreated: string;
    };
};
type InvestigationCandidatesResponse = {
    items: Array<{
        workflowInvestigationId?: string;
        status: string;
        investigationId?: string;
        orchestration?: {
            /**
             * The phase the agent's run is in
             */
            phase: string;
            /**
             * The status of the agent's run
             */
            status: string;
            /**
             * When the run last reported progress
             */
            heartbeatAt: string | null;
            /**
             * How many times the run has changed the notebook's report
             */
            notebookRevision: number;
        };
    }>;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type InvestigationCandidatesValidator = {
    /**
     * Metric open-period sources to resolve, in input order. Between 1 and 100 sources.
     */
    sources: Array<{
        [key: string]: unknown;
    }>;
};
type InvestigationCommand = ProvideInputCommandValidator | AddHypothesisCommandValidator | SetHypothesisDispositionCommandValidator | SteerCommandValidator | RetryCommandValidator | CancelCommandValidator;
/**
 * Command acceptance, not completion. Projection is the current Seer workflow state; runId may be null before dispatch.
 */
type InvestigationCommandResponse = {
    runId: string | null;
    requestId: string;
    accepted: boolean;
    duplicate: boolean;
    workflowVersion: number;
    commandStatus: string;
    commandError: {
        [key: string]: unknown;
    } | null;
    projection: {
        [key: string]: unknown;
    };
};
type InvestigationCommentCountsResponse = {
    [key: string]: number;
};
/**
 * Comment with author details, or a null author when unavailable. blockId is null for
 * investigation-level comments. Dates are ISO-8601 timestamps.
 */
type InvestigationCommentResponse = {
    id: string;
    blockId: string | null;
    author: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    body: string;
    mentions: Array<{
        id: number;
        actor_type: 'User' | 'Team';
        slug: string | null;
    }>;
    dateCreated: string;
    dateUpdated: string;
};
type InvestigationDetailsResponse = {
    /**
     * The notebook ID
     */
    id: string;
    /**
     * The notebook title
     */
    title: string;
    /**
     * A one-line summary of the notebook, if one was generated
     */
    summary: string | null;
    /**
     * A longer summary of the notebook, if one was generated
     */
    summaryDescription: string | null;
    /**
     * active or archived. Archived notebooks are read-only
     */
    status: string;
    /**
     * What the notebook is about: manual, or a source type
     */
    sourceType: string;
    /**
     * The ID of the user who created the notebook, if a user did
     */
    createdBy: string | null;
    /**
     * The user or service account that created the notebook
     */
    creator: {
        /**
         * Whether a user or a service account created the notebook
         */
        type: 'user' | 'service_account' | 'system' | 'integration' | 'agent' | 'unknown';
        /**
         * The ID of the user or service account that created the notebook
         */
        id: string;
    } | null;
    /**
     * When the notebook was created
     */
    dateCreated: string;
    /**
     * When the notebook last changed
     */
    dateUpdated: string;
    /**
     * The notebook's concurrency token. Send it as notebookVersion with a change
     */
    version: number;
    /**
     * The number of blocks the notebook has
     */
    blockCount: number;
    /**
     * Whether the requesting user favorited the notebook
     */
    isFavorited: boolean;
    /**
     * Status of the latest bound workflow run
     */
    workflowStatus?: string;
    /**
     * The agent's run for the notebook, if it has one
     */
    orchestration: {
        /**
         * The phase the agent's run is in
         */
        phase: string;
        /**
         * The status of the agent's run
         */
        status: string;
        /**
         * When the run last reported progress
         */
        heartbeatAt: string | null;
        /**
         * How many times the run has changed the notebook's report
         */
        notebookRevision: number;
    } | null;
    /**
     * Revision of the ordered block contents
     */
    contentRevision: string;
    /**
     * The template the notebook started from, if any
     */
    template: {
        /**
         * The key of the template the notebook started from, if any
         */
        key: string | null;
        /**
         * The version of that template, if any
         */
        version: number | null;
    } | null;
    /**
     * What the notebook is about
     */
    source: {
        /**
         * Explore query for the signal that started this investigation
         */
        highlightQuery?: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        };
        /**
         * What Sentry knew about the source when the notebook started. Only on source-backed notebooks
         */
        snapshot?: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        };
        /**
         * The source type: manual, or the type of what the notebook is about
         */
        type: string;
        /**
         * The identifying fields of the source, such as an issue ID. Empty for a manual notebook
         */
        ref: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        };
        /**
         * The notebook's revision for its source. A new revision starts once the previous one is archived. Null for a manual notebook
         */
        revision: number | null;
    };
    /**
     * Saved filters, stored with their original keys
     */
    filters: {
        [key: string]: {
            [key: string]: unknown;
        } | null | Array<unknown> | string | number | boolean;
    };
    /**
     * The IDs of the projects the notebook covers
     */
    projectIds: Array<number>;
    /**
     * The notebook's parameters, in order
     */
    parameters: Array<{
        /**
         * The parameter ID
         */
        id: string;
        /**
         * The key blocks use to refer to the parameter
         */
        key: string;
        /**
         * The parameter's display name
         */
        label: string;
        /**
         * What the parameter is for
         */
        description: string;
        /**
         * The type of value the parameter takes
         */
        type: string;
        /**
         * Whether the parameter needs a value
         */
        required: boolean;
        /**
         * Limits on the parameter's value, by type
         */
        constraints: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        };
        /**
         * The value used when none is saved
         */
        defaultValue: {
            [key: string]: unknown;
        } | null | Array<unknown> | string | number | boolean;
        /**
         * The saved value, or null
         */
        savedValue: {
            [key: string]: unknown;
        } | null | Array<unknown> | string | number | boolean;
        /**
         * Who defined the parameter
         */
        source: string;
        /**
         * The parameter's position in the notebook
         */
        position: number;
        /**
         * The parameter's concurrency token
         */
        version: number;
    }>;
    /**
     * The notebook's blocks, in order
     */
    blocks: Array<{
        /**
         * The block ID
         */
        id: string;
        /**
         * The block's position in the notebook, starting at 0
         */
        position: number;
        /**
         * text for Markdown, query for a data query, or embed for a Code Mode widget
         */
        kind: string;
        /**
         * The block title. May be empty
         */
        title: string;
        /**
         * The block's content: Markdown for text, the query for query
         */
        content: string;
        /**
         * The saved Code Mode widget name and body
         */
        embed: {
            [key: string]: unknown;
        } | null | Array<unknown> | string | number | boolean;
        /**
         * The executed query or source reference
         */
        embedSource: string | null;
        /**
         * The finding and source for this widget
         */
        embedSummary: string | null;
        /**
         * Instructions used when running the block
         */
        generationPrompt: string;
        /**
         * The latest generated content, before anyone edited it
         */
        generatedContent: string;
        /**
         * The latest successful result. Text blocks have schemaVersion and markdown
         */
        output: {
            [key: string]: unknown;
        } | null | Array<unknown> | string | number | boolean;
        /**
         * available, notRun, or the status of the latest execution
         */
        outputStatus: string;
        /**
         * The latest execution, if the block has run
         */
        currentExecution: {
            /**
             * The execution ID
             */
            id: string;
            /**
             * The execution status
             */
            status: string;
            /**
             * What ran the block
             */
            executor: string;
            /**
             * The version of the result's schema
             */
            schemaVersion: number;
            /**
             * When the execution started
             */
            startedAt: string | null;
            /**
             * When the execution finished, if it has
             */
            completedAt: string | null;
            /**
             * What went wrong, if the execution failed
             */
            error: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        } | null;
        /**
         * How the block runs, such as a dataset hint
         */
        config: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        };
        /**
         * How the block is shown. Text uses type markdown; query uses table, line, bar, or area
         */
        display: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        };
        /**
         * The IDs of blocks this block depends on
         */
        dependencies: Array<string>;
        /**
         * The keys of the parameters the block uses
         */
        parameterKeys: Array<string>;
        /**
         * The block's concurrency token. Send it as version with a change
         */
        version: number;
        /**
         * When an input changed after the output was made, if one did
         */
        staleAt: string | null;
        /**
         * The ID of the user who added the block, if a user did
         */
        createdBy: string | null;
        /**
         * The ID of the user who last edited the block, if a user did
         */
        lastEditedBy: string | null;
        /**
         * The producer's key for the block, if a producer wrote it
         */
        producerKey: string | null;
        /**
         * The workflow run that owns this block, if any
         */
        workflowRunId: string | null;
        /**
         * The producer's revision for the block, if a producer wrote it
         */
        producerRevision: number | null;
    }>;
    /**
     * Steps the agent suggests, newest report first
     */
    actionRequests: Array<{
        /**
         * The action request ID
         */
        id: string;
        /**
         * The agent's key for the request
         */
        key: string;
        /**
         * The report revision that suggested it
         */
        reportRevision: number;
        /**
         * Whether it's the recommended next step
         */
        primary: boolean;
        /**
         * The block or hypothesis the request is under, if any
         */
        anchor: {
            /**
             * block or hypothesis
             */
            type: string;
            /**
             * The agent's ID for the block or hypothesis
             */
            id: string;
            /**
             * The ID of the block the request is under, if it still exists
             */
            blockId: string | null;
        } | null;
        /**
         * A short title for the step
         */
        title: string;
        /**
         * Why the agent suggests it
         */
        rationale: string;
        /**
         * What the step would change, if the agent said
         */
        impact: string | null;
        /**
         * suggested, applied, failed, superseded, or withdrawn
         */
        state: string;
        /**
         * Why the request is in its state, if there's a reason
         */
        reason: string | null;
        /**
         * The agent's action payload, or null when the request is only advice
         */
        action: {
            [key: string]: {
                [key: string]: unknown;
            } | null | Array<unknown> | string | number | boolean;
        } | null;
        /**
         * Whether the requesting user can apply it now
         */
        canApply: boolean;
        /**
         * Why the requesting user can't apply it, if they can't
         */
        cannotApplyReason: 'investigation_archived' | 'not_suggested' | 'unsupported_action' | 'no_access' | 'not_target_detector' | 'detector_not_found' | 'permission_denied' | 'dynamic_detector' | null;
        /**
         * The user who applied it. Null when Sentry applied it
         */
        appliedBy: {
            /**
             * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
             */
            identities?: Array<{
                /**
                 * SSO identity ID
                 */
                id: string;
                /**
                 * User's identifier at the auth provider
                 */
                name: string;
                /**
                 * Organization the auth provider belongs to
                 */
                organization: {
                    /**
                     * Organization slug
                     */
                    slug: string;
                    /**
                     * Organization name
                     */
                    name: string;
                };
                /**
                 * Auth provider of the identity
                 */
                provider: {
                    /**
                     * Auth provider key, such as google or saml2
                     */
                    id: string;
                    /**
                     * Display name of the auth provider
                     */
                    name: string;
                };
                /**
                 * When the identity was last verified by signing in through the auth provider
                 */
                dateVerified: string;
                /**
                 * When the identity was last synced from the auth provider
                 */
                dateSynced: string;
            }>;
            /**
             * User avatar
             */
            avatar?: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Two-factor authenticators of the user, without backup methods such as recovery codes
             */
            authenticators?: Array<{
                /**
                 * Authenticator ID
                 */
                id: string;
                /**
                 * Authenticator type, such as totp, sms, u2f or recovery
                 */
                type: string;
                /**
                 * Display name of the authenticator type
                 */
                name: string;
                /**
                 * When the authenticator was added
                 */
                dateCreated: string;
                /**
                 * When the authenticator was last used, or null
                 */
                dateUsed: string | null;
            }>;
            /**
             * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
             */
            canReset2fa?: boolean;
            /**
             * User ID
             */
            id: string;
            /**
             * Display name: the user's name, or their email or username if no name is set
             */
            name: string;
            /**
             * Username
             */
            username: string;
            /**
             * Primary email address
             */
            email: string;
            /**
             * Gravatar URL for the primary email address
             */
            avatarUrl: string;
            /**
             * Whether the account is active
             */
            isActive: boolean;
            /**
             * Whether the account is suspended. Suspended users can't sign in
             */
            isSuspended: boolean;
            /**
             * Whether the user has a password set
             */
            hasPasswordAuth: boolean;
            /**
             * Whether the account is managed, which stops the user from changing their username, password and similar details
             */
            isManaged: boolean;
            /**
             * When the account was created
             */
            dateJoined: string;
            /**
             * When the user last signed in, or null
             */
            lastLogin: string | null;
            /**
             * Whether the user has two-factor authentication enabled
             */
            has2fa: boolean;
            /**
             * When the user was last active, or null
             */
            lastActive: string | null;
            /**
             * Whether the user is a superuser
             */
            isSuperuser: boolean;
            /**
             * Whether the user has staff status
             */
            isStaff: boolean;
            /**
             * Deprecated. Always an empty object
             */
            experiments: {
                [key: string]: string;
            };
            /**
             * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
             */
            emails: Array<{
                /**
                 * Email ID
                 */
                id: string;
                /**
                 * Email address
                 */
                email: string;
                /**
                 * Whether the email address is verified
                 */
                is_verified: boolean;
            }>;
        } | null;
        /**
         * What applying it changed. The fields depend on the action
         */
        appliedDetails: {
            /**
             * The ID of the monitor that was changed
             */
            detectorId: string;
            /**
             * The name of the monitor that was changed
             */
            detectorName: string;
            /**
             * The monitor settings that were changed
             */
            fields: Array<string>;
        } | {
            /**
             * The telemetry provider that was connected
             */
            provider: 'datadog' | 'gcp' | 'grafana';
        } | null;
        /**
         * When it was applied
         */
        dateApplied: string | null;
        /**
         * What went wrong, if applying it failed
         */
        error: {
            /**
             * The error code
             */
            code: 'already_applied' | 'withdrawn' | 'stale' | 'validation_failed' | 'action_changed' | 'not_stale' | 'not_retryable';
            /**
             * The current values of the settings the action would change
             */
            current?: {
                [key: string]: number | number | string | null;
            };
            /**
             * Messages that explain the error
             */
            messages?: Array<string>;
        } | null;
        /**
         * The re-check or re-run Sentry sent the agent, if any
         */
        followUp: {
            /**
             * Where the follow-up is
             */
            status: 'accepted' | 'dispatched' | 'acknowledged' | 'failed';
            /**
             * Why the agent turned down or dropped the follow-up, if it did
             */
            reason: 'workflow_version_conflict' | 'idempotency_conflict' | 'invalid_command_target' | 'action_requests_report_changed' | 'run_cancelled' | 'run_failed' | 'provider_not_connected' | 'provider_already_used' | null;
            /**
             * What the agent did with a re-run. Null for a re-check
             */
            rerun: 'started' | 'held' | 'skipped' | null;
            /**
             * Whether the requesting user can send it again
             */
            retryable: boolean;
        } | null;
        /**
         * When the agent suggested it
         */
        dateCreated: string;
    }>;
    /**
     * Progress, hypotheses, and results from the workflow producing this notebook
     */
    workflowReport?: {
        [key: string]: {
            [key: string]: unknown;
        } | null | Array<unknown> | string | number | boolean;
    };
    /**
     * Dispatch status for the workflow requested for this notebook
     */
    workflowLaunch?: {
        [key: string]: string;
    };
};
/**
 * Execution accepted for asynchronous processing; poll its detail endpoint.
 */
type InvestigationExecutionResponse = {
    id: string;
    status: string;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type InvestigationOrchestrationCommandValidator = {
    /**
     * Client-generated UUID for retry-safe submission. Reuse the same ID only for the same request.
     */
    requestId: string;
    /**
     * Workflow version from the latest orchestration projection, independent of the notebook version. A stale version returns 409.
     */
    expectedWorkflowVersion: number;
    /**
     * Workflow command selected by type. Submission acknowledges acceptance; poll orchestration for completion.
     */
    command: InvestigationCommand;
};
type InvestigationPresenceResponse = {
    viewers: Array<{
        userId: string;
        lastSeen: string;
        active: boolean;
    }>;
    total: number;
    heartbeatIntervalMs: number;
};
type InvestigationSource = ManualSourceSchema | MetricOpenPeriodSourceSchema;
/**
 * Create a blank notebook, or find or create a producer's notebook for its source.
 *
 * Needs organization and creator in its context.
 */
type InvestigationStartValidator = {
    /**
     * Investigation title. Generated when omitted.
     */
    title?: string;
    /**
     * Unique IDs of accessible projects to include. Defaults to an empty list.
     */
    projectIds?: Array<number>;
    /**
     * Investigation filter object, stored with its original keys.
     */
    filters?: {
        [key: string]: unknown;
    };
    /**
     * Manual prompt or metric open-period reference. Agentic sources have a maximum serialized size of 200,000 bytes.
     */
    source: InvestigationSource;
};
type InvestigationTimeRangeSchema = {
    /**
     * Inclusive start, with timezone.
     */
    start: string;
    /**
     * Exclusive end, with timezone; must follow start.
     */
    end: string;
};
type InviteRequest = {
    /**
     * Users in external providers, such as Slack or GitHub, linked to the member's user. Included only when requested
     */
    externalUsers?: Array<{
        /**
         * ID of the user or team in the provider
         */
        externalId?: string;
        /**
         * ID of the Sentry user. Only set for user mappings
         */
        userId?: string;
        /**
         * ID of the Sentry team. Only set for team mappings
         */
        teamId?: string;
        /**
         * ID of the external actor mapping
         */
        id: string;
        /**
         * Provider of the external actor, such as github or slack
         */
        provider: string;
        /**
         * Name of the user or team in the provider, such as @octocat
         */
        externalName: string;
        /**
         * ID of the integration the mapping belongs to
         */
        integrationId: string;
    }>;
    /**
     * Organization member ID
     */
    id: string;
    /**
     * Email address of the member's user, or the invited email address if they have no account yet
     */
    email: string;
    /**
     * Display name of the member's user, or their email address if they have no account yet
     */
    name: string;
    /**
     * The member's user. Null for invited members without an account, or if the user can't be found
     */
    user: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * ID of the member's organization role
     */
    orgRole: string;
    /**
     * Whether the member has no user account linked yet, as with an invite that hasn't been accepted
     */
    pending: boolean;
    /**
     * Whether the member's invite has expired
     */
    expired: boolean;
    /**
     * Member flags
     */
    flags: {
        /**
         * Whether the member is provisioned and managed through the organization's identity provider (SCIM)
         */
        'idp:provisioned': boolean;
        /**
         * Whether the member's organization role is set by the identity provider through SCIM
         */
        'idp:role-restricted': boolean;
        /**
         * Whether the member has linked their account to the organization's SSO provider
         */
        'sso:linked': boolean;
        /**
         * Whether the member's SSO link is invalid
         */
        'sso:invalid': boolean;
        /**
         * Whether the member is restricted by the plan's member limit
         */
        'member-limit:restricted': boolean;
        /**
         * Whether the member is managed by an active partnership and can't be changed until it ends
         */
        'partnership:restricted': boolean;
    };
    /**
     * When the member was added or invited
     */
    dateCreated: string;
    /**
     * Invite status
     */
    inviteStatus: 'approved' | 'requested_to_be_invited' | 'requested_to_join' | null;
    /**
     * Name of the user who invited the member, or null
     */
    inviterName: string | null;
};
type KeyTransactionTeamsResponse = Array<{
    team: string;
}>;
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type LinkedDashboard = {
    field: string;
    dashboard_id: string;
};
type ListDataConditionHandlerResponse = Array<{
    type: string;
    handlerGroup: string;
    handlerSubgroup?: string;
    comparisonJsonSchema: {
        [key: string]: unknown;
    };
}>;
type ListDetectorTypes = Array<string>;
type ListInvestigationCommentsResponse = Array<{
    id: string;
    blockId: string | null;
    author: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    body: string;
    mentions: Array<{
        id: number;
        actor_type: 'User' | 'Team';
        slug: string | null;
    }>;
    dateCreated: string;
    dateUpdated: string;
}>;
type ListInviteRequests = Array<{
    /**
     * Users in external providers, such as Slack or GitHub, linked to the member's user. Included only when requested
     */
    externalUsers?: Array<{
        /**
         * ID of the user or team in the provider
         */
        externalId?: string;
        /**
         * ID of the Sentry user. Only set for user mappings
         */
        userId?: string;
        /**
         * ID of the Sentry team. Only set for team mappings
         */
        teamId?: string;
        /**
         * ID of the external actor mapping
         */
        id: string;
        /**
         * Provider of the external actor, such as github or slack
         */
        provider: string;
        /**
         * Name of the user or team in the provider, such as @octocat
         */
        externalName: string;
        /**
         * ID of the integration the mapping belongs to
         */
        integrationId: string;
    }>;
    /**
     * Organization member ID
     */
    id: string;
    /**
     * Email address of the member's user, or the invited email address if they have no account yet
     */
    email: string;
    /**
     * Display name of the member's user, or their email address if they have no account yet
     */
    name: string;
    /**
     * The member's user. Null for invited members without an account, or if the user can't be found
     */
    user: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * ID of the member's organization role
     */
    orgRole: string;
    /**
     * Whether the member has no user account linked yet, as with an invite that hasn't been accepted
     */
    pending: boolean;
    /**
     * Whether the member's invite has expired
     */
    expired: boolean;
    /**
     * Member flags
     */
    flags: {
        /**
         * Whether the member is provisioned and managed through the organization's identity provider (SCIM)
         */
        'idp:provisioned': boolean;
        /**
         * Whether the member's organization role is set by the identity provider through SCIM
         */
        'idp:role-restricted': boolean;
        /**
         * Whether the member has linked their account to the organization's SSO provider
         */
        'sso:linked': boolean;
        /**
         * Whether the member's SSO link is invalid
         */
        'sso:invalid': boolean;
        /**
         * Whether the member is restricted by the plan's member limit
         */
        'member-limit:restricted': boolean;
        /**
         * Whether the member is managed by an active partnership and can't be changed until it ends
         */
        'partnership:restricted': boolean;
    };
    /**
     * When the member was added or invited
     */
    dateCreated: string;
    /**
     * Invite status
     */
    inviteStatus: 'approved' | 'requested_to_be_invited' | 'requested_to_join' | null;
    /**
     * Name of the user who invited the member, or null
     */
    inviterName: string | null;
    /**
     * Deprecated. Slugs of the active teams the member belongs to. Use teamRoles
     */
    teams: Array<string>;
    /**
     * Active teams the member belongs to, with the member's role in each
     */
    teamRoles: Array<{
        /**
         * Team slug
         */
        teamSlug: string;
        /**
         * ID of the member's team role, or null if the member has the minimum team role from their organization role
         */
        role: string | null;
    }>;
}>;
type ListOrganizationTagValuesResponse = Array<{
    /**
     * Search query that matches events with the tag value. Only set for the user tag
     */
    query?: string | null;
    /**
     * Tag key, with the `sentry:` prefix removed from built-in keys
     */
    key: string;
    /**
     * Display label of the tag value. For the user tag, the `id:`, `email:`, `username:` or `ip:` prefix is removed
     */
    name: string | null;
    /**
     * Tag value
     */
    value: string | null;
    /**
     * Number of events with the tag value. Null for an empty value
     */
    count: number | null;
    /**
     * When the tag value was last seen (ISO 8601). Null for an empty value
     */
    lastSeen: string | null;
    /**
     * When the tag value was first seen (ISO 8601). Null for an empty value
     */
    firstSeen: string | null;
}>;
type ListPrebuiltTelemetryClassifiersResponse = Array<{
    key: string;
    dataset: 'conversation' | 'trace_spans';
    outputType: 'binary' | 'choice' | 'score';
    binaryThreshold: number | null;
    name: string;
    description: string;
    resultAttribute: string;
}>;
type ListProjectReleaseRepositoriesResponse = Array<{
    /**
     * URL of the repository
     */
    url?: string | null;
    /**
     * Provider of the repository, with its id and name
     */
    provider?: {
        [key: string]: string;
    };
    /**
     * Status of the repository
     */
    status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
    /**
     * ID of the repository's integration. Null for repositories added without an integration
     */
    integrationId?: string | null;
    /**
     * Identifier of the repository in the provider, such as owner/name
     */
    externalSlug?: string | null;
    /**
     * ID of the repository in the provider
     */
    externalId?: string | null;
    /**
     * Settings of the repository. Only set when expand includes settings. Null when it has none
     */
    settings?: {
        /**
         * Whether AI code review is on for the repository
         */
        enabledCodeReview: boolean;
        /**
         * Pull request events that start a code review: on_new_commit or on_ready_for_review
         */
        codeReviewTriggers: Array<string>;
    } | null;
    /**
     * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
     */
    projects?: Array<{
        /**
         * ID of the project
         */
        id: string;
        /**
         * Slug of the project
         */
        slug: string;
        /**
         * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
         */
        source: string;
        /**
         * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
         */
        sourceRoots: Array<string>;
    }>;
    /**
     * ID of the repository
     */
    id: string;
    /**
     * Name of the repository, such as owner/name
     */
    name: string;
    /**
     * When the repository was added to Sentry (ISO 8601)
     */
    dateCreated: string;
}>;
type ListProjectTagKeys = Array<{
    key: string;
    name: string;
    canDelete: boolean;
    uniqueValues?: number;
}>;
type ListSentryAppFeatures = Array<{
    featureId: number;
    featureGate: string;
    description?: string | null;
}>;
type ListServerlessFunctions = Array<{
    name: string;
    runtime: string;
    version: number;
    outOfDate: boolean;
    enabled: boolean;
}>;
type ListServiceAccountTokensResponse = Array<{
    id: string;
    name: string;
    scopes: Array<string>;
    tokenLastCharacters: string;
    dateCreated: string;
    dateLastUsed: string | null;
    dateExpires: string | null;
    token?: string;
}>;
type ListServiceAccountsResponse = Array<{
    id: string;
    name: string;
    scopes: Array<string>;
    projectIds: Array<string>;
    allProjects: boolean;
    ownerKind: string | null;
    dateCreated: string;
}>;
type ListTelemetryClassifiersResponse = Array<{
    id: string;
    projectId: string;
    name: string;
    resultAttribute: string;
    dataset: 'conversation' | 'trace_spans';
    filterQuery: string;
    status: 'disabled' | 'enabled';
    prebuiltClassifierKey: string | null;
    naturalLanguagePrompt: string | null;
    outputType: 'binary' | 'choice' | 'score';
    binaryThreshold: number | null;
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    dateAdded: string;
    dateUpdated: string;
}>;
type ListTraceItemAttributeValuesResponse = Array<{
    /**
     * Search query that matches events with the tag value. Only set for the user tag
     */
    query?: string | null;
    /**
     * Tag key, with the `sentry:` prefix removed from built-in keys
     */
    key: string;
    /**
     * Display label of the tag value. For the user tag, the `id:`, `email:`, `username:` or `ip:` prefix is removed
     */
    name: string | null;
    /**
     * Tag value
     */
    value: string | null;
    /**
     * Number of events with the tag value. Null for an empty value
     */
    count: number | null;
    /**
     * When the tag value was last seen (ISO 8601). Null for an empty value
     */
    lastSeen: string | null;
    /**
     * When the tag value was first seen (ISO 8601). Null for an empty value
     */
    firstSeen: string | null;
}>;
type ListTracesResponse = {
    data: Array<{
        trace: string;
        numErrors: number;
        numOccurrences: number;
        numSpans: number;
        matchingSpans: number;
        project: string | null;
        name: string | null;
        rootDuration: number | null;
        duration: number;
        start: number;
        end: number;
        breakdowns: Array<{
            project: string | null;
            sdkName: string | null;
            start: number;
            end: number;
            sliceStart: number;
            sliceEnd: number;
            sliceWidth: number;
            kind: 'project' | 'missing' | 'other';
            duration: number;
            isRoot: boolean;
            components?: Array<Array<number>>;
        }>;
    }>;
    /**
     * Meta envelope emitted by `handle_results_with_meta` and the
     * empty-projects short-circuit. Every key is optional because the path
     * that emits it depends on flags (`standard_meta`, debug, dataset) — the
     * no-projects path only carries `tips`, the standard path carries
     * everything below.
     */
    meta: {
        /**
         * Type of each returned field, keyed by field name
         */
        fields?: {
            [key: string]: string;
        };
        /**
         * Unit of each returned field, keyed by field name, or null if the field has no unit
         */
        units?: {
            [key: string]: string | null;
        };
        /**
         * Suggestions for improving the query, under the `query` and `columns` keys
         */
        tips?: {
            [key: string]: string;
        };
        /**
         * Why the query ran on a different dataset than requested, or unchanged
         */
        datasetReason?: string;
        /**
         * Whether the results came from metrics data
         */
        isMetricsData?: boolean;
        /**
         * Whether the results came from metrics extracted on demand
         */
        isMetricsExtractedData?: boolean;
        /**
         * Dataset that was queried
         */
        dataset?: string;
        /**
         * Dataset the results were taken from when a Discover dashboard widget query was split between errors and transactions
         */
        discoverSplitDecision?: 'error-events' | 'transaction-like';
        /**
         * Whether the query scanned the `full` data set or only a `partial` sample
         */
        dataScanned?: string;
        /**
         * Number of bytes the query scanned
         */
        bytesScanned?: number;
        /**
         * Opaque routing hint of an EAP table query. Pass it unchanged as routing_hint when fetching item details for a row
         */
        routingHint?: string;
        /**
         * Debug information about the query. Only present when `debug` is passed
         */
        debug_info?: unknown;
        /**
         * Ingestion status for the data behind a response.
         */
        ingestion?: {
            /**
             * Ingestion status of the data: healthy, stalled, idle or unknown
             */
            status: string;
            /**
             * Measured ingestion delay in seconds
             */
            delaySeconds?: number;
            /**
             * Time through which the data is complete, as a Unix timestamp in milliseconds
             */
            completeThrough?: number;
        };
    };
};
type ListUserOrganizations = Array<{
    /**
     * Features enabled for the organization
     */
    features?: Array<string>;
    /**
     * Server-wide options that the Sentry UI reads
     */
    extraOptions?: {
        [key: string]: {
            [key: string]: unknown;
        };
    };
    /**
     * Scopes the requesting user has in the organization
     */
    access?: Array<string>;
    /**
     * Onboarding tasks the organization has completed or skipped
     */
    onboardingTasks?: Array<{
        /**
         * Onboarding task key, such as create_project
         */
        task: string | null;
        /**
         * Task status: complete or skipped
         */
        status: string;
        /**
         * When the task's completion was marked as seen, or null
         */
        completionSeen: string | null;
        /**
         * When the task was completed or skipped
         */
        dateCompleted: string;
        /**
         * Data recorded for the task. Most tasks record none, so it's often empty
         */
        data: {
            /**
             * ID of the member whose invite completed the invite_member task
             */
            invited_member_id?: number;
            /**
             * Platform of the first event, for the first_event task
             */
            platform?: string | null;
            /**
             * Slug of the plugin enabled for the task
             */
            plugin?: string;
            /**
             * Integration providers installed for the integrations task
             */
            providers?: Array<string>;
        };
    }>;
    /**
     * Organization ID
     */
    id: string;
    /**
     * Organization slug
     */
    slug: string;
    /**
     * Organization status
     */
    status: {
        /**
         * Status ID: active, pending_deletion, deletion_in_progress or relocation_pending_approval
         */
        id: string;
        /**
         * Status label, such as active or pending deletion
         */
        name: string;
    };
    /**
     * Organization name, or its slug when it has no name
     */
    name: string;
    /**
     * When the organization was created (ISO 8601)
     */
    dateCreated: string;
    /**
     * Whether the organization is an early adopter
     */
    isEarlyAdopter: boolean;
    /**
     * Whether members must use two-factor authentication
     */
    require2FA: boolean;
    /**
     * Organization avatar
     */
    avatar: {
        /**
         * Avatar type
         */
        avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
        /**
         * ID of the uploaded avatar image, or null
         */
        avatarUuid?: string | null;
        /**
         * URL of the avatar image, or null if none is set
         */
        avatarUrl?: string | null;
    };
    /**
     * Organization and region URLs
     */
    links: {
        /**
         * Base URL of the organization
         */
        organizationUrl: string;
        /**
         * Base URL of the API for the organization's region
         */
        regionUrl: string;
    };
    /**
     * Whether SSO is configured for the organization
     */
    hasAuthProvider: boolean;
    /**
     * Whether members can invite other members
     */
    allowMemberInvite: boolean;
    /**
     * Whether members can create projects
     */
    allowMemberProjectCreation: boolean;
    /**
     * Whether Sentry superusers can access the organization
     */
    allowSuperuserAccess: boolean;
}>;
type ListanOrganizationsInvestigationsResponse = Array<{
    /**
     * The notebook ID
     */
    id: string;
    /**
     * The notebook title
     */
    title: string;
    /**
     * A one-line summary of the notebook, if one was generated
     */
    summary: string | null;
    /**
     * A longer summary of the notebook, if one was generated
     */
    summaryDescription: string | null;
    /**
     * active or archived. Archived notebooks are read-only
     */
    status: string;
    /**
     * What the notebook is about: manual, or a source type
     */
    sourceType: string;
    /**
     * The ID of the user who created the notebook, if a user did
     */
    createdBy: string | null;
    /**
     * The user or service account that created the notebook
     */
    creator: {
        /**
         * Whether a user or a service account created the notebook
         */
        type: 'user' | 'service_account' | 'system' | 'integration' | 'agent' | 'unknown';
        /**
         * The ID of the user or service account that created the notebook
         */
        id: string;
    } | null;
    /**
     * When the notebook was created
     */
    dateCreated: string;
    /**
     * When the notebook last changed
     */
    dateUpdated: string;
    /**
     * The notebook's concurrency token. Send it as notebookVersion with a change
     */
    version: number;
    /**
     * The number of blocks the notebook has
     */
    blockCount: number;
    /**
     * Whether the requesting user favorited the notebook
     */
    isFavorited: boolean;
    /**
     * Status of the latest bound workflow run
     */
    workflowStatus?: string;
    /**
     * The agent's run for the notebook, if it has one
     */
    orchestration: {
        /**
         * The phase the agent's run is in
         */
        phase: string;
        /**
         * The status of the agent's run
         */
        status: string;
        /**
         * When the run last reported progress
         */
        heartbeatAt: string | null;
        /**
         * How many times the run has changed the notebook's report
         */
        notebookRevision: number;
    } | null;
}>;
type ManualRun = {
    configId: number;
};
/**
 * Free-form investigation context supplied by the requesting user.
 */
type ManualSourceSchema = {
    /**
     * Discriminator identifying this source or command variant.
     *
     * * `manual`
     */
    type: 'manual';
    /**
     * Investigation question. Required for version 2. In the legacy engine a blank prompt waits for input.
     */
    prompt?: string;
    /**
     * Optional timezone-aware ISO-8601 start and end timestamps; end must be after start.
     */
    timeRange?: InvestigationTimeRangeSchema;
    /**
     * Optional context object forwarded to the investigation agent.
     */
    seed?: {
        [key: string]: unknown;
    };
};
type Metric = {
    /**
     * The name of the metric.
     */
    name: string;
    /**
     * The type of the metric.
     *
     * * `counter`
     * * `gauge`
     * * `distribution`
     * * `histogram`
     */
    type: 'counter' | 'gauge' | 'distribution' | 'histogram';
    /**
     * The unit of the metric (e.g., 'millisecond'). See MetricUnit in relay
     */
    unit?: string | null;
};
/**
 * The server-resolved identity of the breached metric being investigated.
 */
type MetricOpenPeriodRefSchema = {
    /**
     * ID of the metric issue in this organization.
     */
    groupId: number;
    /**
     * ID of the breached metric open period belonging to the issue.
     */
    openPeriodId: number;
};
type MetricOpenPeriodSourceSchema = {
    /**
     * Discriminator identifying this source or command variant.
     *
     * * `metric_open_period`
     */
    type: 'metric_open_period';
    /**
     * Reference resolved by the server to the breached metric context.
     */
    ref: MetricOpenPeriodRefSchema;
};
type Monitor = {
    /**
     * ID of the monitor
     */
    id: string;
    /**
     * Name of the monitor
     */
    name: string;
    /**
     * Slug that identifies the monitor in the organization
     */
    slug: string;
    /**
     * Status of the monitor. Disabled monitors don't accept check-ins
     */
    status: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
    /**
     * Whether incidents are muted in all of the monitor's environments
     */
    isMuted: boolean;
    /**
     * Whether the most recent check-in was an upsert check-in
     */
    isUpserting: boolean;
    /**
     * Configuration of the monitor
     */
    config: {
        /**
         * Type of schedule: crontab or interval
         */
        schedule_type: 'crontab' | 'interval';
        /**
         * Schedule of the monitor: a crontab string, or a [value, unit] pair for intervals, such as [1, "day"]
         */
        schedule: string | Array<number | 'year' | 'month' | 'week' | 'day' | 'hour' | 'minute'>;
        /**
         * How long in minutes after the expected check-in time to wait before the check-in counts as missed
         */
        checkin_margin: number | null;
        /**
         * How long in minutes a check-in can stay in progress before it counts as failed
         */
        max_runtime: number | null;
        /**
         * Timezone the schedule is evaluated in, as a tz database name
         */
        timezone: string | null;
        /**
         * Number of consecutive missed or failed check-ins before an issue is created
         */
        failure_issue_threshold: number | null;
        /**
         * Number of consecutive successful check-ins before the issue is resolved
         */
        recovery_threshold: number | null;
        /**
         * ID of the alert rule linked to the monitor
         */
        alert_rule_id: number | null;
    };
    /**
     * When the monitor was created (ISO 8601)
     */
    dateCreated: string;
    /**
     * Project the monitor belongs to
     */
    project: {
        /**
         * Counts of non-transaction events per interval over the requested stats period, as [timestamp, count] pairs. Only included when a stats period is requested
         */
        stats?: Array<Array<number>> | {
            [key: string]: number;
        };
        /**
         * Counts of transactions per interval over the requested stats period, as [timestamp, count] pairs. Only included when transaction stats are requested
         */
        transactionStats?: Array<Array<number>>;
        /**
         * Crash-free session rates for the current and previous stats period. Only included when session stats are requested
         */
        sessionStats?: {
            /**
             * Crash-free rate in the current period, as a percentage. Null when there's no session data
             */
            currentCrashFreeRate: number | null;
            /**
             * Crash-free rate in the previous period, as a percentage. Null when there's no session data
             */
            previousCrashFreeRate: number | null;
            /**
             * Whether the project has release health (session) data
             */
            hasHealthData: boolean;
        };
        /**
         * ID of the project
         */
        id: string;
        /**
         * Slug of the project
         */
        slug: string;
        /**
         * Name of the project
         */
        name: string;
        /**
         * Platform of the project
         */
        platform: string | null;
        /**
         * When the project was created (ISO 8601)
         */
        dateCreated: string;
        /**
         * Whether the requesting user bookmarked the project
         */
        isBookmarked: boolean;
        /**
         * Whether the requesting user is a member of a team with access to the project
         */
        isMember: boolean;
        /**
         * Features enabled for the project
         */
        features: Array<string>;
        /**
         * When the project received its first event (ISO 8601)
         */
        firstEvent: string | null;
        /**
         * Whether the project has sent transactions
         */
        firstTransactionEvent: boolean;
        /**
         * Scopes the requesting user has on the project through team membership and organization role
         */
        access: Array<string>;
        /**
         * Whether the requesting user has access to the project
         */
        hasAccess: boolean;
        /**
         * Whether the project has sent user feedback
         */
        hasFeedbacks: boolean;
        /**
         * Whether the project has sent feature flags
         */
        hasFlags: boolean;
        /**
         * Whether the project has sent an event with a minified stack trace
         */
        hasMinifiedStackTrace: boolean;
        /**
         * Whether the project has cron monitors
         */
        hasMonitors: boolean;
        /**
         * Whether the project has sent user feedback from the user feedback widget
         */
        hasNewFeedbacks: boolean;
        /**
         * Whether the project has sent profiles
         */
        hasProfiles: boolean;
        /**
         * Whether the project has sent replays
         */
        hasReplays: boolean;
        /**
         * Whether the project has sent sessions
         */
        hasSessions: boolean;
        /**
         * Whether the project has sent HTTP request spans used by Insights
         */
        hasInsightsHttp: boolean;
        /**
         * Whether the project has sent database spans used by Insights
         */
        hasInsightsDb: boolean;
        /**
         * Whether the project has sent asset spans used by Insights
         */
        hasInsightsAssets: boolean;
        /**
         * Whether the project has sent app start spans used by Insights
         */
        hasInsightsAppStart: boolean;
        /**
         * Whether the project has sent screen load spans used by Insights
         */
        hasInsightsScreenLoad: boolean;
        /**
         * Whether the project has sent web vitals spans used by Insights
         */
        hasInsightsVitals: boolean;
        /**
         * Whether the project has sent cache spans used by Insights
         */
        hasInsightsCaches: boolean;
        /**
         * Whether the project has sent queue spans used by Insights
         */
        hasInsightsQueues: boolean;
        /**
         * Whether the project has sent AI agent spans used by Insights
         */
        hasInsightsAgentMonitoring: boolean;
        /**
         * Whether the project has sent MCP spans used by Insights
         */
        hasInsightsMCP: boolean;
        /**
         * Whether the project has sent logs. Always true outside sentry.io
         */
        hasLogs: boolean;
        /**
         * Whether the project has sent trace metrics. Always true outside sentry.io
         */
        hasTraceMetrics: boolean;
        /**
         * Whether the project has sent spans with an AI conversation ID
         */
        hasAiConversations: boolean;
        /**
         * Whether this is the Sentry install's own internal project
         */
        isInternal: boolean;
        /**
         * Whether the project is public
         */
        isPublic: boolean;
        /**
         * Avatar of the project. Always a letter avatar
         */
        avatar: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Hex color code for the project, derived from its slug unless set explicitly
         */
        color: string;
        /**
         * Status of the project: active, deleted, or unknown
         */
        status: string;
    };
    /**
     * Environments the monitor has received check-ins for
     */
    environments: Array<{
        /**
         * Name of the environment
         */
        name: string;
        /**
         * Status of the monitor in the environment
         */
        status: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress' | 'ok' | 'error';
        /**
         * Whether incidents are muted for the monitor in the environment
         */
        isMuted: boolean;
        /**
         * When the monitor was created (ISO 8601)
         */
        dateCreated: string;
        /**
         * When the most recent check-in was received, not counting missed check-ins (ISO 8601)
         */
        lastCheckIn: string | null;
        /**
         * When the next check-in is expected (ISO 8601)
         */
        nextCheckIn: string | null;
        /**
         * Latest time the next check-in can arrive before it counts as missed (ISO 8601)
         */
        nextCheckInLatest: string | null;
        /**
         * Unresolved incident for the monitor in the environment. Null when there's none
         */
        activeIncident: {
            /**
             * When the incident started (ISO 8601)
             */
            startingTimestamp: string | null;
            /**
             * When the incident was resolved (ISO 8601)
             */
            resolvingTimestamp: string | null;
            /**
             * Details of the broken monitor notice for the incident. Null when there's none
             */
            brokenNotice: {
                /**
                 * When users were notified that the monitor environment looks broken (ISO 8601)
                 */
                userNotifiedTimestamp: string | null;
                /**
                 * When the broken monitor environment was muted (ISO 8601)
                 */
                environmentMutedTimestamp: string | null;
            } | null;
        } | null;
    }>;
    /**
     * Team or user that owns the monitor. Null when there's no owner
     */
    owner: {
        /**
         * Whether the actor is a user or a team
         */
        type: 'user' | 'team';
        /**
         * ID of the user or team
         */
        id: string;
        /**
         * Display name of the user, or slug of the team
         */
        name: string;
        /**
         * Email address of the user. Only set for users
         */
        email?: string;
    } | null;
};
type MonitorBulkEditResponse = {
    updated: Array<{
        /**
         * ID of the monitor
         */
        id: string;
        /**
         * Name of the monitor
         */
        name: string;
        /**
         * Slug that identifies the monitor in the organization
         */
        slug: string;
        /**
         * Status of the monitor. Disabled monitors don't accept check-ins
         */
        status: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
        /**
         * Whether incidents are muted in all of the monitor's environments
         */
        isMuted: boolean;
        /**
         * Whether the most recent check-in was an upsert check-in
         */
        isUpserting: boolean;
        /**
         * Configuration of the monitor
         */
        config: {
            /**
             * Type of schedule: crontab or interval
             */
            schedule_type: 'crontab' | 'interval';
            /**
             * Schedule of the monitor: a crontab string, or a [value, unit] pair for intervals, such as [1, "day"]
             */
            schedule: string | Array<number | 'year' | 'month' | 'week' | 'day' | 'hour' | 'minute'>;
            /**
             * How long in minutes after the expected check-in time to wait before the check-in counts as missed
             */
            checkin_margin: number | null;
            /**
             * How long in minutes a check-in can stay in progress before it counts as failed
             */
            max_runtime: number | null;
            /**
             * Timezone the schedule is evaluated in, as a tz database name
             */
            timezone: string | null;
            /**
             * Number of consecutive missed or failed check-ins before an issue is created
             */
            failure_issue_threshold: number | null;
            /**
             * Number of consecutive successful check-ins before the issue is resolved
             */
            recovery_threshold: number | null;
            /**
             * ID of the alert rule linked to the monitor
             */
            alert_rule_id: number | null;
        };
        /**
         * When the monitor was created (ISO 8601)
         */
        dateCreated: string;
        /**
         * Project the monitor belongs to
         */
        project: {
            /**
             * Counts of non-transaction events per interval over the requested stats period, as [timestamp, count] pairs. Only included when a stats period is requested
             */
            stats?: Array<Array<number>> | {
                [key: string]: number;
            };
            /**
             * Counts of transactions per interval over the requested stats period, as [timestamp, count] pairs. Only included when transaction stats are requested
             */
            transactionStats?: Array<Array<number>>;
            /**
             * Crash-free session rates for the current and previous stats period. Only included when session stats are requested
             */
            sessionStats?: {
                /**
                 * Crash-free rate in the current period, as a percentage. Null when there's no session data
                 */
                currentCrashFreeRate: number | null;
                /**
                 * Crash-free rate in the previous period, as a percentage. Null when there's no session data
                 */
                previousCrashFreeRate: number | null;
                /**
                 * Whether the project has release health (session) data
                 */
                hasHealthData: boolean;
            };
            /**
             * ID of the project
             */
            id: string;
            /**
             * Slug of the project
             */
            slug: string;
            /**
             * Name of the project
             */
            name: string;
            /**
             * Platform of the project
             */
            platform: string | null;
            /**
             * When the project was created (ISO 8601)
             */
            dateCreated: string;
            /**
             * Whether the requesting user bookmarked the project
             */
            isBookmarked: boolean;
            /**
             * Whether the requesting user is a member of a team with access to the project
             */
            isMember: boolean;
            /**
             * Features enabled for the project
             */
            features: Array<string>;
            /**
             * When the project received its first event (ISO 8601)
             */
            firstEvent: string | null;
            /**
             * Whether the project has sent transactions
             */
            firstTransactionEvent: boolean;
            /**
             * Scopes the requesting user has on the project through team membership and organization role
             */
            access: Array<string>;
            /**
             * Whether the requesting user has access to the project
             */
            hasAccess: boolean;
            /**
             * Whether the project has sent user feedback
             */
            hasFeedbacks: boolean;
            /**
             * Whether the project has sent feature flags
             */
            hasFlags: boolean;
            /**
             * Whether the project has sent an event with a minified stack trace
             */
            hasMinifiedStackTrace: boolean;
            /**
             * Whether the project has cron monitors
             */
            hasMonitors: boolean;
            /**
             * Whether the project has sent user feedback from the user feedback widget
             */
            hasNewFeedbacks: boolean;
            /**
             * Whether the project has sent profiles
             */
            hasProfiles: boolean;
            /**
             * Whether the project has sent replays
             */
            hasReplays: boolean;
            /**
             * Whether the project has sent sessions
             */
            hasSessions: boolean;
            /**
             * Whether the project has sent HTTP request spans used by Insights
             */
            hasInsightsHttp: boolean;
            /**
             * Whether the project has sent database spans used by Insights
             */
            hasInsightsDb: boolean;
            /**
             * Whether the project has sent asset spans used by Insights
             */
            hasInsightsAssets: boolean;
            /**
             * Whether the project has sent app start spans used by Insights
             */
            hasInsightsAppStart: boolean;
            /**
             * Whether the project has sent screen load spans used by Insights
             */
            hasInsightsScreenLoad: boolean;
            /**
             * Whether the project has sent web vitals spans used by Insights
             */
            hasInsightsVitals: boolean;
            /**
             * Whether the project has sent cache spans used by Insights
             */
            hasInsightsCaches: boolean;
            /**
             * Whether the project has sent queue spans used by Insights
             */
            hasInsightsQueues: boolean;
            /**
             * Whether the project has sent AI agent spans used by Insights
             */
            hasInsightsAgentMonitoring: boolean;
            /**
             * Whether the project has sent MCP spans used by Insights
             */
            hasInsightsMCP: boolean;
            /**
             * Whether the project has sent logs. Always true outside sentry.io
             */
            hasLogs: boolean;
            /**
             * Whether the project has sent trace metrics. Always true outside sentry.io
             */
            hasTraceMetrics: boolean;
            /**
             * Whether the project has sent spans with an AI conversation ID
             */
            hasAiConversations: boolean;
            /**
             * Whether this is the Sentry install's own internal project
             */
            isInternal: boolean;
            /**
             * Whether the project is public
             */
            isPublic: boolean;
            /**
             * Avatar of the project. Always a letter avatar
             */
            avatar: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Hex color code for the project, derived from its slug unless set explicitly
             */
            color: string;
            /**
             * Status of the project: active, deleted, or unknown
             */
            status: string;
        };
        /**
         * Environments the monitor has received check-ins for
         */
        environments: Array<{
            /**
             * Name of the environment
             */
            name: string;
            /**
             * Status of the monitor in the environment
             */
            status: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress' | 'ok' | 'error';
            /**
             * Whether incidents are muted for the monitor in the environment
             */
            isMuted: boolean;
            /**
             * When the monitor was created (ISO 8601)
             */
            dateCreated: string;
            /**
             * When the most recent check-in was received, not counting missed check-ins (ISO 8601)
             */
            lastCheckIn: string | null;
            /**
             * When the next check-in is expected (ISO 8601)
             */
            nextCheckIn: string | null;
            /**
             * Latest time the next check-in can arrive before it counts as missed (ISO 8601)
             */
            nextCheckInLatest: string | null;
            /**
             * Unresolved incident for the monitor in the environment. Null when there's none
             */
            activeIncident: {
                /**
                 * When the incident started (ISO 8601)
                 */
                startingTimestamp: string | null;
                /**
                 * When the incident was resolved (ISO 8601)
                 */
                resolvingTimestamp: string | null;
                /**
                 * Details of the broken monitor notice for the incident. Null when there's none
                 */
                brokenNotice: {
                    /**
                     * When users were notified that the monitor environment looks broken (ISO 8601)
                     */
                    userNotifiedTimestamp: string | null;
                    /**
                     * When the broken monitor environment was muted (ISO 8601)
                     */
                    environmentMutedTimestamp: string | null;
                } | null;
            } | null;
        }>;
        /**
         * Team or user that owns the monitor. Null when there's no owner
         */
        owner: {
            /**
             * Whether the actor is a user or a team
             */
            type: 'user' | 'team';
            /**
             * ID of the user or team
             */
            id: string;
            /**
             * Display name of the user, or slug of the team
             */
            name: string;
            /**
             * Email address of the user. Only set for users
             */
            email?: string;
        } | null;
    }>;
    errored: Array<{
        /**
         * ID of the monitor
         */
        id: string;
        /**
         * Name of the monitor
         */
        name: string;
        /**
         * Slug that identifies the monitor in the organization
         */
        slug: string;
        /**
         * Status of the monitor. Disabled monitors don't accept check-ins
         */
        status: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
        /**
         * Whether incidents are muted in all of the monitor's environments
         */
        isMuted: boolean;
        /**
         * Whether the most recent check-in was an upsert check-in
         */
        isUpserting: boolean;
        /**
         * Configuration of the monitor
         */
        config: {
            /**
             * Type of schedule: crontab or interval
             */
            schedule_type: 'crontab' | 'interval';
            /**
             * Schedule of the monitor: a crontab string, or a [value, unit] pair for intervals, such as [1, "day"]
             */
            schedule: string | Array<number | 'year' | 'month' | 'week' | 'day' | 'hour' | 'minute'>;
            /**
             * How long in minutes after the expected check-in time to wait before the check-in counts as missed
             */
            checkin_margin: number | null;
            /**
             * How long in minutes a check-in can stay in progress before it counts as failed
             */
            max_runtime: number | null;
            /**
             * Timezone the schedule is evaluated in, as a tz database name
             */
            timezone: string | null;
            /**
             * Number of consecutive missed or failed check-ins before an issue is created
             */
            failure_issue_threshold: number | null;
            /**
             * Number of consecutive successful check-ins before the issue is resolved
             */
            recovery_threshold: number | null;
            /**
             * ID of the alert rule linked to the monitor
             */
            alert_rule_id: number | null;
        };
        /**
         * When the monitor was created (ISO 8601)
         */
        dateCreated: string;
        /**
         * Project the monitor belongs to
         */
        project: {
            /**
             * Counts of non-transaction events per interval over the requested stats period, as [timestamp, count] pairs. Only included when a stats period is requested
             */
            stats?: Array<Array<number>> | {
                [key: string]: number;
            };
            /**
             * Counts of transactions per interval over the requested stats period, as [timestamp, count] pairs. Only included when transaction stats are requested
             */
            transactionStats?: Array<Array<number>>;
            /**
             * Crash-free session rates for the current and previous stats period. Only included when session stats are requested
             */
            sessionStats?: {
                /**
                 * Crash-free rate in the current period, as a percentage. Null when there's no session data
                 */
                currentCrashFreeRate: number | null;
                /**
                 * Crash-free rate in the previous period, as a percentage. Null when there's no session data
                 */
                previousCrashFreeRate: number | null;
                /**
                 * Whether the project has release health (session) data
                 */
                hasHealthData: boolean;
            };
            /**
             * ID of the project
             */
            id: string;
            /**
             * Slug of the project
             */
            slug: string;
            /**
             * Name of the project
             */
            name: string;
            /**
             * Platform of the project
             */
            platform: string | null;
            /**
             * When the project was created (ISO 8601)
             */
            dateCreated: string;
            /**
             * Whether the requesting user bookmarked the project
             */
            isBookmarked: boolean;
            /**
             * Whether the requesting user is a member of a team with access to the project
             */
            isMember: boolean;
            /**
             * Features enabled for the project
             */
            features: Array<string>;
            /**
             * When the project received its first event (ISO 8601)
             */
            firstEvent: string | null;
            /**
             * Whether the project has sent transactions
             */
            firstTransactionEvent: boolean;
            /**
             * Scopes the requesting user has on the project through team membership and organization role
             */
            access: Array<string>;
            /**
             * Whether the requesting user has access to the project
             */
            hasAccess: boolean;
            /**
             * Whether the project has sent user feedback
             */
            hasFeedbacks: boolean;
            /**
             * Whether the project has sent feature flags
             */
            hasFlags: boolean;
            /**
             * Whether the project has sent an event with a minified stack trace
             */
            hasMinifiedStackTrace: boolean;
            /**
             * Whether the project has cron monitors
             */
            hasMonitors: boolean;
            /**
             * Whether the project has sent user feedback from the user feedback widget
             */
            hasNewFeedbacks: boolean;
            /**
             * Whether the project has sent profiles
             */
            hasProfiles: boolean;
            /**
             * Whether the project has sent replays
             */
            hasReplays: boolean;
            /**
             * Whether the project has sent sessions
             */
            hasSessions: boolean;
            /**
             * Whether the project has sent HTTP request spans used by Insights
             */
            hasInsightsHttp: boolean;
            /**
             * Whether the project has sent database spans used by Insights
             */
            hasInsightsDb: boolean;
            /**
             * Whether the project has sent asset spans used by Insights
             */
            hasInsightsAssets: boolean;
            /**
             * Whether the project has sent app start spans used by Insights
             */
            hasInsightsAppStart: boolean;
            /**
             * Whether the project has sent screen load spans used by Insights
             */
            hasInsightsScreenLoad: boolean;
            /**
             * Whether the project has sent web vitals spans used by Insights
             */
            hasInsightsVitals: boolean;
            /**
             * Whether the project has sent cache spans used by Insights
             */
            hasInsightsCaches: boolean;
            /**
             * Whether the project has sent queue spans used by Insights
             */
            hasInsightsQueues: boolean;
            /**
             * Whether the project has sent AI agent spans used by Insights
             */
            hasInsightsAgentMonitoring: boolean;
            /**
             * Whether the project has sent MCP spans used by Insights
             */
            hasInsightsMCP: boolean;
            /**
             * Whether the project has sent logs. Always true outside sentry.io
             */
            hasLogs: boolean;
            /**
             * Whether the project has sent trace metrics. Always true outside sentry.io
             */
            hasTraceMetrics: boolean;
            /**
             * Whether the project has sent spans with an AI conversation ID
             */
            hasAiConversations: boolean;
            /**
             * Whether this is the Sentry install's own internal project
             */
            isInternal: boolean;
            /**
             * Whether the project is public
             */
            isPublic: boolean;
            /**
             * Avatar of the project. Always a letter avatar
             */
            avatar: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Hex color code for the project, derived from its slug unless set explicitly
             */
            color: string;
            /**
             * Status of the project: active, deleted, or unknown
             */
            status: string;
        };
        /**
         * Environments the monitor has received check-ins for
         */
        environments: Array<{
            /**
             * Name of the environment
             */
            name: string;
            /**
             * Status of the monitor in the environment
             */
            status: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress' | 'ok' | 'error';
            /**
             * Whether incidents are muted for the monitor in the environment
             */
            isMuted: boolean;
            /**
             * When the monitor was created (ISO 8601)
             */
            dateCreated: string;
            /**
             * When the most recent check-in was received, not counting missed check-ins (ISO 8601)
             */
            lastCheckIn: string | null;
            /**
             * When the next check-in is expected (ISO 8601)
             */
            nextCheckIn: string | null;
            /**
             * Latest time the next check-in can arrive before it counts as missed (ISO 8601)
             */
            nextCheckInLatest: string | null;
            /**
             * Unresolved incident for the monitor in the environment. Null when there's none
             */
            activeIncident: {
                /**
                 * When the incident started (ISO 8601)
                 */
                startingTimestamp: string | null;
                /**
                 * When the incident was resolved (ISO 8601)
                 */
                resolvingTimestamp: string | null;
                /**
                 * Details of the broken monitor notice for the incident. Null when there's none
                 */
                brokenNotice: {
                    /**
                     * When users were notified that the monitor environment looks broken (ISO 8601)
                     */
                    userNotifiedTimestamp: string | null;
                    /**
                     * When the broken monitor environment was muted (ISO 8601)
                     */
                    environmentMutedTimestamp: string | null;
                } | null;
            } | null;
        }>;
        /**
         * Team or user that owns the monitor. Null when there's no owner
         */
        owner: {
            /**
             * Whether the actor is a user or a team
             */
            type: 'user' | 'team';
            /**
             * ID of the user or team
             */
            id: string;
            /**
             * Display name of the user, or slug of the team
             */
            name: string;
            /**
             * Email address of the user. Only set for users
             */
            email?: string;
        } | null;
    }>;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type MonitorBulkEditValidator = {
    /**
     * The project ID or slug to associate the monitor to.
     */
    project: string;
    /**
     * Name of the monitor. Used for notifications. If not set the slug will be derived from your monitor name.
     */
    name: string;
    /**
     * Uniquely identifies your monitor within your organization. Changing this slug will require updates to any instrumented check-in calls.
     */
    slug?: string;
    /**
     * Status of the monitor. Disabled monitors will not accept events and will not count towards the monitor quota.
     *
     * * `active`
     * * `disabled`
     */
    status?: 'active' | 'disabled';
    /**
     * The ID of the team or user that owns the monitor. (eg. user:51 or team:6)
     */
    owner?: string | null;
    /**
     * Disable creation of monitor incidents
     */
    is_muted?: boolean;
    /**
     * The configuration for the monitor.
     */
    config: ConfigValidator;
    ids: Array<string>;
};
type Note = {
    /**
     * The comment, in Markdown.
     */
    text: string;
    /**
     * Users and teams the comment mentions, as `user:<id>` or `team:<id>`. Each must be on the issue's project.
     */
    mentions?: Array<string>;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type NotebookDeleteValidator = {
    /**
     * Current notebook version from the latest detail response. Stale versions return 409.
     */
    notebookVersion: number;
};
/**
 * Update a notebook, or archive it when status is archived.
 *
 * Needs actor in its context.
 */
type NotebookUpdateValidator = {
    /**
     * Current notebook version from the latest detail response. Stale versions return 409.
     */
    notebookVersion: number;
    /**
     * New investigation title. A manual edit stops automatic title generation.
     */
    title?: string;
    /**
     * Set active to restore a manual notebook, or archived to archive. Archiving must be the only changed field.
     *
     * * `active` - Active
     * * `archived` - Archived
     */
    status?: 'active' | 'archived';
    /**
     * Investigation filter object, stored with its original keys.
     */
    filters?: {
        [key: string]: unknown;
    };
    /**
     * Unique IDs of accessible projects to include. Defaults to an empty list.
     */
    projectIds?: Array<number>;
};
type OAuthAuthorizeConsent = {
    stage: 'consent';
    transactionId: string;
    hasExistingConsent: boolean;
    organizationOptions: Array<{
        id: string;
        slug: string;
        name: string;
    }>;
} | {
    stage: 'redirect';
    redirectUrl: string;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type OAuthAuthorizeDecision = {
    /**
     * Approve or deny the prepared request.
     *
     * * `approve`
     * * `deny`
     */
    op: 'approve' | 'deny';
    /**
     * The organization receiving access for an organization-scoped application.
     */
    selected_organization_id?: string | null;
    /**
     * The session-bound transaction returned by consent preparation.
     */
    transaction_id: string;
};
type OAuthDeviceComplete = {
    stage: 'approved' | 'denied';
};
type OAuthDeviceConsent = {
    stage: 'consent';
    userCode: string;
    organizationOptions: Array<{
        id: string;
        slug: string;
        name: string;
    }>;
};
type OAuthDeviceContext = {
    stage: 'context';
    application: {
        clientId: string;
        name: string;
        homepageUrl: string | null;
        privacyUrl: string | null;
        termsUrl: string | null;
        requiresOrgLevelAccess: boolean;
    };
    scopes: Array<string>;
    permissions: Array<string>;
    permissionGroups: Array<{
        resource: string;
        label: string;
        scopes: Array<string>;
        actions: Array<string>;
        description: string | null;
        accessDescriptions: {
            [key: string]: string;
        };
    }>;
    userCode: string;
} | {
    stage: 'codeEntry';
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type OAuthDeviceDecision = {
    /**
     * Approve or deny the prepared request.
     *
     * * `approve`
     * * `deny`
     */
    op: 'approve' | 'deny';
    /**
     * The organization receiving access for an organization-scoped application.
     */
    selected_organization_id?: string | null;
    /**
     * The user code returned by device consent preparation.
     */
    user_code: string;
};
type OAuthRedirect = {
    stage: 'redirect';
    redirectUrl: string;
};
type OAuthRequestContext = {
    stage: 'context';
    application: {
        clientId: string;
        name: string;
        homepageUrl: string | null;
        privacyUrl: string | null;
        termsUrl: string | null;
        requiresOrgLevelAccess: boolean;
    };
    scopes: Array<string>;
    permissions: Array<string>;
    permissionGroups: Array<{
        resource: string;
        label: string;
        scopes: Array<string>;
        actions: Array<string>;
        description: string | null;
        accessDescriptions: {
            [key: string]: string;
        };
    }>;
} | {
    stage: 'redirect';
    redirectUrl: string;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type OpenWorkflowNotebook = {
    /**
     * Existing notebook ID to open. Omit to create a notebook for this run.
     */
    notebookId?: number;
    /**
     * Projects represented by the workflow evidence. An empty list means all projects.
     */
    projectIds?: Array<number>;
    /**
     * Current owner when replacing a notebook workflow.
     */
    previousRunId?: string;
    /**
     * Title to use when creating a notebook.
     */
    title: string;
};
type OpenedWorkflowNotebook = {
    notebookId: string;
    version: number;
};
type OrganizationEventDetailsResponse = {
    /**
     * ID of the event
     */
    id: string;
    /**
     * ID of the issue the event belongs to
     */
    groupID: string | null;
    /**
     * ID of the event
     */
    eventID: string;
    /**
     * ID of the project the event belongs to
     */
    projectID: string;
    /**
     * Event message
     */
    message: string | null;
    /**
     * Event title
     */
    title: string;
    /**
     * Source location of the event, such as a file and line
     */
    location: string | null;
    /**
     * Platform of the event, such as python or javascript
     */
    platform: string | null;
    /**
     * When Sentry received the event (ISO 8601)
     */
    dateReceived: string | null;
    /**
     * Size of the event payload in bytes
     */
    size: number | null;
    /**
     * Event interfaces, such as exception, breadcrumbs and request, each with a type and data
     */
    entries: Array<unknown>;
    /**
     * Distribution of the release the event was sent with
     */
    dist: string | null;
    /**
     * Modules loaded when the event occurred, keyed by module name with their versions
     */
    packages: {
        [key: string]: string | null;
    };
    /**
     * Event type, such as error, default or transaction
     */
    type: 'default' | 'error' | 'csp' | 'nel' | 'hpkp' | 'expectct' | 'expectstaple' | 'transaction' | 'generic' | 'feedback';
    /**
     * Event metadata
     */
    metadata: {
        /**
         * Title of default and issue platform events
         */
        title?: string;
        /**
         * Exception value, or the subtitle of an issue
         */
        value?: string;
        /**
         * Exception type of error events
         */
        type?: string;
        /**
         * Whether the SDK fabricated the exception to carry a stacktrace, so its type is a platform label rather than what went wrong
         */
        synthetic?: boolean;
        /**
         * File of the frame where the error happened
         */
        filename?: string;
        /**
         * Function of the frame where the error happened
         */
        function?: string;
        /**
         * Message of default, security and feedback events
         */
        message?: string;
        /**
         * URI that a CSP report blocked
         */
        uri?: string;
        /**
         * CSP directive that was violated
         */
        directive?: string;
        /**
         * Host name of HPKP, Expect-CT and Expect-Staple reports
         */
        origin?: string;
        /**
         * Name of the person who sent user feedback
         */
        name?: string;
        /**
         * Email of the person who sent user feedback
         */
        contact_email?: string;
        /**
         * Where user feedback came from, such as a widget
         */
        source?: string;
        /**
         * Whether the stacktrace has in-app frames, system frames or both
         */
        in_app_frame_mix?: string;
        /**
         * Whether a crash report was dropped because the issue already stores the most allowed
         */
        stripped_crash?: boolean;
        /**
         * SDK of the issue's first event
         */
        sdk?: {
            /**
             * Name of the SDK, or unknown
             */
            name: string;
            /**
             * Name of the SDK, normalized for grouping
             */
            name_normalized: string;
        };
        /**
         * Severity score of the issue's first event
         */
        severity?: number;
        /**
         * Why the severity score is what it is
         */
        severity_reason?: string;
        /**
         * Priority the issue was created with
         */
        initial_priority?: number;
    };
    /**
     * Issue occurrence data for events in non-error issues, such as performance issues. Null otherwise
     */
    occurrence: {
        /**
         * ID of the occurrence
         */
        id: string;
        /**
         * ID of the project
         */
        projectId: number;
        /**
         * ID of the event the occurrence belongs to
         */
        eventId: string;
        /**
         * Fingerprint that groups the occurrence into an issue
         */
        fingerprint: Array<string>;
        /**
         * Title of the issue
         */
        issueTitle: string;
        /**
         * Subtitle of the issue
         */
        subtitle: string;
        /**
         * ID of the resource the occurrence is about, such as a monitor. Null when not set
         */
        resourceId: string | null;
        /**
         * Evidence to show on the issue
         */
        evidenceDisplay: Array<{
            /**
             * Name of the evidence
             */
            name: string;
            /**
             * Value of the evidence
             */
            value: string;
            /**
             * Whether to show the evidence first. At most one evidence of an occurrence is important
             */
            important: boolean;
        }>;
        /**
         * When the problem was detected, as a Unix timestamp in seconds
         */
        detectionTime: number;
        /**
         * Level of the occurrence, such as error or warning
         */
        level: string | null;
        /**
         * Culprit of the occurrence
         */
        culprit: string | null;
        /**
         * Actor the issue is assigned to, such as user:1 or team:1
         */
        assignee: string | null;
        /**
         * Initial priority of the issue: 25 low, 50 medium or 75 high
         */
        priority: number | null;
        /**
         * Group type ID of metric issues, always 8001
         */
        type: 8001;
        /**
         * Detector and query that created the occurrence
         */
        evidenceData: {
            /**
             * ID of the detector that created the occurrence
             */
            detectorId: number;
            /**
             * ID of the metric alert rule the detector replaces. Null when there's none
             */
            alertId: number | null;
            /**
             * Metric value that triggered the detector, or the anomaly detection result for dynamic detectors
             */
            value: number | {
                /**
                 * Metric value the anomaly detection model scored
                 */
                value: number;
                /**
                 * ID of the data source that produced the value
                 */
                sourceId: string;
                /**
                 * ID of the query subscription that produced the value
                 */
                subscriptionId: string;
                /**
                 * When the value was measured
                 */
                timestamp: string;
            } | null;
            /**
             * ID of the query subscription that sent the data
             */
            dataPacketSourceId: string;
            /**
             * Conditions of the detector
             */
            conditions: Array<{
                /**
                 * ID of the detector condition
                 */
                id: number;
                /**
                 * Type of the condition, such as gt, lt or anomaly_detection
                 */
                type: string;
                /**
                 * Threshold the value is compared with, or the anomaly detection settings for an anomaly_detection condition
                 */
                comparison: number | {
                    /**
                     * How sensitive the anomaly detection is
                     */
                    sensitivity: 'low' | 'medium' | 'high';
                    /**
                     * Seasonality the anomaly detection model uses
                     */
                    seasonality: 'auto' | 'hourly' | 'daily' | 'weekly' | 'hourly_daily' | 'hourly_weekly' | 'hourly_daily_weekly' | 'daily_weekly';
                    /**
                     * Direction of anomalies to detect: 0 above, 1 below, 2 above and below
                     */
                    thresholdType: 0 | 1 | 2;
                };
                /**
                 * Priority the detector reports when the condition matches: 0 ok, 25 low, 50 medium or 75 high
                 */
                conditionResult: number;
            }>;
            /**
             * Configuration of the detector
             */
            config: {
                /**
                 * How the detector evaluates the metric: static thresholds, percent change or dynamic anomaly detection
                 */
                detectionType: 'static' | 'percent' | 'dynamic';
                /**
                 * Time window in seconds that a percent change detector compares with
                 */
                comparisonDelta?: number | null;
            };
            /**
             * Data sources of the detector
             */
            dataSources: Array<{
                /**
                 * ID of the data source
                 */
                id: string;
                /**
                 * ID of the organization
                 */
                organizationId: string;
                /**
                 * Type of the data source, such as snuba_query_subscription
                 */
                type: string;
                /**
                 * ID of the source object, such as the query subscription
                 */
                sourceId: string;
                /**
                 * Query subscription the data source reads
                 */
                queryObj: {
                    /**
                     * ID of the query subscription
                     */
                    id: string;
                    /**
                     * Status of the subscription: 0 active, 1 creating, 2 updating, 3 deleting or 4 disabled
                     */
                    status: number;
                    /**
                     * ID of the subscription in Snuba. Null while it's being created
                     */
                    subscription: string | null;
                    /**
                     * Query the subscription runs
                     */
                    snubaQuery: {
                        /**
                         * ID of the query
                         */
                        id: string;
                        /**
                         * Dataset the query runs on, such as events or events_analytics_platform
                         */
                        dataset: string;
                        /**
                         * Search query that filters the data
                         */
                        query: string;
                        /**
                         * Aggregate function the query computes, such as count()
                         */
                        aggregate: string;
                        /**
                         * Time window of the query in seconds
                         */
                        timeWindow: number;
                        /**
                         * Environment the query is limited to. Null for all environments
                         */
                        environment: string | null;
                        /**
                         * Event types the query includes, such as error or transaction
                         */
                        eventTypes: Array<string>;
                        /**
                         * How sampled data is extrapolated, unknown, none, client_and_server_weighted or server_weighted. Null when not set
                         */
                        extrapolationMode: string | null;
                    };
                };
            }>;
        };
    } | {
        /**
         * ID of the occurrence
         */
        id: string;
        /**
         * ID of the project
         */
        projectId: number;
        /**
         * ID of the event the occurrence belongs to
         */
        eventId: string;
        /**
         * Fingerprint that groups the occurrence into an issue
         */
        fingerprint: Array<string>;
        /**
         * Title of the issue
         */
        issueTitle: string;
        /**
         * Subtitle of the issue
         */
        subtitle: string;
        /**
         * ID of the resource the occurrence is about, such as a monitor. Null when not set
         */
        resourceId: string | null;
        /**
         * Evidence to show on the issue
         */
        evidenceDisplay: Array<{
            /**
             * Name of the evidence
             */
            name: string;
            /**
             * Value of the evidence
             */
            value: string;
            /**
             * Whether to show the evidence first. At most one evidence of an occurrence is important
             */
            important: boolean;
        }>;
        /**
         * When the problem was detected, as a Unix timestamp in seconds
         */
        detectionTime: number;
        /**
         * Level of the occurrence, such as error or warning
         */
        level: string | null;
        /**
         * Culprit of the occurrence
         */
        culprit: string | null;
        /**
         * Actor the issue is assigned to, such as user:1 or team:1
         */
        assignee: string | null;
        /**
         * Initial priority of the issue: 25 low, 50 medium or 75 high
         */
        priority: number | null;
        /**
         * Group type ID of the occurrence
         */
        type: number;
        /**
         * Data of the occurrence. Its keys depend on the group type
         */
        evidenceData: {
            [key: string]: unknown;
        };
    } | null;
    /**
     * Metadata about changes Sentry made to the event's fields, such as data scrubbing or trimming
     */
    _meta: {
        [key: string]: unknown;
    };
    /**
     * User context of the event
     */
    user: {
        /**
         * ID the SDK sent for the user
         */
        id?: string | null;
        /**
         * Email address of the user
         */
        email?: string | null;
        /**
         * Username of the user
         */
        username?: string | null;
        /**
         * IP address of the user
         */
        ip_address?: string | null;
        /**
         * Name of the user
         */
        name?: string | null;
        /**
         * Location of the user, with keys such as country_code, city and region
         */
        geo?: {
            [key: string]: string;
        } | null;
        /**
         * Extra data the SDK sent about the user
         */
        data?: {
            [key: string]: unknown;
        } | null;
    } | null;
    /**
     * Tags attached to the event
     */
    tags: Array<{
        /**
         * Search query that matches this tag's user, such as user.email:"user@example.com". Only set for user tags
         */
        query?: string;
        /**
         * Tag key
         */
        key: string;
        /**
         * Tag value
         */
        value: string;
    }>;
    /**
     * Contexts of the event, such as device, os, browser and runtime, keyed by alias
     */
    contexts: {
        [key: string]: {
            /**
             * Internal build ID as it appears on the platform.
             */
            app_build?: string | null;
            /**
             * Version-independent application identifier, often a dotted bundle ID.
             */
            app_identifier?: string | null;
            /**
             * Amount of memory used by the application in bytes.
             */
            app_memory?: number | string | null;
            /**
             * Application name as it appears on the platform.
             */
            app_name?: string | null;
            /**
             * Start time of the app.
             *
             * Formatted UTC timestamp when the user started the application.
             */
            app_start_time?: string | null;
            /**
             * Application version as it appears on the platform.
             */
            app_version?: string | null;
            /**
             * String identifying the kind of build. For example, `testflight`.
             */
            build_type?: string | null;
            /**
             * Application-specific device identifier.
             */
            device_app_hash?: string | null;
            /**
             * A flag indicating whether the app is in foreground or not. An app is in foreground when it's visible to the user.
             */
            in_foreground?: boolean | null;
            /**
             * The names of the currently visible views.
             */
            view_names?: Array<string | null> | null;
            /**
             * Type of the context
             */
            type: 'app';
            [key: string]: unknown;
        } | {
            /**
             * Display name of the browser application.
             */
            name?: string | null;
            /**
             * Version string of the browser.
             */
            version?: string | null;
            /**
             * Type of the context
             */
            type: 'browser';
            [key: string]: unknown;
        } | {
            /**
             * Type of the context
             */
            type: 'default';
            [key: string]: unknown;
        } | {
            /**
             * Native cpu architecture of the device.
             */
            arch?: string | null;
            /**
             * Current battery level in %.
             *
             * If the device has a battery, this can be a floating point value defining the battery level
             * (in the range 0-100).
             */
            battery_level?: number | string | null;
            /**
             * Status of the device's battery.
             *
             * For example, `Unknown`, `Charging`, `Discharging`, `NotCharging`, `Full`.
             */
            battery_status?: string | null;
            /**
             * Indicator when the device was booted.
             */
            boot_time?: string | null;
            /**
             * Brand of the device.
             */
            brand?: string | null;
            /**
             * Whether the device was charging or not.
             */
            charging?: boolean | null;
            /**
             * CPU description.
             *
             * For example, Intel(R) Core(TM)2 Quad CPU Q6600 @ 2.40GHz.
             */
            cpu_description?: string | null;
            /**
             * Kind of device the application is running on.
             *
             * For example, `Unknown`, `Handheld`, `Console`, `Desktop`.
             */
            device_type?: string | null;
            /**
             * Unique device identifier.
             */
            device_unique_identifier?: string | null;
            /**
             * Free size of the attached external storage in bytes (eg: android SDK card).
             */
            external_free_storage?: number | string | null;
            /**
             * Total size of the attached external storage in bytes (eg: android SDK card).
             */
            external_storage_size?: number | string | null;
            /**
             * Family of the device model.
             *
             * This is usually the common part of model names across generations. For instance, `iPhone`
             * would be a reasonable family, so would be `Samsung Galaxy`.
             */
            family?: string | null;
            /**
             * How much memory is still available in bytes.
             */
            free_memory?: number | string | null;
            /**
             * How much storage is free in bytes.
             */
            free_storage?: number | string | null;
            /**
             * ISO 639-1 code of the locale the device is set to.
             */
            locale?: string | null;
            /**
             * Whether the device was low on memory.
             */
            low_memory?: boolean | null;
            /**
             * Manufacturer of the device.
             */
            manufacturer?: string | null;
            /**
             * Total memory available in bytes.
             */
            memory_size?: number | string | null;
            /**
             * Device model.
             *
             * This, for example, can be `Samsung Galaxy S3`.
             */
            model?: string | null;
            /**
             * Device model (internal identifier).
             *
             * An internal hardware revision to identify the device exactly.
             */
            model_id?: string | null;
            /**
             * Name of the device.
             */
            name?: string | null;
            /**
             * Whether the device was online or not.
             */
            online?: boolean | null;
            /**
             * Current screen orientation.
             *
             * This can be a string `portrait` or `landscape` to define the orientation of a device.
             */
            orientation?: string | null;
            /**
             * Number of "logical processors".
             *
             * For example, 8.
             */
            processor_count?: number | string | null;
            /**
             * Processor frequency in MHz.
             *
             * Note that the actual CPU frequency might vary depending on current load and
             * power conditions, especially on low-powered devices like phones and laptops.
             */
            processor_frequency?: number | string | null;
            /**
             * Device screen density.
             */
            screen_density?: number | string | null;
            /**
             * Screen density as dots-per-inch.
             */
            screen_dpi?: number | string | null;
            /**
             * Height of the screen in pixels.
             */
            screen_height_pixels?: number | string | null;
            /**
             * Device screen resolution.
             *
             * (e.g.: 800x600, 3040x1444)
             */
            screen_resolution?: string | null;
            /**
             * Width of the screen in pixels.
             */
            screen_width_pixels?: number | string | null;
            /**
             * Simulator/prod indicator.
             */
            simulator?: boolean | null;
            /**
             * Total storage size of the device in bytes.
             */
            storage_size?: number | string | null;
            /**
             * Whether the accelerometer is available on the device.
             */
            supports_accelerometer?: boolean | null;
            /**
             * Whether audio is available on the device.
             */
            supports_audio?: boolean | null;
            /**
             * Whether the gyroscope is available on the device.
             */
            supports_gyroscope?: boolean | null;
            /**
             * Whether location support is available on the device.
             */
            supports_location_service?: boolean | null;
            /**
             * Whether vibration is available on the device.
             */
            supports_vibration?: boolean | null;
            /**
             * Timezone of the device.
             */
            timezone?: string | null;
            /**
             * How much memory is usable for the app in bytes.
             */
            usable_memory?: number | string | null;
            /**
             * UUID of the device.
             */
            uuid?: string | null;
            /**
             * Type of the context
             */
            type: 'device';
            [key: string]: unknown;
        } | {
            /**
             * The device low-level API type.
             *
             * Examples: `"Apple Metal"` or `"Direct3D11"`
             */
            api_type?: string | null;
            /**
             * Approximate "shader capability" level of the graphics device.
             *
             * For Example: Shader Model 2.0, OpenGL ES 3.0, Metal / OpenGL ES 3.1, 27 (unknown)
             */
            graphics_shader_level?: string | null;
            /**
             * The PCI identifier of the graphics device.
             */
            id?: number | string;
            /**
             * Largest size of a texture that is supported by the graphics hardware.
             *
             * For Example: 16384
             */
            max_texture_size?: number | string | null;
            /**
             * The total GPU memory available in Megabytes.
             */
            memory_size?: number | string | null;
            /**
             * Whether the GPU has multi-threaded rendering or not.
             */
            multi_threaded_rendering?: boolean | null;
            /**
             * The name of the graphics device.
             */
            name?: string | null;
            /**
             * The Non-Power-Of-Two support.
             */
            npot_support?: string | null;
            /**
             * Whether compute shaders are available on the device.
             */
            supports_compute_shaders?: boolean | null;
            /**
             * Whether GPU draw call instancing is supported.
             */
            supports_draw_call_instancing?: boolean | null;
            /**
             * Whether geometry shaders are available on the device.
             */
            supports_geometry_shaders?: boolean | null;
            /**
             * Whether ray tracing is available on the device.
             */
            supports_ray_tracing?: boolean | null;
            /**
             * The PCI vendor identifier of the graphics device.
             */
            vendor_id?: string | null;
            /**
             * The vendor name as reported by the graphics device.
             */
            vendor_name?: string | null;
            /**
             * The Version of the graphics device.
             */
            version?: string | null;
            /**
             * Type of the context
             */
            type: 'gpu';
            [key: string]: unknown;
        } | {
            /**
             * Type of the context
             */
            type: 'monitor';
            [key: string]: unknown;
        } | {
            /**
             * Internal build number of the operating system.
             */
            build?: string | null;
            /**
             * Current kernel version.
             *
             * This is typically the entire output of the `uname` syscall.
             */
            kernel_version?: string | null;
            /**
             * Name of the operating system.
             */
            name?: string | null;
            /**
             * Unprocessed operating system info.
             *
             * An unprocessed description string obtained by the operating system. For some well-known
             * runtimes, Sentry will attempt to parse `name` and `version` from this string, if they are
             * not explicitly given.
             */
            raw_description?: string | null;
            /**
             * Indicator if the OS is rooted (mobile mostly).
             */
            rooted?: boolean | null;
            /**
             * Version of the operating system.
             */
            version?: string | null;
            /**
             * Type of the context
             */
            type: 'os';
            [key: string]: unknown;
        } | {
            /**
             * Attributes of the OpenTelemetry span that maps to a Sentry event.
             *
             * <https://github.com/open-telemetry/opentelemetry-proto/blob/724e427879e3d2bae2edc0218fff06e37b9eb46e/opentelemetry/proto/trace/v1/trace.proto#L174-L186>
             */
            attributes?: {
                [key: string]: string | boolean | number | number | Array<string | boolean | number | number>;
            } | null;
            /**
             * Information about an OpenTelemetry resource.
             *
             * <https://github.com/open-telemetry/opentelemetry-proto/blob/724e427879e3d2bae2edc0218fff06e37b9eb46e/opentelemetry/proto/resource/v1/resource.proto>
             */
            resource?: {
                [key: string]: string | boolean | number | number | Array<string | boolean | number | number>;
            } | null;
            /**
             * Type of the context
             */
            type: 'otel';
            [key: string]: unknown;
        } | {
            /**
             * Application build string, if it is separate from the version.
             */
            build?: string | null;
            /**
             * Runtime name.
             */
            name?: string | null;
            /**
             * Unprocessed runtime info.
             *
             * An unprocessed description string obtained by the runtime. For some well-known runtimes,
             * Sentry will attempt to parse `name` and `version` from this string, if they are not
             * explicitly given.
             */
            raw_description?: string | null;
            /**
             * Runtime version string.
             */
            version?: string | null;
            /**
             * Type of the context
             */
            type: 'runtime';
            [key: string]: unknown;
        } | {
            /**
             * The client-side sample rate as reported in the envelope's `trace.sample_rate` header.
             *
             * The server takes this field from envelope headers and writes it back into the event. Clients
             * should not ever send this value.
             */
            client_sample_rate?: number | string | null;
            /**
             * The amount of time in milliseconds spent in this transaction span,
             * excluding its immediate child spans.
             */
            exclusive_time?: number | string | null;
            /**
             * Span type (see `OperationType` docs).
             */
            op?: string | null;
            /**
             * The origin of the trace indicates what created the trace (see [OriginType] docs).
             */
            origin?: string | null;
            /**
             * The ID of the span enclosing this span.
             */
            parent_span_id?: string | null;
            /**
             * Track whether the trace connected to this event has been sampled entirely.
             *
             * This flag only applies to events with [`Error`] type that have an associated dynamic sampling context.
             */
            sampled?: boolean | null;
            /**
             * The ID of the span.
             */
            span_id?: string | null;
            /**
             * Whether the trace failed or succeeded. Currently only used to indicate status of individual
             * transactions.
             */
            status?: 'ok' | 'cancelled' | 'unknown' | 'invalid_argument' | 'deadline_exceeded' | 'not_found' | 'already_exists' | 'permission_denied' | 'resource_exhausted' | 'failed_precondition' | 'aborted' | 'out_of_range' | 'unimplemented' | 'internal_error' | 'unavailable' | 'data_loss' | 'unauthenticated' | null;
            /**
             * The trace ID.
             */
            trace_id?: string | null;
            /**
             * Type of the context
             */
            type: 'trace';
            [key: string]: unknown;
        } | {
            /**
             * Type of the context
             */
            type: 'unity';
            [key: string]: unknown;
        };
    } | null;
    /**
     * SDK that sent the event
     */
    sdk: {
        /**
         * Name of the SDK that sent the event, such as sentry.python
         */
        name: string | null;
        /**
         * Version of the SDK
         */
        version: string | null;
    } | null;
    /**
     * Additional data sent with the event in its extra field
     */
    context: {
        [key: string]: unknown;
    } | null;
    /**
     * Errors Sentry found while processing the event
     */
    errors: Array<{
        /**
         * Type of the processing error, such as invalid_data or js_no_source
         */
        type: string;
        /**
         * Human-readable message of the error
         */
        message: string;
        /**
         * Details of the error, such as the name of the invalid field. Other keys depend on the error type
         */
        data: {
            /**
             * Affected key or path in the event
             */
            name?: string | null;
            /**
             * Details of the error from the processor that hit it
             */
            message?: string;
            /**
             * URL that couldn't be fetched, such as a source file
             */
            url?: string;
            /**
             * Path of the debug image the error is about
             */
            image_path?: string;
            /**
             * Name of the debug image the error is about
             */
            image_name?: string;
            /**
             * Debug ID of the image the error is about
             */
            image_uuid?: string;
            /**
             * CPU architecture of the image the error is about
             */
            image_arch?: string;
            /**
             * Error type Symbolicator reported, such as missing_source
             */
            symbolicator_type?: string;
            /**
             * Source file or URL the error is about
             */
            source?: string;
            /**
             * Source map the error is about
             */
            sourcemap?: string;
            /**
             * Line of the location that couldn't be mapped
             */
            row?: number;
            /**
             * Column of the location that couldn't be mapped
             */
            column?: number;
            /**
             * Time the SDK reported, for clock drift errors
             */
            sdk_time?: string;
            /**
             * Time the server received the event, for clock drift errors
             */
            server_time?: string;
        };
    }>;
    /**
     * Crash report attachment of the event, if any
     */
    crashFile?: string | null;
    /**
     * Function or module that caused the event
     */
    culprit?: string | null;
    /**
     * When the event occurred (ISO 8601)
     */
    dateCreated?: string;
    /**
     * Grouping hashes calculated for the event
     */
    fingerprints?: Array<string>;
    /**
     * Grouping configuration used to group the event
     */
    groupingConfig?: {
        /**
         * ID of the grouping config, such as newstyle:2026-01-20
         */
        id: string;
        /**
         * Stack trace rules of the project, as an encoded string
         */
        enhancements: string;
    };
    /**
     * When the transaction started, as a Unix timestamp in seconds
     */
    startTimestamp?: number;
    /**
     * When the transaction ended, as a Unix timestamp in seconds
     */
    endTimestamp?: number;
    /**
     * Measurements recorded for the transaction, such as web vitals, keyed by name
     */
    measurements?: {
        [key: string]: {
            /**
             * Measurement value
             */
            value: number;
            /**
             * Unit of the measurement, such as millisecond
             */
            unit?: string | null;
        };
    } | null;
    /**
     * Span operation breakdowns for the transaction, keyed by breakdown name
     */
    breakdowns?: {
        [key: string]: {
            [key: string]: {
                /**
                 * Measurement value
                 */
                value: number;
                /**
                 * Unit of the measurement, such as millisecond
                 */
                unit?: string | null;
            };
        };
    } | null;
    /**
     * Release the event was sent with. Null when the event has no release
     */
    release: {
        /**
         * Release ID
         */
        id?: number;
        /**
         * Number of commits in the release
         */
        commitCount?: number;
        /**
         * Extra data stored on the release
         */
        data?: {
            [key: string]: unknown;
        };
        /**
         * When the release was created (ISO 8601)
         */
        dateCreated?: string;
        /**
         * When the release went live (ISO 8601)
         */
        dateReleased?: string | null;
        /**
         * Number of deploys of the release
         */
        deployCount?: number;
        /**
         * Version control reference, such as a commit SHA or tag
         */
        ref?: string | null;
        /**
         * Most recent commit in the release
         */
        lastCommit?: {
            /**
             * Commit SHA
             */
            id: string;
            /**
             * Commit message
             */
            message: string | null;
            /**
             * When the commit was made (ISO 8601)
             */
            dateCreated: string;
            /**
             * Pull request the commit belongs to
             */
            pullRequest: {
                /**
                 * Number or key of the pull request in the provider
                 */
                id: string;
                /**
                 * Title of the pull request
                 */
                title: string | null;
                /**
                 * Description of the pull request
                 */
                message: string | null;
                /**
                 * When Sentry recorded the pull request (ISO 8601)
                 */
                dateCreated: string;
                /**
                 * When the pull request was merged (ISO 8601). Null when it isn't merged
                 */
                mergedAt: string | null;
                /**
                 * State of the pull request: merged, open, closed, draft or unknown. Null when not known
                 */
                status: 'merged' | 'open' | 'closed' | 'draft' | 'unknown' | null;
                /**
                 * Repository of the pull request
                 */
                repository: {
                    /**
                     * URL of the repository
                     */
                    url?: string | null;
                    /**
                     * Provider of the repository, with its id and name
                     */
                    provider?: {
                        [key: string]: string;
                    };
                    /**
                     * Status of the repository
                     */
                    status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                    /**
                     * ID of the repository's integration. Null for repositories added without an integration
                     */
                    integrationId?: string | null;
                    /**
                     * Identifier of the repository in the provider, such as owner/name
                     */
                    externalSlug?: string | null;
                    /**
                     * ID of the repository in the provider
                     */
                    externalId?: string | null;
                    /**
                     * Settings of the repository. Only set when expand includes settings. Null when it has none
                     */
                    settings?: {
                        /**
                         * Whether AI code review is on for the repository
                         */
                        enabledCodeReview: boolean;
                        /**
                         * Pull request events that start a code review: on_new_commit or on_ready_for_review
                         */
                        codeReviewTriggers: Array<string>;
                    } | null;
                    /**
                     * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                     */
                    projects?: Array<{
                        /**
                         * ID of the project
                         */
                        id: string;
                        /**
                         * Slug of the project
                         */
                        slug: string;
                        /**
                         * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                         */
                        source: string;
                        /**
                         * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                         */
                        sourceRoots: Array<string>;
                    }>;
                    /**
                     * ID of the repository
                     */
                    id: string;
                    /**
                     * Name of the repository, such as owner/name
                     */
                    name: string;
                    /**
                     * When the repository was added to Sentry (ISO 8601)
                     */
                    dateCreated: string;
                };
                /**
                 * Author of the pull request, or an empty object when it has none
                 */
                author: {
                    /**
                     * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                     */
                    identities?: Array<{
                        /**
                         * SSO identity ID
                         */
                        id: string;
                        /**
                         * User's identifier at the auth provider
                         */
                        name: string;
                        /**
                         * Organization the auth provider belongs to
                         */
                        organization: {
                            /**
                             * Organization slug
                             */
                            slug: string;
                            /**
                             * Organization name
                             */
                            name: string;
                        };
                        /**
                         * Auth provider of the identity
                         */
                        provider: {
                            /**
                             * Auth provider key, such as google or saml2
                             */
                            id: string;
                            /**
                             * Display name of the auth provider
                             */
                            name: string;
                        };
                        /**
                         * When the identity was last verified by signing in through the auth provider
                         */
                        dateVerified: string;
                        /**
                         * When the identity was last synced from the auth provider
                         */
                        dateSynced: string;
                    }>;
                    /**
                     * User avatar
                     */
                    avatar?: {
                        /**
                         * Avatar type
                         */
                        avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                        /**
                         * ID of the uploaded avatar image, or null
                         */
                        avatarUuid?: string | null;
                        /**
                         * URL of the avatar image, or null if none is set
                         */
                        avatarUrl?: string | null;
                    };
                    /**
                     * Two-factor authenticators of the user, without backup methods such as recovery codes
                     */
                    authenticators?: Array<{
                        /**
                         * Authenticator ID
                         */
                        id: string;
                        /**
                         * Authenticator type, such as totp, sms, u2f or recovery
                         */
                        type: string;
                        /**
                         * Display name of the authenticator type
                         */
                        name: string;
                        /**
                         * When the authenticator was added
                         */
                        dateCreated: string;
                        /**
                         * When the authenticator was last used, or null
                         */
                        dateUsed: string | null;
                    }>;
                    /**
                     * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                     */
                    canReset2fa?: boolean;
                    /**
                     * User ID
                     */
                    id: string;
                    /**
                     * Display name: the user's name, or their email or username if no name is set
                     */
                    name: string;
                    /**
                     * Username
                     */
                    username: string;
                    /**
                     * Primary email address
                     */
                    email: string;
                    /**
                     * Gravatar URL for the primary email address
                     */
                    avatarUrl: string;
                    /**
                     * Whether the account is active
                     */
                    isActive: boolean;
                    /**
                     * Whether the account is suspended. Suspended users can't sign in
                     */
                    isSuspended: boolean;
                    /**
                     * Whether the user has a password set
                     */
                    hasPasswordAuth: boolean;
                    /**
                     * Whether the account is managed, which stops the user from changing their username, password and similar details
                     */
                    isManaged: boolean;
                    /**
                     * When the account was created
                     */
                    dateJoined: string;
                    /**
                     * When the user last signed in, or null
                     */
                    lastLogin: string | null;
                    /**
                     * Whether the user has two-factor authentication enabled
                     */
                    has2fa: boolean;
                    /**
                     * When the user was last active, or null
                     */
                    lastActive: string | null;
                    /**
                     * Whether the user is a superuser
                     */
                    isSuperuser: boolean;
                    /**
                     * Whether the user has staff status
                     */
                    isStaff: boolean;
                    /**
                     * Deprecated. Always an empty object
                     */
                    experiments: {
                        [key: string]: string;
                    };
                    /**
                     * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                     */
                    emails: Array<{
                        /**
                         * Email ID
                         */
                        id: string;
                        /**
                         * Email address
                         */
                        email: string;
                        /**
                         * Whether the email address is verified
                         */
                        is_verified: boolean;
                    }>;
                } | {
                    /**
                     * Commit author name
                     */
                    name: string | null;
                    /**
                     * Commit author email
                     */
                    email: string;
                } | {
                    [key: string]: unknown;
                };
                /**
                 * URL of the pull request in the provider, or null when the provider can't build one
                 */
                externalUrl: string | null;
            } | null;
            /**
             * How the commit was found as a suspect commit: via commit in release or via SCM integration. Empty for other commits
             */
            suspectCommitType: string;
            /**
             * Repository the commit belongs to
             */
            repository?: {
                /**
                 * URL of the repository
                 */
                url?: string | null;
                /**
                 * Provider of the repository, with its id and name
                 */
                provider?: {
                    [key: string]: string;
                };
                /**
                 * Status of the repository
                 */
                status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                /**
                 * ID of the repository's integration. Null for repositories added without an integration
                 */
                integrationId?: string | null;
                /**
                 * Identifier of the repository in the provider, such as owner/name
                 */
                externalSlug?: string | null;
                /**
                 * ID of the repository in the provider
                 */
                externalId?: string | null;
                /**
                 * Settings of the repository. Only set when expand includes settings. Null when it has none
                 */
                settings?: {
                    /**
                     * Whether AI code review is on for the repository
                     */
                    enabledCodeReview: boolean;
                    /**
                     * Pull request events that start a code review: on_new_commit or on_ready_for_review
                     */
                    codeReviewTriggers: Array<string>;
                } | null;
                /**
                 * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                 */
                projects?: Array<{
                    /**
                     * ID of the project
                     */
                    id: string;
                    /**
                     * Slug of the project
                     */
                    slug: string;
                    /**
                     * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                     */
                    source: string;
                    /**
                     * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                     */
                    sourceRoots: Array<string>;
                }>;
                /**
                 * ID of the repository
                 */
                id: string;
                /**
                 * Name of the repository, such as owner/name
                 */
                name: string;
                /**
                 * When the repository was added to Sentry (ISO 8601)
                 */
                dateCreated: string;
            };
            /**
             * Author of the commit: a Sentry user when the email matches one, otherwise the name and email from the commit
             */
            author?: {
                /**
                 * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                 */
                identities?: Array<{
                    /**
                     * SSO identity ID
                     */
                    id: string;
                    /**
                     * User's identifier at the auth provider
                     */
                    name: string;
                    /**
                     * Organization the auth provider belongs to
                     */
                    organization: {
                        /**
                         * Organization slug
                         */
                        slug: string;
                        /**
                         * Organization name
                         */
                        name: string;
                    };
                    /**
                     * Auth provider of the identity
                     */
                    provider: {
                        /**
                         * Auth provider key, such as google or saml2
                         */
                        id: string;
                        /**
                         * Display name of the auth provider
                         */
                        name: string;
                    };
                    /**
                     * When the identity was last verified by signing in through the auth provider
                     */
                    dateVerified: string;
                    /**
                     * When the identity was last synced from the auth provider
                     */
                    dateSynced: string;
                }>;
                /**
                 * User avatar
                 */
                avatar?: {
                    /**
                     * Avatar type
                     */
                    avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                    /**
                     * ID of the uploaded avatar image, or null
                     */
                    avatarUuid?: string | null;
                    /**
                     * URL of the avatar image, or null if none is set
                     */
                    avatarUrl?: string | null;
                };
                /**
                 * Two-factor authenticators of the user, without backup methods such as recovery codes
                 */
                authenticators?: Array<{
                    /**
                     * Authenticator ID
                     */
                    id: string;
                    /**
                     * Authenticator type, such as totp, sms, u2f or recovery
                     */
                    type: string;
                    /**
                     * Display name of the authenticator type
                     */
                    name: string;
                    /**
                     * When the authenticator was added
                     */
                    dateCreated: string;
                    /**
                     * When the authenticator was last used, or null
                     */
                    dateUsed: string | null;
                }>;
                /**
                 * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                 */
                canReset2fa?: boolean;
                /**
                 * User ID
                 */
                id: string;
                /**
                 * Display name: the user's name, or their email or username if no name is set
                 */
                name: string;
                /**
                 * Username
                 */
                username: string;
                /**
                 * Primary email address
                 */
                email: string;
                /**
                 * Gravatar URL for the primary email address
                 */
                avatarUrl: string;
                /**
                 * Whether the account is active
                 */
                isActive: boolean;
                /**
                 * Whether the account is suspended. Suspended users can't sign in
                 */
                isSuspended: boolean;
                /**
                 * Whether the user has a password set
                 */
                hasPasswordAuth: boolean;
                /**
                 * Whether the account is managed, which stops the user from changing their username, password and similar details
                 */
                isManaged: boolean;
                /**
                 * When the account was created
                 */
                dateJoined: string;
                /**
                 * When the user last signed in, or null
                 */
                lastLogin: string | null;
                /**
                 * Whether the user has two-factor authentication enabled
                 */
                has2fa: boolean;
                /**
                 * When the user was last active, or null
                 */
                lastActive: string | null;
                /**
                 * Whether the user is a superuser
                 */
                isSuperuser: boolean;
                /**
                 * Whether the user has staff status
                 */
                isStaff: boolean;
                /**
                 * Deprecated. Always an empty object
                 */
                experiments: {
                    [key: string]: string;
                };
                /**
                 * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                 */
                emails: Array<{
                    /**
                     * Email ID
                     */
                    id: string;
                    /**
                     * Email address
                     */
                    email: string;
                    /**
                     * Whether the email address is verified
                     */
                    is_verified: boolean;
                }>;
            } | {
                /**
                 * Commit author name
                 */
                name: string | null;
                /**
                 * Commit author email
                 */
                email: string;
            } | {
                [key: string]: unknown;
            };
        } | null;
        /**
         * Most recent deploy of the release
         */
        lastDeploy?: {
            /**
             * When the deploy started (ISO 8601)
             */
            dateStarted?: string | null;
            /**
             * URL of the deploy
             */
            url?: string | null;
            /**
             * ID of the deploy
             */
            id: string;
            /**
             * Environment the release was deployed to
             */
            environment: string;
            /**
             * When the deploy finished (ISO 8601)
             */
            dateFinished: string;
            /**
             * Name of the deploy
             */
            name: string | null;
        } | null;
        /**
         * Release status
         */
        status?: 'open' | 'archived';
        /**
         * Release URL
         */
        url?: string | null;
        /**
         * User agent of the client that created the release
         */
        userAgent?: string | null;
        /**
         * Version of the release
         */
        version?: string | null;
        /**
         * Parsed version information
         */
        versionInfo?: {
            /**
             * Human-readable version, such as 1.0.0 (123)
             */
            description?: string;
            /**
             * Package name parsed from the release version, such as com.example.app
             */
            package: string | null;
            /**
             * Parsed version: the raw string, plus major, minor, patch, pre, buildCode and components when it's a semantic version
             */
            version: {
                /**
                 * Major version
                 */
                major?: number;
                /**
                 * Minor version
                 */
                minor?: number;
                /**
                 * Patch version
                 */
                patch?: number;
                /**
                 * Pre-release identifier, such as rc1
                 */
                pre?: string | null;
                /**
                 * Build code, such as 123
                 */
                buildCode?: string | null;
                /**
                 * Number of version components given
                 */
                components?: number;
                /**
                 * Version string the release was created with
                 */
                raw: string;
            };
            /**
             * Build hash parsed from the release version
             */
            buildHash: string | null;
        } | null;
    } | null;
    projectSlug: string;
};
type OrganizationEventsFacetsResponse = Array<{
    key: string;
    topValues: Array<{
        name: string | null;
        value: number | string;
        count: number;
    }>;
}>;
type OrganizationEventsMetaResponse = {
    count: number;
};
type OrganizationEventsStatsResponse = {
    data: Array<unknown>;
    meta?: {
        [key: string]: unknown;
    };
    order?: number;
    isMetricsData?: boolean;
    isMetricsExtractedData?: boolean;
    confidence?: Array<unknown>;
    totals?: {
        [key: string]: unknown;
    };
    comparisonCount?: number;
    start?: number;
    end?: number;
} | {
    [key: string]: {
        data: Array<unknown>;
        meta?: {
            [key: string]: unknown;
        };
        order?: number;
        isMetricsData?: boolean;
        isMetricsExtractedData?: boolean;
        confidence?: Array<unknown>;
        totals?: {
            [key: string]: unknown;
        };
        comparisonCount?: number;
        start?: number;
        end?: number;
    };
};
type OrganizationIssueMetricsResponse = {
    timeseries: Array<{
        axis: string;
        groupBy: Array<string>;
        meta: {
            interval: number;
            isOther: boolean;
            order: number;
            valueType: string;
            valueUnit: string | null;
        };
        values: Array<{
            timestamp: number;
            value: number;
        }>;
    }>;
    meta: {
        /**
         * Dataset that was queried
         */
        dataset: string;
        /**
         * Start of the queried time range, in milliseconds since the Unix epoch
         */
        start: number;
        /**
         * End of the queried time range, in milliseconds since the Unix epoch
         */
        end: number;
        /**
         * Ingestion status for the data behind a response.
         */
        ingestion?: {
            /**
             * Ingestion status of the data: healthy, stalled, idle or unknown
             */
            status: string;
            /**
             * Measured ingestion delay in seconds
             */
            delaySeconds?: number;
            /**
             * Time through which the data is complete, as a Unix timestamp in milliseconds
             */
            completeThrough?: number;
        };
        /**
         * Whether this response reused rows from the incremental timeseries cache
         */
        isCached?: boolean;
    };
};
type OrganizationIssueTimeSeries = {
    /**
     * Metadata about the query
     */
    meta?: {
        /**
         * Dataset that was queried
         */
        dataset: string;
        /**
         * Start of the queried time range, in milliseconds since the Unix epoch
         */
        start: number;
        /**
         * End of the queried time range, in milliseconds since the Unix epoch
         */
        end: number;
        /**
         * Ingestion status for the data behind a response.
         */
        ingestion?: {
            /**
             * Ingestion status of the data: healthy, stalled, idle or unknown
             */
            status: string;
            /**
             * Measured ingestion delay in seconds
             */
            delaySeconds?: number;
            /**
             * Time through which the data is complete, as a Unix timestamp in milliseconds
             */
            completeThrough?: number;
        };
        /**
         * Whether this response reused rows from the incremental timeseries cache
         */
        isCached?: boolean;
    };
    /**
     * Series returned by the query, one per y-axis and group
     */
    timeSeries: Array<{
        /**
         * Buckets in the series, in time order
         */
        values: Array<{
            /**
             * Start of the bucket, in milliseconds since the Unix epoch
             */
            timestamp: number;
            /**
             * Value of the aggregate for this bucket, or null if there is no data
             */
            value: number | null;
            /**
             * Whether this bucket may hold incomplete data
             */
            incomplete: boolean;
            /**
             * Value of the aggregate for the same bucket in the comparison period
             */
            comparisonValue?: number | null;
            /**
             * Whether this value was filled in by a fill transformation
             */
            filled?: boolean;
            /**
             * Whether this value was produced by a smoothing transformation
             */
            smoothed?: boolean;
            /**
             * Whether the comparison value was filled in by a fill transformation
             */
            comparisonFilled?: boolean;
            /**
             * Whether the comparison value was produced by a smoothing transformation
             */
            comparisonSmoothed?: boolean;
            /**
             * Number of sampled rows that make up this bucket
             */
            sampleCount?: number;
            /**
             * Sampling rate of the data in this bucket, or null if the bucket has no data
             */
            sampleRate?: number | null;
            /**
             * Confidence in the extrapolated value: `low` or `high`
             */
            confidence?: 'low' | 'high' | null;
            /**
             * Why the bucket is incomplete: `NOT_ELAPSED`, `INGESTION_PENDING`, `OUTSIDE_RETENTION` or `EXCEEDS_QUERY_RANGE`
             */
            incompleteReason?: string;
        }>;
        /**
         * Aggregate this series plots, such as `count()`
         */
        yAxis: string;
        /**
         * Fields and values that identify this series when results are grouped
         */
        groupBy?: Array<{
            /**
             * Name of the field this series is grouped by
             */
            key: string;
            /**
             * Value of the grouped field for this series
             */
            value: string | number | null;
        }>;
        /**
         * Metadata about the series
         */
        meta: {
            /**
             * Position of this series among the top events series
             */
            order?: number;
            /**
             * Whether this series aggregates all events outside the top events
             */
            isOther?: boolean;
            /**
             * Unit of the values, such as `millisecond` or `byte`, or null if they have no unit
             */
            valueUnit: string | null;
            /**
             * Whether the query scanned the `full` data set or only a `partial` sample
             */
            dataScanned?: 'partial' | 'full';
            /**
             * Type of the values, such as `integer`, `duration` or `size`
             */
            valueType: string;
            /**
             * Width of each bucket, in milliseconds
             */
            interval: number;
        };
    }>;
};
/**
 * Conforming to the SCIM RFC, this represents a Sentry Org Member
 * as a SCIM user object.
 */
type OrganizationMemberScim = {
    /**
     * Always true when included. Sentry doesn't use this field, but SCIM expects it
     */
    active?: boolean;
    /**
     * SCIM schema URIs of the resource
     */
    schemas: Array<string>;
    /**
     * Organization member ID
     */
    id: string;
    /**
     * Email address of the member
     */
    userName: string;
    /**
     * Name of the member
     */
    name: {
        /**
         * Given name. Always N/A, because Sentry doesn't store it
         */
        givenName: string;
        /**
         * Family name. Always N/A, because Sentry doesn't store it
         */
        familyName: string;
    };
    /**
     * Email addresses of the member
     */
    emails: Array<{
        /**
         * Whether this is the primary email address. Always true
         */
        primary: boolean;
        /**
         * Email address
         */
        value: string;
        /**
         * Email type. Always work
         */
        type: string;
    }>;
    /**
     * SCIM resource metadata
     */
    meta: {
        /**
         * SCIM resource type, such as User or Group
         */
        resourceType: string;
    };
    /**
     * ID of the member's organization role
     */
    sentryOrgRole: string;
};
type OrganizationMetricsCompatibilityResponse = {
    incompatible_projects: Array<number>;
    compatible_projects: Array<number>;
};
type OrganizationMetricsCompatibilitySumsResponse = {
    sum: {
        metrics: number;
        metrics_null: number;
        metrics_unparam: number;
    };
};
type OrganizationMonitorCountResponse = {
    /**
     * Cron monitor counts by status
     */
    counts: {
        /**
         * Cron monitors that match the filters
         */
        total: number;
        /**
         * Cron monitors that aren't disabled
         */
        active: number;
        /**
         * Cron monitors that are disabled
         */
        disabled: number;
    };
};
type OrganizationNavLinksResponse = {
    /**
     * Pages the user can navigate to
     */
    links: Array<{
        /**
         * Click path to the page, section headers included, such as `Explore → Logs`. `<project>` and `<team>` stand for the project or team name
         */
        crumbs: string;
        /**
         * Page path without the organization, such as `/explore/logs/`. `{project_slug}` and `{team_slug}` stand for the project or team slug
         */
        path: string;
        /**
         * A condition the organization may not meet for the page to show, in words. Null when the page always shows
         */
        condition: string | null;
    }>;
    /**
     * The navigation's sections and the surfaces outside the sidebar
     */
    summary: {
        /**
         * Each navigation section's labels, the section header first
         */
        sections: {
            [key: string]: Array<string>;
        };
        /**
         * Titles of the Sentry-built dashboards, reached via Dashboards → Sentry Built rather than the sidebar
         */
        prebuiltDashboards: Array<string>;
        /**
         * Tabs inside the Explore → Traces view, not sidebar items
         */
        exploreTabs: Array<string>;
        /**
         * Feature flags the navigation references. A negated gate shows its item when the flag is off
         */
        flags: Array<{
            /**
             * Feature flag name
             */
            name: string;
            /**
             * Whether the organization has the flag
             */
            enabled: boolean;
        }>;
    };
};
type OrganizationProfilingChunkAttachmentsResponse = Array<{
    id: string;
    profilerId: string;
    chunkId: string;
    name: string;
    contentType: string | null;
    dateAdded: string;
}>;
type OrganizationReleaseAssemble = {
    /**
     * The SHA1 checksum of the assembled artifact bundle.
     */
    checksum: string;
    /**
     * The SHA1 checksums of the chunks the bundle is assembled from.
     */
    chunks: Array<string>;
};
type OrganizationReleaseTimeseriesResponse = Array<{
    version: string;
    date: string;
}>;
type OrganizationSamplingEffectiveSampleRateResponse = {
    eapEffectiveSampleRate: number | null;
};
type OrganizationTraceItemAttributeValidateBody = {
    /**
     * The attribute names to validate, between 1 and 100 per request.
     */
    attributes: Array<string>;
};
type OrganizationTraceItemMetricContextPut = {
    /**
     * The type of the metric. Inferred when omitted; required when the metric name is stored under more than one type.
     *
     * * `counter`
     * * `gauge`
     * * `distribution`
     */
    metricType?: 'counter' | 'gauge' | 'distribution';
    /**
     * A short description of what the metric measures.
     */
    brief: string;
    /**
     * Longer free-form notes about the metric. Omit to keep the stored value.
     */
    additionalContext?: string | null;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type PathMapping = {
    /**
     * A file path as it appears in a stack trace frame.
     */
    stack_path: string;
    /**
     * The URL of the same file in the connected source code repository.
     */
    source_url: string;
};
type Project = {
    /**
     * Counts of non-transaction events per interval over the requested stats period, as [timestamp, count] pairs. Only included when a stats period is requested
     */
    stats?: Array<Array<number>> | {
        [key: string]: number;
    };
    /**
     * Counts of transactions per interval over the requested stats period, as [timestamp, count] pairs. Only included when transaction stats are requested
     */
    transactionStats?: Array<Array<number>>;
    /**
     * Crash-free session rates for the current and previous stats period. Only included when session stats are requested
     */
    sessionStats?: {
        /**
         * Crash-free rate in the current period, as a percentage. Null when there's no session data
         */
        currentCrashFreeRate: number | null;
        /**
         * Crash-free rate in the previous period, as a percentage. Null when there's no session data
         */
        previousCrashFreeRate: number | null;
        /**
         * Whether the project has release health (session) data
         */
        hasHealthData: boolean;
    };
    /**
     * ID of the project
     */
    id: string;
    /**
     * Slug of the project
     */
    slug: string;
    /**
     * Name of the project
     */
    name: string;
    /**
     * Platform of the project
     */
    platform: string | null;
    /**
     * When the project was created (ISO 8601)
     */
    dateCreated: string;
    /**
     * Whether the requesting user bookmarked the project
     */
    isBookmarked: boolean;
    /**
     * Whether the requesting user is a member of a team with access to the project
     */
    isMember: boolean;
    /**
     * Features enabled for the project
     */
    features: Array<string>;
    /**
     * When the project received its first event (ISO 8601)
     */
    firstEvent: string | null;
    /**
     * Whether the project has sent transactions
     */
    firstTransactionEvent: boolean;
    /**
     * Scopes the requesting user has on the project through team membership and organization role
     */
    access: Array<string>;
    /**
     * Whether the requesting user has access to the project
     */
    hasAccess: boolean;
    /**
     * Whether the project has sent user feedback
     */
    hasFeedbacks: boolean;
    /**
     * Whether the project has sent feature flags
     */
    hasFlags: boolean;
    /**
     * Whether the project has sent an event with a minified stack trace
     */
    hasMinifiedStackTrace: boolean;
    /**
     * Whether the project has cron monitors
     */
    hasMonitors: boolean;
    /**
     * Whether the project has sent user feedback from the user feedback widget
     */
    hasNewFeedbacks: boolean;
    /**
     * Whether the project has sent profiles
     */
    hasProfiles: boolean;
    /**
     * Whether the project has sent replays
     */
    hasReplays: boolean;
    /**
     * Whether the project has sent sessions
     */
    hasSessions: boolean;
    /**
     * Whether the project has sent HTTP request spans used by Insights
     */
    hasInsightsHttp: boolean;
    /**
     * Whether the project has sent database spans used by Insights
     */
    hasInsightsDb: boolean;
    /**
     * Whether the project has sent asset spans used by Insights
     */
    hasInsightsAssets: boolean;
    /**
     * Whether the project has sent app start spans used by Insights
     */
    hasInsightsAppStart: boolean;
    /**
     * Whether the project has sent screen load spans used by Insights
     */
    hasInsightsScreenLoad: boolean;
    /**
     * Whether the project has sent web vitals spans used by Insights
     */
    hasInsightsVitals: boolean;
    /**
     * Whether the project has sent cache spans used by Insights
     */
    hasInsightsCaches: boolean;
    /**
     * Whether the project has sent queue spans used by Insights
     */
    hasInsightsQueues: boolean;
    /**
     * Whether the project has sent AI agent spans used by Insights
     */
    hasInsightsAgentMonitoring: boolean;
    /**
     * Whether the project has sent MCP spans used by Insights
     */
    hasInsightsMCP: boolean;
    /**
     * Whether the project has sent logs. Always true outside sentry.io
     */
    hasLogs: boolean;
    /**
     * Whether the project has sent trace metrics. Always true outside sentry.io
     */
    hasTraceMetrics: boolean;
    /**
     * Whether the project has sent spans with an AI conversation ID
     */
    hasAiConversations: boolean;
    /**
     * Whether this is the Sentry install's own internal project
     */
    isInternal: boolean;
    /**
     * Whether the project is public
     */
    isPublic: boolean;
    /**
     * Avatar of the project. Always a letter avatar
     */
    avatar: {
        /**
         * Avatar type
         */
        avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
        /**
         * ID of the uploaded avatar image, or null
         */
        avatarUuid?: string | null;
        /**
         * URL of the avatar image, or null if none is set
         */
        avatarUrl?: string | null;
    };
    /**
     * Hex color code for the project, derived from its slug unless set explicitly
     */
    color: string;
    /**
     * Status of the project: active, deleted, or unknown
     */
    status: string;
};
type ProjectPerformanceGeneralSettings = {
    /**
     * Whether to display images from real data, such as image resource previews.
     */
    enable_images?: boolean;
};
type ProjectPerformanceGeneralSettingsResponse = {
    enable_images: boolean;
};
type ProjectReleaseResponse = {
    /**
     * Version control reference, such as a commit SHA or tag
     */
    ref?: string | null;
    /**
     * Release URL
     */
    url?: string | null;
    /**
     * When the release went live (ISO 8601)
     */
    dateReleased?: string | null;
    /**
     * When the release was created (ISO 8601)
     */
    dateCreated?: string | null;
    /**
     * When the release started (ISO 8601)
     */
    dateStarted?: string | null;
    /**
     * Release owner
     */
    owner?: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * Most recent commit in the release
     */
    lastCommit?: {
        /**
         * Commit SHA
         */
        id: string;
        /**
         * Commit message
         */
        message: string | null;
        /**
         * When the commit was made (ISO 8601)
         */
        dateCreated: string;
        /**
         * Pull request the commit belongs to
         */
        pullRequest: {
            /**
             * Number or key of the pull request in the provider
             */
            id: string;
            /**
             * Title of the pull request
             */
            title: string | null;
            /**
             * Description of the pull request
             */
            message: string | null;
            /**
             * When Sentry recorded the pull request (ISO 8601)
             */
            dateCreated: string;
            /**
             * When the pull request was merged (ISO 8601). Null when it isn't merged
             */
            mergedAt: string | null;
            /**
             * State of the pull request: merged, open, closed, draft or unknown. Null when not known
             */
            status: 'merged' | 'open' | 'closed' | 'draft' | 'unknown' | null;
            /**
             * Repository of the pull request
             */
            repository: {
                /**
                 * URL of the repository
                 */
                url?: string | null;
                /**
                 * Provider of the repository, with its id and name
                 */
                provider?: {
                    [key: string]: string;
                };
                /**
                 * Status of the repository
                 */
                status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                /**
                 * ID of the repository's integration. Null for repositories added without an integration
                 */
                integrationId?: string | null;
                /**
                 * Identifier of the repository in the provider, such as owner/name
                 */
                externalSlug?: string | null;
                /**
                 * ID of the repository in the provider
                 */
                externalId?: string | null;
                /**
                 * Settings of the repository. Only set when expand includes settings. Null when it has none
                 */
                settings?: {
                    /**
                     * Whether AI code review is on for the repository
                     */
                    enabledCodeReview: boolean;
                    /**
                     * Pull request events that start a code review: on_new_commit or on_ready_for_review
                     */
                    codeReviewTriggers: Array<string>;
                } | null;
                /**
                 * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                 */
                projects?: Array<{
                    /**
                     * ID of the project
                     */
                    id: string;
                    /**
                     * Slug of the project
                     */
                    slug: string;
                    /**
                     * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                     */
                    source: string;
                    /**
                     * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                     */
                    sourceRoots: Array<string>;
                }>;
                /**
                 * ID of the repository
                 */
                id: string;
                /**
                 * Name of the repository, such as owner/name
                 */
                name: string;
                /**
                 * When the repository was added to Sentry (ISO 8601)
                 */
                dateCreated: string;
            };
            /**
             * Author of the pull request, or an empty object when it has none
             */
            author: {
                /**
                 * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                 */
                identities?: Array<{
                    /**
                     * SSO identity ID
                     */
                    id: string;
                    /**
                     * User's identifier at the auth provider
                     */
                    name: string;
                    /**
                     * Organization the auth provider belongs to
                     */
                    organization: {
                        /**
                         * Organization slug
                         */
                        slug: string;
                        /**
                         * Organization name
                         */
                        name: string;
                    };
                    /**
                     * Auth provider of the identity
                     */
                    provider: {
                        /**
                         * Auth provider key, such as google or saml2
                         */
                        id: string;
                        /**
                         * Display name of the auth provider
                         */
                        name: string;
                    };
                    /**
                     * When the identity was last verified by signing in through the auth provider
                     */
                    dateVerified: string;
                    /**
                     * When the identity was last synced from the auth provider
                     */
                    dateSynced: string;
                }>;
                /**
                 * User avatar
                 */
                avatar?: {
                    /**
                     * Avatar type
                     */
                    avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                    /**
                     * ID of the uploaded avatar image, or null
                     */
                    avatarUuid?: string | null;
                    /**
                     * URL of the avatar image, or null if none is set
                     */
                    avatarUrl?: string | null;
                };
                /**
                 * Two-factor authenticators of the user, without backup methods such as recovery codes
                 */
                authenticators?: Array<{
                    /**
                     * Authenticator ID
                     */
                    id: string;
                    /**
                     * Authenticator type, such as totp, sms, u2f or recovery
                     */
                    type: string;
                    /**
                     * Display name of the authenticator type
                     */
                    name: string;
                    /**
                     * When the authenticator was added
                     */
                    dateCreated: string;
                    /**
                     * When the authenticator was last used, or null
                     */
                    dateUsed: string | null;
                }>;
                /**
                 * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                 */
                canReset2fa?: boolean;
                /**
                 * User ID
                 */
                id: string;
                /**
                 * Display name: the user's name, or their email or username if no name is set
                 */
                name: string;
                /**
                 * Username
                 */
                username: string;
                /**
                 * Primary email address
                 */
                email: string;
                /**
                 * Gravatar URL for the primary email address
                 */
                avatarUrl: string;
                /**
                 * Whether the account is active
                 */
                isActive: boolean;
                /**
                 * Whether the account is suspended. Suspended users can't sign in
                 */
                isSuspended: boolean;
                /**
                 * Whether the user has a password set
                 */
                hasPasswordAuth: boolean;
                /**
                 * Whether the account is managed, which stops the user from changing their username, password and similar details
                 */
                isManaged: boolean;
                /**
                 * When the account was created
                 */
                dateJoined: string;
                /**
                 * When the user last signed in, or null
                 */
                lastLogin: string | null;
                /**
                 * Whether the user has two-factor authentication enabled
                 */
                has2fa: boolean;
                /**
                 * When the user was last active, or null
                 */
                lastActive: string | null;
                /**
                 * Whether the user is a superuser
                 */
                isSuperuser: boolean;
                /**
                 * Whether the user has staff status
                 */
                isStaff: boolean;
                /**
                 * Deprecated. Always an empty object
                 */
                experiments: {
                    [key: string]: string;
                };
                /**
                 * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                 */
                emails: Array<{
                    /**
                     * Email ID
                     */
                    id: string;
                    /**
                     * Email address
                     */
                    email: string;
                    /**
                     * Whether the email address is verified
                     */
                    is_verified: boolean;
                }>;
            } | {
                /**
                 * Commit author name
                 */
                name: string | null;
                /**
                 * Commit author email
                 */
                email: string;
            } | {
                [key: string]: unknown;
            };
            /**
             * URL of the pull request in the provider, or null when the provider can't build one
             */
            externalUrl: string | null;
        } | null;
        /**
         * How the commit was found as a suspect commit: via commit in release or via SCM integration. Empty for other commits
         */
        suspectCommitType: string;
        /**
         * Repository the commit belongs to
         */
        repository?: {
            /**
             * URL of the repository
             */
            url?: string | null;
            /**
             * Provider of the repository, with its id and name
             */
            provider?: {
                [key: string]: string;
            };
            /**
             * Status of the repository
             */
            status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
            /**
             * ID of the repository's integration. Null for repositories added without an integration
             */
            integrationId?: string | null;
            /**
             * Identifier of the repository in the provider, such as owner/name
             */
            externalSlug?: string | null;
            /**
             * ID of the repository in the provider
             */
            externalId?: string | null;
            /**
             * Settings of the repository. Only set when expand includes settings. Null when it has none
             */
            settings?: {
                /**
                 * Whether AI code review is on for the repository
                 */
                enabledCodeReview: boolean;
                /**
                 * Pull request events that start a code review: on_new_commit or on_ready_for_review
                 */
                codeReviewTriggers: Array<string>;
            } | null;
            /**
             * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
             */
            projects?: Array<{
                /**
                 * ID of the project
                 */
                id: string;
                /**
                 * Slug of the project
                 */
                slug: string;
                /**
                 * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                 */
                source: string;
                /**
                 * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                 */
                sourceRoots: Array<string>;
            }>;
            /**
             * ID of the repository
             */
            id: string;
            /**
             * Name of the repository, such as owner/name
             */
            name: string;
            /**
             * When the repository was added to Sentry (ISO 8601)
             */
            dateCreated: string;
        };
        /**
         * Author of the commit: a Sentry user when the email matches one, otherwise the name and email from the commit
         */
        author?: {
            /**
             * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
             */
            identities?: Array<{
                /**
                 * SSO identity ID
                 */
                id: string;
                /**
                 * User's identifier at the auth provider
                 */
                name: string;
                /**
                 * Organization the auth provider belongs to
                 */
                organization: {
                    /**
                     * Organization slug
                     */
                    slug: string;
                    /**
                     * Organization name
                     */
                    name: string;
                };
                /**
                 * Auth provider of the identity
                 */
                provider: {
                    /**
                     * Auth provider key, such as google or saml2
                     */
                    id: string;
                    /**
                     * Display name of the auth provider
                     */
                    name: string;
                };
                /**
                 * When the identity was last verified by signing in through the auth provider
                 */
                dateVerified: string;
                /**
                 * When the identity was last synced from the auth provider
                 */
                dateSynced: string;
            }>;
            /**
             * User avatar
             */
            avatar?: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Two-factor authenticators of the user, without backup methods such as recovery codes
             */
            authenticators?: Array<{
                /**
                 * Authenticator ID
                 */
                id: string;
                /**
                 * Authenticator type, such as totp, sms, u2f or recovery
                 */
                type: string;
                /**
                 * Display name of the authenticator type
                 */
                name: string;
                /**
                 * When the authenticator was added
                 */
                dateCreated: string;
                /**
                 * When the authenticator was last used, or null
                 */
                dateUsed: string | null;
            }>;
            /**
             * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
             */
            canReset2fa?: boolean;
            /**
             * User ID
             */
            id: string;
            /**
             * Display name: the user's name, or their email or username if no name is set
             */
            name: string;
            /**
             * Username
             */
            username: string;
            /**
             * Primary email address
             */
            email: string;
            /**
             * Gravatar URL for the primary email address
             */
            avatarUrl: string;
            /**
             * Whether the account is active
             */
            isActive: boolean;
            /**
             * Whether the account is suspended. Suspended users can't sign in
             */
            isSuspended: boolean;
            /**
             * Whether the user has a password set
             */
            hasPasswordAuth: boolean;
            /**
             * Whether the account is managed, which stops the user from changing their username, password and similar details
             */
            isManaged: boolean;
            /**
             * When the account was created
             */
            dateJoined: string;
            /**
             * When the user last signed in, or null
             */
            lastLogin: string | null;
            /**
             * Whether the user has two-factor authentication enabled
             */
            has2fa: boolean;
            /**
             * When the user was last active, or null
             */
            lastActive: string | null;
            /**
             * Whether the user is a superuser
             */
            isSuperuser: boolean;
            /**
             * Whether the user has staff status
             */
            isStaff: boolean;
            /**
             * Deprecated. Always an empty object
             */
            experiments: {
                [key: string]: string;
            };
            /**
             * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
             */
            emails: Array<{
                /**
                 * Email ID
                 */
                id: string;
                /**
                 * Email address
                 */
                email: string;
                /**
                 * Whether the email address is verified
                 */
                is_verified: boolean;
            }>;
        } | {
            /**
             * Commit author name
             */
            name: string | null;
            /**
             * Commit author email
             */
            email: string;
        } | {
            [key: string]: unknown;
        };
    } | null;
    /**
     * Most recent deploy of the release
     */
    lastDeploy?: {
        /**
         * When the deploy started (ISO 8601)
         */
        dateStarted?: string | null;
        /**
         * URL of the deploy
         */
        url?: string | null;
        /**
         * ID of the deploy
         */
        id: string;
        /**
         * Environment the release was deployed to
         */
        environment: string;
        /**
         * When the deploy finished (ISO 8601)
         */
        dateFinished: string;
        /**
         * Name of the deploy
         */
        name: string | null;
    } | null;
    /**
     * When the release received its first event (ISO 8601)
     */
    firstEvent?: string | null;
    /**
     * When the release received its most recent event (ISO 8601)
     */
    lastEvent?: string | null;
    /**
     * Session bounds and neighboring release versions in the current project, when a project is requested
     */
    currentProjectMeta?: {
        /**
         * Start of the release's sessions in the project (ISO 8601)
         */
        sessionsLowerBound?: string | null;
        /**
         * End of the release's sessions in the project (ISO 8601)
         */
        sessionsUpperBound?: string | null;
        /**
         * Version of the next release in the project
         */
        nextReleaseVersion?: string | null;
        /**
         * Version of the previous release in the project
         */
        prevReleaseVersion?: string | null;
        /**
         * Version of the first release in the project
         */
        firstReleaseVersion?: string | null;
        /**
         * Version of the latest release in the project
         */
        lastReleaseVersion?: string | null;
    } | null;
    /**
     * User agent of the client that created the release
     */
    userAgent?: string | null;
    /**
     * Adoption stage of the release in each project, keyed by project slug
     */
    adoptionStages?: {
        [key: string]: {
            /**
             * Adoption stage of the release
             */
            stage: 'adopted' | 'low_adoption' | 'replaced';
            /**
             * When the release was adopted (ISO 8601)
             */
            adopted: string | null;
            /**
             * When the release stopped being adopted (ISO 8601)
             */
            unadopted: string | null;
        };
    } | null;
    /**
     * Release ID
     */
    id: number;
    /**
     * Version of the release
     */
    version: string;
    /**
     * Number of new issues first seen in the release
     */
    newGroups: number;
    /**
     * Release status
     */
    status: 'open' | 'archived';
    /**
     * Shortened release version
     */
    shortVersion: string;
    /**
     * Parsed version information
     */
    versionInfo: {
        /**
         * Human-readable version, such as 1.0.0 (123)
         */
        description?: string;
        /**
         * Package name parsed from the release version, such as com.example.app
         */
        package: string | null;
        /**
         * Parsed version: the raw string, plus major, minor, patch, pre, buildCode and components when it's a semantic version
         */
        version: {
            /**
             * Major version
             */
            major?: number;
            /**
             * Minor version
             */
            minor?: number;
            /**
             * Patch version
             */
            patch?: number;
            /**
             * Pre-release identifier, such as rc1
             */
            pre?: string | null;
            /**
             * Build code, such as 123
             */
            buildCode?: string | null;
            /**
             * Number of version components given
             */
            components?: number;
            /**
             * Version string the release was created with
             */
            raw: string;
        };
        /**
         * Build hash parsed from the release version
         */
        buildHash: string | null;
    } | null;
    /**
     * Extra data stored on the release
     */
    data: {
        [key: string]: unknown;
    };
    /**
     * Number of commits in the release
     */
    commitCount: number;
    /**
     * Number of deploys of the release
     */
    deployCount: number;
    /**
     * Authors of the release's commits
     */
    authors: Array<{
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | {
        /**
         * Commit author name
         */
        name: string | null;
        /**
         * Commit author email
         */
        email: string;
    }>;
    /**
     * Projects in the release
     */
    projects: Array<{
        /**
         * Release health data for the project. Only included when health data is requested
         */
        healthData?: {
            /**
             * Median session duration in seconds
             */
            durationP50?: number | null;
            /**
             * 90th percentile session duration in seconds
             */
            durationP90?: number | null;
            /**
             * Percentage of users who didn't experience a crash
             */
            crashFreeUsers?: number | null;
            /**
             * Percentage of sessions that didn't crash
             */
            crashFreeSessions?: number | null;
            /**
             * Total number of users in the release
             */
            totalUsers?: number | null;
            /**
             * Number of users in the release over the last 24 hours
             */
            totalUsers24h?: number | null;
            /**
             * Number of users in the project over the last 24 hours
             */
            totalProjectUsers24h?: number | null;
            /**
             * Total number of sessions in the release
             */
            totalSessions?: number | null;
            /**
             * Number of sessions in the release over the last 24 hours
             */
            totalSessions24h?: number | null;
            /**
             * Number of sessions in the project over the last 24 hours
             */
            totalProjectSessions24h?: number | null;
            /**
             * Percentage of the project's users over the last 24 hours that were on the release
             */
            adoption?: number | null;
            /**
             * Percentage of the project's sessions over the last 24 hours that were on the release
             */
            sessionsAdoption?: number | null;
            /**
             * Number of crashed sessions
             */
            sessionsCrashed: number;
            /**
             * Number of sessions with errors
             */
            sessionsErrored: number;
            /**
             * Whether the release has session data
             */
            hasHealthData: boolean;
            /**
             * Session or user counts over time, keyed by stats period
             */
            stats: {
                [key: string]: Array<Array<number>>;
            };
        } | null;
        /**
         * When the release was released in the project (ISO 8601)
         */
        dateReleased?: string | null;
        /**
         * When the release was created (ISO 8601)
         */
        dateCreated?: string | null;
        /**
         * When work on the release started (ISO 8601)
         */
        dateStarted?: string | null;
        /**
         * ID of the project
         */
        id: number;
        /**
         * Slug of the project
         */
        slug: string;
        /**
         * Name of the project
         */
        name: string;
        /**
         * Platform of the project
         */
        platform: string | null;
        /**
         * Platforms of the project
         */
        platforms: Array<string> | null;
        /**
         * Whether the release has session data in the project
         */
        hasHealthData: boolean;
        /**
         * Number of new issues first seen in the release in the project
         */
        newGroups: number;
    }>;
};
type ProjectReleaseStats = {
    stats: Array<Array<number | {
        [key: string]: unknown;
    }>>;
    statTotals: {
        [key: string]: unknown;
    };
    usersBreakdown: Array<{
        date: string;
        totalUsers: number;
        crashFreeUsers: number | null;
        totalSessions: number;
        crashFreeSessions: number | null;
    }>;
};
type ProjectTransfer = {
    /**
     * The email of the organization owner to transfer the project to. Must be an owner of a different organization.
     */
    email: string;
};
type ProjectUserIssueRequest = {
    transaction: string;
    /**
     * * `web_vitals`
     */
    issueType: 'web_vitals';
    traceId?: string;
    timestamp?: string;
};
type ProjectUserIssueResponse = {
    event_id: string;
};
type PromptsActivity = {
    /**
     * The name of the feature prompt to update.
     */
    feature: string;
    /**
     * The new prompt status: `snoozed`, `dismissed`, or `visible`.
     *
     * * `snoozed`
     * * `dismissed`
     * * `visible`
     */
    status: 'snoozed' | 'dismissed' | 'visible';
};
type PromptsActivityResponse = {
    features: {
        [key: string]: unknown;
    };
    data?: {
        [key: string]: unknown;
    } | null;
};
type ProvideInputCommandValidator = {
    /**
     * Discriminator identifying this source or command variant.
     *
     * * `provide_input`
     */
    type: 'provide_input';
    /**
     * Investigation question. Supply prompt or timeRange, or both.
     */
    prompt?: string;
    /**
     * Optional timezone-aware ISO-8601 start and end timestamps; end must be after start.
     */
    timeRange?: InvestigationTimeRangeSchema;
};
type Query = {
    /**
     * The fields that can be requested for the query.
     */
    fields?: Array<string> | null;
    /**
     * How to order the query results. Must be something in the `field` list.
     */
    orderby?: string | null;
    /**
     * Columns to group results by.
     */
    groupby?: Array<string> | null;
    /**
     * Filters results by using [query syntax](/product/sentry-basics/search/).
     */
    query?: string | null;
    /**
     * The visualizations to be plotted on the chart.
     */
    visualize?: Array<Visualize> | null;
    /**
     * The visualizations to be plotted on the chart.
     */
    aggregateField?: Array<AggregateField> | null;
    /**
     * How to order the query results. Must be something in the `aggregateField` list, excluding equations.
     */
    aggregateOrderby?: string | null;
    /**
     * The mode of the query.
     *
     * * `samples`
     * * `aggregate`
     */
    mode: 'samples' | 'aggregate';
    /**
     * The metric configuration (only used for metrics dataset).
     */
    metric?: Metric | null;
    /**
     * Whether the query should be case insensitive.
     */
    caseInsensitive?: boolean;
};
type RankedAttributesResponse = {
    rankedAttributes: Array<{
        attributeName: string;
        cohort1: Array<{
            label: string;
            value: number;
        }> | null;
        cohort2: Array<{
            label: string;
            value: number;
        }> | null;
        order: {
            rrr: number;
        };
    }>;
    rankingInfo?: {
        function: string;
        value: number | string;
        above: boolean;
    };
    cohort1Total?: number;
    cohort2Total?: number;
};
type RegisteredNotebookWriter = {
    writerRunUuid: string;
};
type RegistrationValidator = {
    email: string;
    name: string;
    password: string;
    /**
     * * `Etc/GMT+12` - (UTC-1200) Etc/GMT+12
     * * `Etc/GMT+11` - (UTC-1100) Etc/GMT+11
     * * `Pacific/Midway` - (UTC-1100) Pacific/Midway
     * * `Pacific/Niue` - (UTC-1100) Pacific/Niue
     * * `Pacific/Pago_Pago` - (UTC-1100) Pacific/Pago_Pago
     * * `Pacific/Samoa` - (UTC-1100) Pacific/Samoa
     * * `US/Samoa` - (UTC-1100) US/Samoa
     * * `America/Adak` - (UTC-1000) America/Adak
     * * `America/Atka` - (UTC-1000) America/Atka
     * * `Etc/GMT+10` - (UTC-1000) Etc/GMT+10
     * * `HST` - (UTC-1000) HST
     * * `Pacific/Honolulu` - (UTC-1000) Pacific/Honolulu
     * * `Pacific/Johnston` - (UTC-1000) Pacific/Johnston
     * * `Pacific/Rarotonga` - (UTC-1000) Pacific/Rarotonga
     * * `Pacific/Tahiti` - (UTC-1000) Pacific/Tahiti
     * * `US/Aleutian` - (UTC-1000) US/Aleutian
     * * `US/Hawaii` - (UTC-1000) US/Hawaii
     * * `Pacific/Marquesas` - (UTC-0930) Pacific/Marquesas
     * * `America/Anchorage` - (UTC-0900) America/Anchorage
     * * `America/Juneau` - (UTC-0900) America/Juneau
     * * `America/Metlakatla` - (UTC-0900) America/Metlakatla
     * * `America/Nome` - (UTC-0900) America/Nome
     * * `America/Sitka` - (UTC-0900) America/Sitka
     * * `America/Yakutat` - (UTC-0900) America/Yakutat
     * * `Etc/GMT+9` - (UTC-0900) Etc/GMT+9
     * * `Pacific/Gambier` - (UTC-0900) Pacific/Gambier
     * * `US/Alaska` - (UTC-0900) US/Alaska
     * * `America/Ensenada` - (UTC-0800) America/Ensenada
     * * `America/Los_Angeles` - (UTC-0800) America/Los_Angeles
     * * `America/Santa_Isabel` - (UTC-0800) America/Santa_Isabel
     * * `America/Tijuana` - (UTC-0800) America/Tijuana
     * * `Etc/GMT+8` - (UTC-0800) Etc/GMT+8
     * * `Mexico/BajaNorte` - (UTC-0800) Mexico/BajaNorte
     * * `PST8PDT` - (UTC-0800) PST8PDT
     * * `Pacific/Pitcairn` - (UTC-0800) Pacific/Pitcairn
     * * `US/Pacific` - (UTC-0800) US/Pacific
     * * `America/Boise` - (UTC-0700) America/Boise
     * * `America/Cambridge_Bay` - (UTC-0700) America/Cambridge_Bay
     * * `America/Ciudad_Juarez` - (UTC-0700) America/Ciudad_Juarez
     * * `America/Creston` - (UTC-0700) America/Creston
     * * `America/Dawson` - (UTC-0700) America/Dawson
     * * `America/Dawson_Creek` - (UTC-0700) America/Dawson_Creek
     * * `America/Denver` - (UTC-0700) America/Denver
     * * `America/Fort_Nelson` - (UTC-0700) America/Fort_Nelson
     * * `America/Hermosillo` - (UTC-0700) America/Hermosillo
     * * `America/Mazatlan` - (UTC-0700) America/Mazatlan
     * * `America/Phoenix` - (UTC-0700) America/Phoenix
     * * `America/Shiprock` - (UTC-0700) America/Shiprock
     * * `America/Vancouver` - (UTC-0700) America/Vancouver
     * * `America/Whitehorse` - (UTC-0700) America/Whitehorse
     * * `Canada/Pacific` - (UTC-0700) Canada/Pacific
     * * `Canada/Yukon` - (UTC-0700) Canada/Yukon
     * * `Etc/GMT+7` - (UTC-0700) Etc/GMT+7
     * * `MST` - (UTC-0700) MST
     * * `MST7MDT` - (UTC-0700) MST7MDT
     * * `Mexico/BajaSur` - (UTC-0700) Mexico/BajaSur
     * * `Navajo` - (UTC-0700) Navajo
     * * `US/Arizona` - (UTC-0700) US/Arizona
     * * `US/Mountain` - (UTC-0700) US/Mountain
     * * `America/Bahia_Banderas` - (UTC-0600) America/Bahia_Banderas
     * * `America/Belize` - (UTC-0600) America/Belize
     * * `America/Chicago` - (UTC-0600) America/Chicago
     * * `America/Chihuahua` - (UTC-0600) America/Chihuahua
     * * `America/Costa_Rica` - (UTC-0600) America/Costa_Rica
     * * `America/Edmonton` - (UTC-0600) America/Edmonton
     * * `America/El_Salvador` - (UTC-0600) America/El_Salvador
     * * `America/Guatemala` - (UTC-0600) America/Guatemala
     * * `America/Indiana/Knox` - (UTC-0600) America/Indiana/Knox
     * * `America/Indiana/Tell_City` - (UTC-0600) America/Indiana/Tell_City
     * * `America/Inuvik` - (UTC-0600) America/Inuvik
     * * `America/Knox_IN` - (UTC-0600) America/Knox_IN
     * * `America/Managua` - (UTC-0600) America/Managua
     * * `America/Matamoros` - (UTC-0600) America/Matamoros
     * * `America/Menominee` - (UTC-0600) America/Menominee
     * * `America/Merida` - (UTC-0600) America/Merida
     * * `America/Mexico_City` - (UTC-0600) America/Mexico_City
     * * `America/Monterrey` - (UTC-0600) America/Monterrey
     * * `America/North_Dakota/Beulah` - (UTC-0600) America/North_Dakota/Beulah
     * * `America/North_Dakota/Center` - (UTC-0600) America/North_Dakota/Center
     * * `America/North_Dakota/New_Salem` - (UTC-0600) America/North_Dakota/New_Salem
     * * `America/Ojinaga` - (UTC-0600) America/Ojinaga
     * * `America/Rankin_Inlet` - (UTC-0600) America/Rankin_Inlet
     * * `America/Regina` - (UTC-0600) America/Regina
     * * `America/Resolute` - (UTC-0600) America/Resolute
     * * `America/Swift_Current` - (UTC-0600) America/Swift_Current
     * * `America/Tegucigalpa` - (UTC-0600) America/Tegucigalpa
     * * `America/Yellowknife` - (UTC-0600) America/Yellowknife
     * * `CST6CDT` - (UTC-0600) CST6CDT
     * * `Canada/Central` - (UTC-0600) Canada/Central
     * * `Canada/Mountain` - (UTC-0600) Canada/Mountain
     * * `Canada/Saskatchewan` - (UTC-0600) Canada/Saskatchewan
     * * `Etc/GMT+6` - (UTC-0600) Etc/GMT+6
     * * `Mexico/General` - (UTC-0600) Mexico/General
     * * `Pacific/Galapagos` - (UTC-0600) Pacific/Galapagos
     * * `US/Central` - (UTC-0600) US/Central
     * * `US/Indiana-Starke` - (UTC-0600) US/Indiana-Starke
     * * `America/Atikokan` - (UTC-0500) America/Atikokan
     * * `America/Bogota` - (UTC-0500) America/Bogota
     * * `America/Cancun` - (UTC-0500) America/Cancun
     * * `America/Cayman` - (UTC-0500) America/Cayman
     * * `America/Coral_Harbour` - (UTC-0500) America/Coral_Harbour
     * * `America/Detroit` - (UTC-0500) America/Detroit
     * * `America/Eirunepe` - (UTC-0500) America/Eirunepe
     * * `America/Fort_Wayne` - (UTC-0500) America/Fort_Wayne
     * * `America/Grand_Turk` - (UTC-0500) America/Grand_Turk
     * * `America/Guayaquil` - (UTC-0500) America/Guayaquil
     * * `America/Indiana/Indianapolis` - (UTC-0500) America/Indiana/Indianapolis
     * * `America/Indiana/Marengo` - (UTC-0500) America/Indiana/Marengo
     * * `America/Indiana/Petersburg` - (UTC-0500) America/Indiana/Petersburg
     * * `America/Indiana/Vevay` - (UTC-0500) America/Indiana/Vevay
     * * `America/Indiana/Vincennes` - (UTC-0500) America/Indiana/Vincennes
     * * `America/Indiana/Winamac` - (UTC-0500) America/Indiana/Winamac
     * * `America/Indianapolis` - (UTC-0500) America/Indianapolis
     * * `America/Iqaluit` - (UTC-0500) America/Iqaluit
     * * `America/Jamaica` - (UTC-0500) America/Jamaica
     * * `America/Kentucky/Louisville` - (UTC-0500) America/Kentucky/Louisville
     * * `America/Kentucky/Monticello` - (UTC-0500) America/Kentucky/Monticello
     * * `America/Lima` - (UTC-0500) America/Lima
     * * `America/Louisville` - (UTC-0500) America/Louisville
     * * `America/Montreal` - (UTC-0500) America/Montreal
     * * `America/Nassau` - (UTC-0500) America/Nassau
     * * `America/New_York` - (UTC-0500) America/New_York
     * * `America/Nipigon` - (UTC-0500) America/Nipigon
     * * `America/Panama` - (UTC-0500) America/Panama
     * * `America/Pangnirtung` - (UTC-0500) America/Pangnirtung
     * * `America/Port-au-Prince` - (UTC-0500) America/Port-au-Prince
     * * `America/Porto_Acre` - (UTC-0500) America/Porto_Acre
     * * `America/Rainy_River` - (UTC-0500) America/Rainy_River
     * * `America/Rio_Branco` - (UTC-0500) America/Rio_Branco
     * * `America/Thunder_Bay` - (UTC-0500) America/Thunder_Bay
     * * `America/Toronto` - (UTC-0500) America/Toronto
     * * `America/Winnipeg` - (UTC-0500) America/Winnipeg
     * * `Brazil/Acre` - (UTC-0500) Brazil/Acre
     * * `Canada/Eastern` - (UTC-0500) Canada/Eastern
     * * `Chile/EasterIsland` - (UTC-0500) Chile/EasterIsland
     * * `Cuba` - (UTC-0500) Cuba
     * * `EST` - (UTC-0500) EST
     * * `EST5EDT` - (UTC-0500) EST5EDT
     * * `Etc/GMT+5` - (UTC-0500) Etc/GMT+5
     * * `Jamaica` - (UTC-0500) Jamaica
     * * `Pacific/Easter` - (UTC-0500) Pacific/Easter
     * * `US/East-Indiana` - (UTC-0500) US/East-Indiana
     * * `US/Eastern` - (UTC-0500) US/Eastern
     * * `US/Michigan` - (UTC-0500) US/Michigan
     * * `America/Anguilla` - (UTC-0400) America/Anguilla
     * * `America/Antigua` - (UTC-0400) America/Antigua
     * * `America/Aruba` - (UTC-0400) America/Aruba
     * * `America/Barbados` - (UTC-0400) America/Barbados
     * * `America/Blanc-Sablon` - (UTC-0400) America/Blanc-Sablon
     * * `America/Boa_Vista` - (UTC-0400) America/Boa_Vista
     * * `America/Campo_Grande` - (UTC-0400) America/Campo_Grande
     * * `America/Caracas` - (UTC-0400) America/Caracas
     * * `America/Cuiaba` - (UTC-0400) America/Cuiaba
     * * `America/Curacao` - (UTC-0400) America/Curacao
     * * `America/Dominica` - (UTC-0400) America/Dominica
     * * `America/Glace_Bay` - (UTC-0400) America/Glace_Bay
     * * `America/Goose_Bay` - (UTC-0400) America/Goose_Bay
     * * `America/Grenada` - (UTC-0400) America/Grenada
     * * `America/Guadeloupe` - (UTC-0400) America/Guadeloupe
     * * `America/Guyana` - (UTC-0400) America/Guyana
     * * `America/Halifax` - (UTC-0400) America/Halifax
     * * `America/Havana` - (UTC-0400) America/Havana
     * * `America/Kralendijk` - (UTC-0400) America/Kralendijk
     * * `America/La_Paz` - (UTC-0400) America/La_Paz
     * * `America/Lower_Princes` - (UTC-0400) America/Lower_Princes
     * * `America/Manaus` - (UTC-0400) America/Manaus
     * * `America/Marigot` - (UTC-0400) America/Marigot
     * * `America/Martinique` - (UTC-0400) America/Martinique
     * * `America/Moncton` - (UTC-0400) America/Moncton
     * * `America/Montserrat` - (UTC-0400) America/Montserrat
     * * `America/Port_of_Spain` - (UTC-0400) America/Port_of_Spain
     * * `America/Porto_Velho` - (UTC-0400) America/Porto_Velho
     * * `America/Puerto_Rico` - (UTC-0400) America/Puerto_Rico
     * * `America/Santo_Domingo` - (UTC-0400) America/Santo_Domingo
     * * `America/St_Barthelemy` - (UTC-0400) America/St_Barthelemy
     * * `America/St_Kitts` - (UTC-0400) America/St_Kitts
     * * `America/St_Lucia` - (UTC-0400) America/St_Lucia
     * * `America/St_Thomas` - (UTC-0400) America/St_Thomas
     * * `America/St_Vincent` - (UTC-0400) America/St_Vincent
     * * `America/Thule` - (UTC-0400) America/Thule
     * * `America/Tortola` - (UTC-0400) America/Tortola
     * * `America/Virgin` - (UTC-0400) America/Virgin
     * * `Atlantic/Bermuda` - (UTC-0400) Atlantic/Bermuda
     * * `Brazil/West` - (UTC-0400) Brazil/West
     * * `Canada/Atlantic` - (UTC-0400) Canada/Atlantic
     * * `Etc/GMT+4` - (UTC-0400) Etc/GMT+4
     * * `America/St_Johns` - (UTC-0330) America/St_Johns
     * * `Canada/Newfoundland` - (UTC-0330) Canada/Newfoundland
     * * `America/Araguaina` - (UTC-0300) America/Araguaina
     * * `America/Argentina/Buenos_Aires` - (UTC-0300) America/Argentina/Buenos_Aires
     * * `America/Argentina/Catamarca` - (UTC-0300) America/Argentina/Catamarca
     * * `America/Argentina/ComodRivadavia` - (UTC-0300) America/Argentina/ComodRivadavia
     * * `America/Argentina/Cordoba` - (UTC-0300) America/Argentina/Cordoba
     * * `America/Argentina/Jujuy` - (UTC-0300) America/Argentina/Jujuy
     * * `America/Argentina/La_Rioja` - (UTC-0300) America/Argentina/La_Rioja
     * * `America/Argentina/Mendoza` - (UTC-0300) America/Argentina/Mendoza
     * * `America/Argentina/Rio_Gallegos` - (UTC-0300) America/Argentina/Rio_Gallegos
     * * `America/Argentina/Salta` - (UTC-0300) America/Argentina/Salta
     * * `America/Argentina/San_Juan` - (UTC-0300) America/Argentina/San_Juan
     * * `America/Argentina/San_Luis` - (UTC-0300) America/Argentina/San_Luis
     * * `America/Argentina/Tucuman` - (UTC-0300) America/Argentina/Tucuman
     * * `America/Argentina/Ushuaia` - (UTC-0300) America/Argentina/Ushuaia
     * * `America/Asuncion` - (UTC-0300) America/Asuncion
     * * `America/Bahia` - (UTC-0300) America/Bahia
     * * `America/Belem` - (UTC-0300) America/Belem
     * * `America/Buenos_Aires` - (UTC-0300) America/Buenos_Aires
     * * `America/Catamarca` - (UTC-0300) America/Catamarca
     * * `America/Cayenne` - (UTC-0300) America/Cayenne
     * * `America/Cordoba` - (UTC-0300) America/Cordoba
     * * `America/Coyhaique` - (UTC-0300) America/Coyhaique
     * * `America/Fortaleza` - (UTC-0300) America/Fortaleza
     * * `America/Jujuy` - (UTC-0300) America/Jujuy
     * * `America/Maceio` - (UTC-0300) America/Maceio
     * * `America/Mendoza` - (UTC-0300) America/Mendoza
     * * `America/Miquelon` - (UTC-0300) America/Miquelon
     * * `America/Montevideo` - (UTC-0300) America/Montevideo
     * * `America/Paramaribo` - (UTC-0300) America/Paramaribo
     * * `America/Punta_Arenas` - (UTC-0300) America/Punta_Arenas
     * * `America/Recife` - (UTC-0300) America/Recife
     * * `America/Rosario` - (UTC-0300) America/Rosario
     * * `America/Santarem` - (UTC-0300) America/Santarem
     * * `America/Santiago` - (UTC-0300) America/Santiago
     * * `America/Sao_Paulo` - (UTC-0300) America/Sao_Paulo
     * * `Antarctica/Palmer` - (UTC-0300) Antarctica/Palmer
     * * `Antarctica/Rothera` - (UTC-0300) Antarctica/Rothera
     * * `Atlantic/Stanley` - (UTC-0300) Atlantic/Stanley
     * * `Brazil/East` - (UTC-0300) Brazil/East
     * * `Chile/Continental` - (UTC-0300) Chile/Continental
     * * `Etc/GMT+3` - (UTC-0300) Etc/GMT+3
     * * `America/Godthab` - (UTC-0200) America/Godthab
     * * `America/Noronha` - (UTC-0200) America/Noronha
     * * `America/Nuuk` - (UTC-0200) America/Nuuk
     * * `America/Scoresbysund` - (UTC-0200) America/Scoresbysund
     * * `Atlantic/South_Georgia` - (UTC-0200) Atlantic/South_Georgia
     * * `Brazil/DeNoronha` - (UTC-0200) Brazil/DeNoronha
     * * `Etc/GMT+2` - (UTC-0200) Etc/GMT+2
     * * `Atlantic/Azores` - (UTC-0100) Atlantic/Azores
     * * `Atlantic/Cape_Verde` - (UTC-0100) Atlantic/Cape_Verde
     * * `Etc/GMT+1` - (UTC-0100) Etc/GMT+1
     * * `Africa/Abidjan` - (UTC+0000) Africa/Abidjan
     * * `Africa/Accra` - (UTC+0000) Africa/Accra
     * * `Africa/Bamako` - (UTC+0000) Africa/Bamako
     * * `Africa/Banjul` - (UTC+0000) Africa/Banjul
     * * `Africa/Bissau` - (UTC+0000) Africa/Bissau
     * * `Africa/Casablanca` - (UTC+0000) Africa/Casablanca
     * * `Africa/Conakry` - (UTC+0000) Africa/Conakry
     * * `Africa/Dakar` - (UTC+0000) Africa/Dakar
     * * `Africa/El_Aaiun` - (UTC+0000) Africa/El_Aaiun
     * * `Africa/Freetown` - (UTC+0000) Africa/Freetown
     * * `Africa/Lome` - (UTC+0000) Africa/Lome
     * * `Africa/Monrovia` - (UTC+0000) Africa/Monrovia
     * * `Africa/Nouakchott` - (UTC+0000) Africa/Nouakchott
     * * `Africa/Ouagadougou` - (UTC+0000) Africa/Ouagadougou
     * * `Africa/Sao_Tome` - (UTC+0000) Africa/Sao_Tome
     * * `Africa/Timbuktu` - (UTC+0000) Africa/Timbuktu
     * * `America/Danmarkshavn` - (UTC+0000) America/Danmarkshavn
     * * `Antarctica/Troll` - (UTC+0000) Antarctica/Troll
     * * `Atlantic/Canary` - (UTC+0000) Atlantic/Canary
     * * `Atlantic/Faeroe` - (UTC+0000) Atlantic/Faeroe
     * * `Atlantic/Faroe` - (UTC+0000) Atlantic/Faroe
     * * `Atlantic/Madeira` - (UTC+0000) Atlantic/Madeira
     * * `Atlantic/Reykjavik` - (UTC+0000) Atlantic/Reykjavik
     * * `Atlantic/St_Helena` - (UTC+0000) Atlantic/St_Helena
     * * `Eire` - (UTC+0000) Eire
     * * `Etc/GMT` - (UTC+0000) Etc/GMT
     * * `Etc/GMT+0` - (UTC+0000) Etc/GMT+0
     * * `Etc/GMT-0` - (UTC+0000) Etc/GMT-0
     * * `Etc/GMT0` - (UTC+0000) Etc/GMT0
     * * `Etc/Greenwich` - (UTC+0000) Etc/Greenwich
     * * `Etc/UCT` - (UTC+0000) Etc/UCT
     * * `Etc/UTC` - (UTC+0000) Etc/UTC
     * * `Etc/Universal` - (UTC+0000) Etc/Universal
     * * `Etc/Zulu` - (UTC+0000) Etc/Zulu
     * * `Europe/Belfast` - (UTC+0000) Europe/Belfast
     * * `Europe/Dublin` - (UTC+0000) Europe/Dublin
     * * `Europe/Guernsey` - (UTC+0000) Europe/Guernsey
     * * `Europe/Isle_of_Man` - (UTC+0000) Europe/Isle_of_Man
     * * `Europe/Jersey` - (UTC+0000) Europe/Jersey
     * * `Europe/Lisbon` - (UTC+0000) Europe/Lisbon
     * * `Europe/London` - (UTC+0000) Europe/London
     * * `GB` - (UTC+0000) GB
     * * `GB-Eire` - (UTC+0000) GB-Eire
     * * `GMT` - (UTC+0000) GMT
     * * `GMT+0` - (UTC+0000) GMT+0
     * * `GMT-0` - (UTC+0000) GMT-0
     * * `GMT0` - (UTC+0000) GMT0
     * * `Greenwich` - (UTC+0000) Greenwich
     * * `Iceland` - (UTC+0000) Iceland
     * * `Portugal` - (UTC+0000) Portugal
     * * `UCT` - (UTC+0000) UCT
     * * `UTC` - (UTC+0000) UTC
     * * `Universal` - (UTC+0000) Universal
     * * `WET` - (UTC+0000) WET
     * * `Zulu` - (UTC+0000) Zulu
     * * `localtime` - (UTC+0000) localtime
     * * `Africa/Algiers` - (UTC+0100) Africa/Algiers
     * * `Africa/Bangui` - (UTC+0100) Africa/Bangui
     * * `Africa/Brazzaville` - (UTC+0100) Africa/Brazzaville
     * * `Africa/Ceuta` - (UTC+0100) Africa/Ceuta
     * * `Africa/Douala` - (UTC+0100) Africa/Douala
     * * `Africa/Kinshasa` - (UTC+0100) Africa/Kinshasa
     * * `Africa/Lagos` - (UTC+0100) Africa/Lagos
     * * `Africa/Libreville` - (UTC+0100) Africa/Libreville
     * * `Africa/Luanda` - (UTC+0100) Africa/Luanda
     * * `Africa/Malabo` - (UTC+0100) Africa/Malabo
     * * `Africa/Ndjamena` - (UTC+0100) Africa/Ndjamena
     * * `Africa/Niamey` - (UTC+0100) Africa/Niamey
     * * `Africa/Porto-Novo` - (UTC+0100) Africa/Porto-Novo
     * * `Africa/Tunis` - (UTC+0100) Africa/Tunis
     * * `Arctic/Longyearbyen` - (UTC+0100) Arctic/Longyearbyen
     * * `Atlantic/Jan_Mayen` - (UTC+0100) Atlantic/Jan_Mayen
     * * `CET` - (UTC+0100) CET
     * * `Etc/GMT-1` - (UTC+0100) Etc/GMT-1
     * * `Europe/Amsterdam` - (UTC+0100) Europe/Amsterdam
     * * `Europe/Andorra` - (UTC+0100) Europe/Andorra
     * * `Europe/Belgrade` - (UTC+0100) Europe/Belgrade
     * * `Europe/Berlin` - (UTC+0100) Europe/Berlin
     * * `Europe/Bratislava` - (UTC+0100) Europe/Bratislava
     * * `Europe/Brussels` - (UTC+0100) Europe/Brussels
     * * `Europe/Budapest` - (UTC+0100) Europe/Budapest
     * * `Europe/Busingen` - (UTC+0100) Europe/Busingen
     * * `Europe/Copenhagen` - (UTC+0100) Europe/Copenhagen
     * * `Europe/Gibraltar` - (UTC+0100) Europe/Gibraltar
     * * `Europe/Ljubljana` - (UTC+0100) Europe/Ljubljana
     * * `Europe/Luxembourg` - (UTC+0100) Europe/Luxembourg
     * * `Europe/Madrid` - (UTC+0100) Europe/Madrid
     * * `Europe/Malta` - (UTC+0100) Europe/Malta
     * * `Europe/Monaco` - (UTC+0100) Europe/Monaco
     * * `Europe/Oslo` - (UTC+0100) Europe/Oslo
     * * `Europe/Paris` - (UTC+0100) Europe/Paris
     * * `Europe/Podgorica` - (UTC+0100) Europe/Podgorica
     * * `Europe/Prague` - (UTC+0100) Europe/Prague
     * * `Europe/Rome` - (UTC+0100) Europe/Rome
     * * `Europe/San_Marino` - (UTC+0100) Europe/San_Marino
     * * `Europe/Sarajevo` - (UTC+0100) Europe/Sarajevo
     * * `Europe/Skopje` - (UTC+0100) Europe/Skopje
     * * `Europe/Stockholm` - (UTC+0100) Europe/Stockholm
     * * `Europe/Tirane` - (UTC+0100) Europe/Tirane
     * * `Europe/Vaduz` - (UTC+0100) Europe/Vaduz
     * * `Europe/Vatican` - (UTC+0100) Europe/Vatican
     * * `Europe/Vienna` - (UTC+0100) Europe/Vienna
     * * `Europe/Warsaw` - (UTC+0100) Europe/Warsaw
     * * `Europe/Zagreb` - (UTC+0100) Europe/Zagreb
     * * `Europe/Zurich` - (UTC+0100) Europe/Zurich
     * * `MET` - (UTC+0100) MET
     * * `Poland` - (UTC+0100) Poland
     * * `Africa/Blantyre` - (UTC+0200) Africa/Blantyre
     * * `Africa/Bujumbura` - (UTC+0200) Africa/Bujumbura
     * * `Africa/Cairo` - (UTC+0200) Africa/Cairo
     * * `Africa/Gaborone` - (UTC+0200) Africa/Gaborone
     * * `Africa/Harare` - (UTC+0200) Africa/Harare
     * * `Africa/Johannesburg` - (UTC+0200) Africa/Johannesburg
     * * `Africa/Juba` - (UTC+0200) Africa/Juba
     * * `Africa/Khartoum` - (UTC+0200) Africa/Khartoum
     * * `Africa/Kigali` - (UTC+0200) Africa/Kigali
     * * `Africa/Lubumbashi` - (UTC+0200) Africa/Lubumbashi
     * * `Africa/Lusaka` - (UTC+0200) Africa/Lusaka
     * * `Africa/Maputo` - (UTC+0200) Africa/Maputo
     * * `Africa/Maseru` - (UTC+0200) Africa/Maseru
     * * `Africa/Mbabane` - (UTC+0200) Africa/Mbabane
     * * `Africa/Tripoli` - (UTC+0200) Africa/Tripoli
     * * `Africa/Windhoek` - (UTC+0200) Africa/Windhoek
     * * `Asia/Beirut` - (UTC+0200) Asia/Beirut
     * * `Asia/Famagusta` - (UTC+0200) Asia/Famagusta
     * * `Asia/Gaza` - (UTC+0200) Asia/Gaza
     * * `Asia/Hebron` - (UTC+0200) Asia/Hebron
     * * `Asia/Jerusalem` - (UTC+0200) Asia/Jerusalem
     * * `Asia/Nicosia` - (UTC+0200) Asia/Nicosia
     * * `Asia/Tel_Aviv` - (UTC+0200) Asia/Tel_Aviv
     * * `EET` - (UTC+0200) EET
     * * `Egypt` - (UTC+0200) Egypt
     * * `Etc/GMT-2` - (UTC+0200) Etc/GMT-2
     * * `Europe/Athens` - (UTC+0200) Europe/Athens
     * * `Europe/Bucharest` - (UTC+0200) Europe/Bucharest
     * * `Europe/Chisinau` - (UTC+0200) Europe/Chisinau
     * * `Europe/Helsinki` - (UTC+0200) Europe/Helsinki
     * * `Europe/Kaliningrad` - (UTC+0200) Europe/Kaliningrad
     * * `Europe/Kiev` - (UTC+0200) Europe/Kiev
     * * `Europe/Kyiv` - (UTC+0200) Europe/Kyiv
     * * `Europe/Mariehamn` - (UTC+0200) Europe/Mariehamn
     * * `Europe/Nicosia` - (UTC+0200) Europe/Nicosia
     * * `Europe/Riga` - (UTC+0200) Europe/Riga
     * * `Europe/Sofia` - (UTC+0200) Europe/Sofia
     * * `Europe/Tallinn` - (UTC+0200) Europe/Tallinn
     * * `Europe/Tiraspol` - (UTC+0200) Europe/Tiraspol
     * * `Europe/Uzhgorod` - (UTC+0200) Europe/Uzhgorod
     * * `Europe/Vilnius` - (UTC+0200) Europe/Vilnius
     * * `Europe/Zaporozhye` - (UTC+0200) Europe/Zaporozhye
     * * `Israel` - (UTC+0200) Israel
     * * `Libya` - (UTC+0200) Libya
     * * `Africa/Addis_Ababa` - (UTC+0300) Africa/Addis_Ababa
     * * `Africa/Asmara` - (UTC+0300) Africa/Asmara
     * * `Africa/Asmera` - (UTC+0300) Africa/Asmera
     * * `Africa/Dar_es_Salaam` - (UTC+0300) Africa/Dar_es_Salaam
     * * `Africa/Djibouti` - (UTC+0300) Africa/Djibouti
     * * `Africa/Kampala` - (UTC+0300) Africa/Kampala
     * * `Africa/Mogadishu` - (UTC+0300) Africa/Mogadishu
     * * `Africa/Nairobi` - (UTC+0300) Africa/Nairobi
     * * `Antarctica/Syowa` - (UTC+0300) Antarctica/Syowa
     * * `Asia/Aden` - (UTC+0300) Asia/Aden
     * * `Asia/Amman` - (UTC+0300) Asia/Amman
     * * `Asia/Baghdad` - (UTC+0300) Asia/Baghdad
     * * `Asia/Bahrain` - (UTC+0300) Asia/Bahrain
     * * `Asia/Damascus` - (UTC+0300) Asia/Damascus
     * * `Asia/Istanbul` - (UTC+0300) Asia/Istanbul
     * * `Asia/Kuwait` - (UTC+0300) Asia/Kuwait
     * * `Asia/Qatar` - (UTC+0300) Asia/Qatar
     * * `Asia/Riyadh` - (UTC+0300) Asia/Riyadh
     * * `Etc/GMT-3` - (UTC+0300) Etc/GMT-3
     * * `Europe/Istanbul` - (UTC+0300) Europe/Istanbul
     * * `Europe/Kirov` - (UTC+0300) Europe/Kirov
     * * `Europe/Minsk` - (UTC+0300) Europe/Minsk
     * * `Europe/Moscow` - (UTC+0300) Europe/Moscow
     * * `Europe/Simferopol` - (UTC+0300) Europe/Simferopol
     * * `Europe/Volgograd` - (UTC+0300) Europe/Volgograd
     * * `Indian/Antananarivo` - (UTC+0300) Indian/Antananarivo
     * * `Indian/Comoro` - (UTC+0300) Indian/Comoro
     * * `Indian/Mayotte` - (UTC+0300) Indian/Mayotte
     * * `Turkey` - (UTC+0300) Turkey
     * * `W-SU` - (UTC+0300) W-SU
     * * `Asia/Tehran` - (UTC+0330) Asia/Tehran
     * * `Iran` - (UTC+0330) Iran
     * * `Asia/Baku` - (UTC+0400) Asia/Baku
     * * `Asia/Dubai` - (UTC+0400) Asia/Dubai
     * * `Asia/Muscat` - (UTC+0400) Asia/Muscat
     * * `Asia/Tbilisi` - (UTC+0400) Asia/Tbilisi
     * * `Asia/Yerevan` - (UTC+0400) Asia/Yerevan
     * * `Etc/GMT-4` - (UTC+0400) Etc/GMT-4
     * * `Europe/Astrakhan` - (UTC+0400) Europe/Astrakhan
     * * `Europe/Samara` - (UTC+0400) Europe/Samara
     * * `Europe/Saratov` - (UTC+0400) Europe/Saratov
     * * `Europe/Ulyanovsk` - (UTC+0400) Europe/Ulyanovsk
     * * `Indian/Mahe` - (UTC+0400) Indian/Mahe
     * * `Indian/Mauritius` - (UTC+0400) Indian/Mauritius
     * * `Indian/Reunion` - (UTC+0400) Indian/Reunion
     * * `Asia/Kabul` - (UTC+0430) Asia/Kabul
     * * `Antarctica/Mawson` - (UTC+0500) Antarctica/Mawson
     * * `Antarctica/Vostok` - (UTC+0500) Antarctica/Vostok
     * * `Asia/Almaty` - (UTC+0500) Asia/Almaty
     * * `Asia/Aqtau` - (UTC+0500) Asia/Aqtau
     * * `Asia/Aqtobe` - (UTC+0500) Asia/Aqtobe
     * * `Asia/Ashgabat` - (UTC+0500) Asia/Ashgabat
     * * `Asia/Ashkhabad` - (UTC+0500) Asia/Ashkhabad
     * * `Asia/Atyrau` - (UTC+0500) Asia/Atyrau
     * * `Asia/Dushanbe` - (UTC+0500) Asia/Dushanbe
     * * `Asia/Karachi` - (UTC+0500) Asia/Karachi
     * * `Asia/Oral` - (UTC+0500) Asia/Oral
     * * `Asia/Qostanay` - (UTC+0500) Asia/Qostanay
     * * `Asia/Qyzylorda` - (UTC+0500) Asia/Qyzylorda
     * * `Asia/Samarkand` - (UTC+0500) Asia/Samarkand
     * * `Asia/Tashkent` - (UTC+0500) Asia/Tashkent
     * * `Asia/Yekaterinburg` - (UTC+0500) Asia/Yekaterinburg
     * * `Etc/GMT-5` - (UTC+0500) Etc/GMT-5
     * * `Indian/Kerguelen` - (UTC+0500) Indian/Kerguelen
     * * `Indian/Maldives` - (UTC+0500) Indian/Maldives
     * * `Asia/Calcutta` - (UTC+0530) Asia/Calcutta
     * * `Asia/Colombo` - (UTC+0530) Asia/Colombo
     * * `Asia/Kolkata` - (UTC+0530) Asia/Kolkata
     * * `Asia/Kathmandu` - (UTC+0545) Asia/Kathmandu
     * * `Asia/Katmandu` - (UTC+0545) Asia/Katmandu
     * * `Asia/Bishkek` - (UTC+0600) Asia/Bishkek
     * * `Asia/Dacca` - (UTC+0600) Asia/Dacca
     * * `Asia/Dhaka` - (UTC+0600) Asia/Dhaka
     * * `Asia/Kashgar` - (UTC+0600) Asia/Kashgar
     * * `Asia/Omsk` - (UTC+0600) Asia/Omsk
     * * `Asia/Thimbu` - (UTC+0600) Asia/Thimbu
     * * `Asia/Thimphu` - (UTC+0600) Asia/Thimphu
     * * `Asia/Urumqi` - (UTC+0600) Asia/Urumqi
     * * `Etc/GMT-6` - (UTC+0600) Etc/GMT-6
     * * `Indian/Chagos` - (UTC+0600) Indian/Chagos
     * * `Asia/Rangoon` - (UTC+0630) Asia/Rangoon
     * * `Asia/Yangon` - (UTC+0630) Asia/Yangon
     * * `Indian/Cocos` - (UTC+0630) Indian/Cocos
     * * `Antarctica/Davis` - (UTC+0700) Antarctica/Davis
     * * `Asia/Bangkok` - (UTC+0700) Asia/Bangkok
     * * `Asia/Barnaul` - (UTC+0700) Asia/Barnaul
     * * `Asia/Ho_Chi_Minh` - (UTC+0700) Asia/Ho_Chi_Minh
     * * `Asia/Hovd` - (UTC+0700) Asia/Hovd
     * * `Asia/Jakarta` - (UTC+0700) Asia/Jakarta
     * * `Asia/Krasnoyarsk` - (UTC+0700) Asia/Krasnoyarsk
     * * `Asia/Novokuznetsk` - (UTC+0700) Asia/Novokuznetsk
     * * `Asia/Novosibirsk` - (UTC+0700) Asia/Novosibirsk
     * * `Asia/Phnom_Penh` - (UTC+0700) Asia/Phnom_Penh
     * * `Asia/Pontianak` - (UTC+0700) Asia/Pontianak
     * * `Asia/Saigon` - (UTC+0700) Asia/Saigon
     * * `Asia/Tomsk` - (UTC+0700) Asia/Tomsk
     * * `Asia/Vientiane` - (UTC+0700) Asia/Vientiane
     * * `Etc/GMT-7` - (UTC+0700) Etc/GMT-7
     * * `Indian/Christmas` - (UTC+0700) Indian/Christmas
     * * `Antarctica/Casey` - (UTC+0800) Antarctica/Casey
     * * `Asia/Brunei` - (UTC+0800) Asia/Brunei
     * * `Asia/Choibalsan` - (UTC+0800) Asia/Choibalsan
     * * `Asia/Chongqing` - (UTC+0800) Asia/Chongqing
     * * `Asia/Chungking` - (UTC+0800) Asia/Chungking
     * * `Asia/Harbin` - (UTC+0800) Asia/Harbin
     * * `Asia/Hong_Kong` - (UTC+0800) Asia/Hong_Kong
     * * `Asia/Irkutsk` - (UTC+0800) Asia/Irkutsk
     * * `Asia/Kuala_Lumpur` - (UTC+0800) Asia/Kuala_Lumpur
     * * `Asia/Kuching` - (UTC+0800) Asia/Kuching
     * * `Asia/Macao` - (UTC+0800) Asia/Macao
     * * `Asia/Macau` - (UTC+0800) Asia/Macau
     * * `Asia/Makassar` - (UTC+0800) Asia/Makassar
     * * `Asia/Manila` - (UTC+0800) Asia/Manila
     * * `Asia/Shanghai` - (UTC+0800) Asia/Shanghai
     * * `Asia/Singapore` - (UTC+0800) Asia/Singapore
     * * `Asia/Taipei` - (UTC+0800) Asia/Taipei
     * * `Asia/Ujung_Pandang` - (UTC+0800) Asia/Ujung_Pandang
     * * `Asia/Ulaanbaatar` - (UTC+0800) Asia/Ulaanbaatar
     * * `Asia/Ulan_Bator` - (UTC+0800) Asia/Ulan_Bator
     * * `Australia/Perth` - (UTC+0800) Australia/Perth
     * * `Australia/West` - (UTC+0800) Australia/West
     * * `Etc/GMT-8` - (UTC+0800) Etc/GMT-8
     * * `Hongkong` - (UTC+0800) Hongkong
     * * `PRC` - (UTC+0800) PRC
     * * `ROC` - (UTC+0800) ROC
     * * `Singapore` - (UTC+0800) Singapore
     * * `Australia/Eucla` - (UTC+0845) Australia/Eucla
     * * `Asia/Chita` - (UTC+0900) Asia/Chita
     * * `Asia/Dili` - (UTC+0900) Asia/Dili
     * * `Asia/Jayapura` - (UTC+0900) Asia/Jayapura
     * * `Asia/Khandyga` - (UTC+0900) Asia/Khandyga
     * * `Asia/Pyongyang` - (UTC+0900) Asia/Pyongyang
     * * `Asia/Seoul` - (UTC+0900) Asia/Seoul
     * * `Asia/Tokyo` - (UTC+0900) Asia/Tokyo
     * * `Asia/Yakutsk` - (UTC+0900) Asia/Yakutsk
     * * `Etc/GMT-9` - (UTC+0900) Etc/GMT-9
     * * `Japan` - (UTC+0900) Japan
     * * `Pacific/Palau` - (UTC+0900) Pacific/Palau
     * * `ROK` - (UTC+0900) ROK
     * * `Australia/Darwin` - (UTC+0930) Australia/Darwin
     * * `Australia/North` - (UTC+0930) Australia/North
     * * `Antarctica/DumontDUrville` - (UTC+1000) Antarctica/DumontDUrville
     * * `Asia/Ust-Nera` - (UTC+1000) Asia/Ust-Nera
     * * `Asia/Vladivostok` - (UTC+1000) Asia/Vladivostok
     * * `Australia/Brisbane` - (UTC+1000) Australia/Brisbane
     * * `Australia/Lindeman` - (UTC+1000) Australia/Lindeman
     * * `Australia/Queensland` - (UTC+1000) Australia/Queensland
     * * `Etc/GMT-10` - (UTC+1000) Etc/GMT-10
     * * `Pacific/Chuuk` - (UTC+1000) Pacific/Chuuk
     * * `Pacific/Guam` - (UTC+1000) Pacific/Guam
     * * `Pacific/Port_Moresby` - (UTC+1000) Pacific/Port_Moresby
     * * `Pacific/Saipan` - (UTC+1000) Pacific/Saipan
     * * `Pacific/Truk` - (UTC+1000) Pacific/Truk
     * * `Pacific/Yap` - (UTC+1000) Pacific/Yap
     * * `Australia/Adelaide` - (UTC+1030) Australia/Adelaide
     * * `Australia/Broken_Hill` - (UTC+1030) Australia/Broken_Hill
     * * `Australia/South` - (UTC+1030) Australia/South
     * * `Australia/Yancowinna` - (UTC+1030) Australia/Yancowinna
     * * `Antarctica/Macquarie` - (UTC+1100) Antarctica/Macquarie
     * * `Asia/Magadan` - (UTC+1100) Asia/Magadan
     * * `Asia/Sakhalin` - (UTC+1100) Asia/Sakhalin
     * * `Asia/Srednekolymsk` - (UTC+1100) Asia/Srednekolymsk
     * * `Australia/ACT` - (UTC+1100) Australia/ACT
     * * `Australia/Canberra` - (UTC+1100) Australia/Canberra
     * * `Australia/Currie` - (UTC+1100) Australia/Currie
     * * `Australia/Hobart` - (UTC+1100) Australia/Hobart
     * * `Australia/LHI` - (UTC+1100) Australia/LHI
     * * `Australia/Lord_Howe` - (UTC+1100) Australia/Lord_Howe
     * * `Australia/Melbourne` - (UTC+1100) Australia/Melbourne
     * * `Australia/NSW` - (UTC+1100) Australia/NSW
     * * `Australia/Sydney` - (UTC+1100) Australia/Sydney
     * * `Australia/Tasmania` - (UTC+1100) Australia/Tasmania
     * * `Australia/Victoria` - (UTC+1100) Australia/Victoria
     * * `Etc/GMT-11` - (UTC+1100) Etc/GMT-11
     * * `Pacific/Bougainville` - (UTC+1100) Pacific/Bougainville
     * * `Pacific/Efate` - (UTC+1100) Pacific/Efate
     * * `Pacific/Guadalcanal` - (UTC+1100) Pacific/Guadalcanal
     * * `Pacific/Kosrae` - (UTC+1100) Pacific/Kosrae
     * * `Pacific/Noumea` - (UTC+1100) Pacific/Noumea
     * * `Pacific/Pohnpei` - (UTC+1100) Pacific/Pohnpei
     * * `Pacific/Ponape` - (UTC+1100) Pacific/Ponape
     * * `Asia/Anadyr` - (UTC+1200) Asia/Anadyr
     * * `Asia/Kamchatka` - (UTC+1200) Asia/Kamchatka
     * * `Etc/GMT-12` - (UTC+1200) Etc/GMT-12
     * * `Kwajalein` - (UTC+1200) Kwajalein
     * * `Pacific/Fiji` - (UTC+1200) Pacific/Fiji
     * * `Pacific/Funafuti` - (UTC+1200) Pacific/Funafuti
     * * `Pacific/Kwajalein` - (UTC+1200) Pacific/Kwajalein
     * * `Pacific/Majuro` - (UTC+1200) Pacific/Majuro
     * * `Pacific/Nauru` - (UTC+1200) Pacific/Nauru
     * * `Pacific/Norfolk` - (UTC+1200) Pacific/Norfolk
     * * `Pacific/Tarawa` - (UTC+1200) Pacific/Tarawa
     * * `Pacific/Wake` - (UTC+1200) Pacific/Wake
     * * `Pacific/Wallis` - (UTC+1200) Pacific/Wallis
     * * `Antarctica/McMurdo` - (UTC+1300) Antarctica/McMurdo
     * * `Antarctica/South_Pole` - (UTC+1300) Antarctica/South_Pole
     * * `Etc/GMT-13` - (UTC+1300) Etc/GMT-13
     * * `NZ` - (UTC+1300) NZ
     * * `Pacific/Apia` - (UTC+1300) Pacific/Apia
     * * `Pacific/Auckland` - (UTC+1300) Pacific/Auckland
     * * `Pacific/Enderbury` - (UTC+1300) Pacific/Enderbury
     * * `Pacific/Fakaofo` - (UTC+1300) Pacific/Fakaofo
     * * `Pacific/Kanton` - (UTC+1300) Pacific/Kanton
     * * `Pacific/Tongatapu` - (UTC+1300) Pacific/Tongatapu
     * * `NZ-CHAT` - (UTC+1345) NZ-CHAT
     * * `Pacific/Chatham` - (UTC+1345) Pacific/Chatham
     * * `Etc/GMT-14` - (UTC+1400) Etc/GMT-14
     * * `Pacific/Kiritimati` - (UTC+1400) Pacific/Kiritimati
     */
    timezone?: 'Etc/GMT+12' | 'Etc/GMT+11' | 'Pacific/Midway' | 'Pacific/Niue' | 'Pacific/Pago_Pago' | 'Pacific/Samoa' | 'US/Samoa' | 'America/Adak' | 'America/Atka' | 'Etc/GMT+10' | 'HST' | 'Pacific/Honolulu' | 'Pacific/Johnston' | 'Pacific/Rarotonga' | 'Pacific/Tahiti' | 'US/Aleutian' | 'US/Hawaii' | 'Pacific/Marquesas' | 'America/Anchorage' | 'America/Juneau' | 'America/Metlakatla' | 'America/Nome' | 'America/Sitka' | 'America/Yakutat' | 'Etc/GMT+9' | 'Pacific/Gambier' | 'US/Alaska' | 'America/Ensenada' | 'America/Los_Angeles' | 'America/Santa_Isabel' | 'America/Tijuana' | 'Etc/GMT+8' | 'Mexico/BajaNorte' | 'PST8PDT' | 'Pacific/Pitcairn' | 'US/Pacific' | 'America/Boise' | 'America/Cambridge_Bay' | 'America/Ciudad_Juarez' | 'America/Creston' | 'America/Dawson' | 'America/Dawson_Creek' | 'America/Denver' | 'America/Fort_Nelson' | 'America/Hermosillo' | 'America/Mazatlan' | 'America/Phoenix' | 'America/Shiprock' | 'America/Vancouver' | 'America/Whitehorse' | 'Canada/Pacific' | 'Canada/Yukon' | 'Etc/GMT+7' | 'MST' | 'MST7MDT' | 'Mexico/BajaSur' | 'Navajo' | 'US/Arizona' | 'US/Mountain' | 'America/Bahia_Banderas' | 'America/Belize' | 'America/Chicago' | 'America/Chihuahua' | 'America/Costa_Rica' | 'America/Edmonton' | 'America/El_Salvador' | 'America/Guatemala' | 'America/Indiana/Knox' | 'America/Indiana/Tell_City' | 'America/Inuvik' | 'America/Knox_IN' | 'America/Managua' | 'America/Matamoros' | 'America/Menominee' | 'America/Merida' | 'America/Mexico_City' | 'America/Monterrey' | 'America/North_Dakota/Beulah' | 'America/North_Dakota/Center' | 'America/North_Dakota/New_Salem' | 'America/Ojinaga' | 'America/Rankin_Inlet' | 'America/Regina' | 'America/Resolute' | 'America/Swift_Current' | 'America/Tegucigalpa' | 'America/Yellowknife' | 'CST6CDT' | 'Canada/Central' | 'Canada/Mountain' | 'Canada/Saskatchewan' | 'Etc/GMT+6' | 'Mexico/General' | 'Pacific/Galapagos' | 'US/Central' | 'US/Indiana-Starke' | 'America/Atikokan' | 'America/Bogota' | 'America/Cancun' | 'America/Cayman' | 'America/Coral_Harbour' | 'America/Detroit' | 'America/Eirunepe' | 'America/Fort_Wayne' | 'America/Grand_Turk' | 'America/Guayaquil' | 'America/Indiana/Indianapolis' | 'America/Indiana/Marengo' | 'America/Indiana/Petersburg' | 'America/Indiana/Vevay' | 'America/Indiana/Vincennes' | 'America/Indiana/Winamac' | 'America/Indianapolis' | 'America/Iqaluit' | 'America/Jamaica' | 'America/Kentucky/Louisville' | 'America/Kentucky/Monticello' | 'America/Lima' | 'America/Louisville' | 'America/Montreal' | 'America/Nassau' | 'America/New_York' | 'America/Nipigon' | 'America/Panama' | 'America/Pangnirtung' | 'America/Port-au-Prince' | 'America/Porto_Acre' | 'America/Rainy_River' | 'America/Rio_Branco' | 'America/Thunder_Bay' | 'America/Toronto' | 'America/Winnipeg' | 'Brazil/Acre' | 'Canada/Eastern' | 'Chile/EasterIsland' | 'Cuba' | 'EST' | 'EST5EDT' | 'Etc/GMT+5' | 'Jamaica' | 'Pacific/Easter' | 'US/East-Indiana' | 'US/Eastern' | 'US/Michigan' | 'America/Anguilla' | 'America/Antigua' | 'America/Aruba' | 'America/Barbados' | 'America/Blanc-Sablon' | 'America/Boa_Vista' | 'America/Campo_Grande' | 'America/Caracas' | 'America/Cuiaba' | 'America/Curacao' | 'America/Dominica' | 'America/Glace_Bay' | 'America/Goose_Bay' | 'America/Grenada' | 'America/Guadeloupe' | 'America/Guyana' | 'America/Halifax' | 'America/Havana' | 'America/Kralendijk' | 'America/La_Paz' | 'America/Lower_Princes' | 'America/Manaus' | 'America/Marigot' | 'America/Martinique' | 'America/Moncton' | 'America/Montserrat' | 'America/Port_of_Spain' | 'America/Porto_Velho' | 'America/Puerto_Rico' | 'America/Santo_Domingo' | 'America/St_Barthelemy' | 'America/St_Kitts' | 'America/St_Lucia' | 'America/St_Thomas' | 'America/St_Vincent' | 'America/Thule' | 'America/Tortola' | 'America/Virgin' | 'Atlantic/Bermuda' | 'Brazil/West' | 'Canada/Atlantic' | 'Etc/GMT+4' | 'America/St_Johns' | 'Canada/Newfoundland' | 'America/Araguaina' | 'America/Argentina/Buenos_Aires' | 'America/Argentina/Catamarca' | 'America/Argentina/ComodRivadavia' | 'America/Argentina/Cordoba' | 'America/Argentina/Jujuy' | 'America/Argentina/La_Rioja' | 'America/Argentina/Mendoza' | 'America/Argentina/Rio_Gallegos' | 'America/Argentina/Salta' | 'America/Argentina/San_Juan' | 'America/Argentina/San_Luis' | 'America/Argentina/Tucuman' | 'America/Argentina/Ushuaia' | 'America/Asuncion' | 'America/Bahia' | 'America/Belem' | 'America/Buenos_Aires' | 'America/Catamarca' | 'America/Cayenne' | 'America/Cordoba' | 'America/Coyhaique' | 'America/Fortaleza' | 'America/Jujuy' | 'America/Maceio' | 'America/Mendoza' | 'America/Miquelon' | 'America/Montevideo' | 'America/Paramaribo' | 'America/Punta_Arenas' | 'America/Recife' | 'America/Rosario' | 'America/Santarem' | 'America/Santiago' | 'America/Sao_Paulo' | 'Antarctica/Palmer' | 'Antarctica/Rothera' | 'Atlantic/Stanley' | 'Brazil/East' | 'Chile/Continental' | 'Etc/GMT+3' | 'America/Godthab' | 'America/Noronha' | 'America/Nuuk' | 'America/Scoresbysund' | 'Atlantic/South_Georgia' | 'Brazil/DeNoronha' | 'Etc/GMT+2' | 'Atlantic/Azores' | 'Atlantic/Cape_Verde' | 'Etc/GMT+1' | 'Africa/Abidjan' | 'Africa/Accra' | 'Africa/Bamako' | 'Africa/Banjul' | 'Africa/Bissau' | 'Africa/Casablanca' | 'Africa/Conakry' | 'Africa/Dakar' | 'Africa/El_Aaiun' | 'Africa/Freetown' | 'Africa/Lome' | 'Africa/Monrovia' | 'Africa/Nouakchott' | 'Africa/Ouagadougou' | 'Africa/Sao_Tome' | 'Africa/Timbuktu' | 'America/Danmarkshavn' | 'Antarctica/Troll' | 'Atlantic/Canary' | 'Atlantic/Faeroe' | 'Atlantic/Faroe' | 'Atlantic/Madeira' | 'Atlantic/Reykjavik' | 'Atlantic/St_Helena' | 'Eire' | 'Etc/GMT' | 'Etc/GMT+0' | 'Etc/GMT-0' | 'Etc/GMT0' | 'Etc/Greenwich' | 'Etc/UCT' | 'Etc/UTC' | 'Etc/Universal' | 'Etc/Zulu' | 'Europe/Belfast' | 'Europe/Dublin' | 'Europe/Guernsey' | 'Europe/Isle_of_Man' | 'Europe/Jersey' | 'Europe/Lisbon' | 'Europe/London' | 'GB' | 'GB-Eire' | 'GMT' | 'GMT+0' | 'GMT-0' | 'GMT0' | 'Greenwich' | 'Iceland' | 'Portugal' | 'UCT' | 'UTC' | 'Universal' | 'WET' | 'Zulu' | 'localtime' | 'Africa/Algiers' | 'Africa/Bangui' | 'Africa/Brazzaville' | 'Africa/Ceuta' | 'Africa/Douala' | 'Africa/Kinshasa' | 'Africa/Lagos' | 'Africa/Libreville' | 'Africa/Luanda' | 'Africa/Malabo' | 'Africa/Ndjamena' | 'Africa/Niamey' | 'Africa/Porto-Novo' | 'Africa/Tunis' | 'Arctic/Longyearbyen' | 'Atlantic/Jan_Mayen' | 'CET' | 'Etc/GMT-1' | 'Europe/Amsterdam' | 'Europe/Andorra' | 'Europe/Belgrade' | 'Europe/Berlin' | 'Europe/Bratislava' | 'Europe/Brussels' | 'Europe/Budapest' | 'Europe/Busingen' | 'Europe/Copenhagen' | 'Europe/Gibraltar' | 'Europe/Ljubljana' | 'Europe/Luxembourg' | 'Europe/Madrid' | 'Europe/Malta' | 'Europe/Monaco' | 'Europe/Oslo' | 'Europe/Paris' | 'Europe/Podgorica' | 'Europe/Prague' | 'Europe/Rome' | 'Europe/San_Marino' | 'Europe/Sarajevo' | 'Europe/Skopje' | 'Europe/Stockholm' | 'Europe/Tirane' | 'Europe/Vaduz' | 'Europe/Vatican' | 'Europe/Vienna' | 'Europe/Warsaw' | 'Europe/Zagreb' | 'Europe/Zurich' | 'MET' | 'Poland' | 'Africa/Blantyre' | 'Africa/Bujumbura' | 'Africa/Cairo' | 'Africa/Gaborone' | 'Africa/Harare' | 'Africa/Johannesburg' | 'Africa/Juba' | 'Africa/Khartoum' | 'Africa/Kigali' | 'Africa/Lubumbashi' | 'Africa/Lusaka' | 'Africa/Maputo' | 'Africa/Maseru' | 'Africa/Mbabane' | 'Africa/Tripoli' | 'Africa/Windhoek' | 'Asia/Beirut' | 'Asia/Famagusta' | 'Asia/Gaza' | 'Asia/Hebron' | 'Asia/Jerusalem' | 'Asia/Nicosia' | 'Asia/Tel_Aviv' | 'EET' | 'Egypt' | 'Etc/GMT-2' | 'Europe/Athens' | 'Europe/Bucharest' | 'Europe/Chisinau' | 'Europe/Helsinki' | 'Europe/Kaliningrad' | 'Europe/Kiev' | 'Europe/Kyiv' | 'Europe/Mariehamn' | 'Europe/Nicosia' | 'Europe/Riga' | 'Europe/Sofia' | 'Europe/Tallinn' | 'Europe/Tiraspol' | 'Europe/Uzhgorod' | 'Europe/Vilnius' | 'Europe/Zaporozhye' | 'Israel' | 'Libya' | 'Africa/Addis_Ababa' | 'Africa/Asmara' | 'Africa/Asmera' | 'Africa/Dar_es_Salaam' | 'Africa/Djibouti' | 'Africa/Kampala' | 'Africa/Mogadishu' | 'Africa/Nairobi' | 'Antarctica/Syowa' | 'Asia/Aden' | 'Asia/Amman' | 'Asia/Baghdad' | 'Asia/Bahrain' | 'Asia/Damascus' | 'Asia/Istanbul' | 'Asia/Kuwait' | 'Asia/Qatar' | 'Asia/Riyadh' | 'Etc/GMT-3' | 'Europe/Istanbul' | 'Europe/Kirov' | 'Europe/Minsk' | 'Europe/Moscow' | 'Europe/Simferopol' | 'Europe/Volgograd' | 'Indian/Antananarivo' | 'Indian/Comoro' | 'Indian/Mayotte' | 'Turkey' | 'W-SU' | 'Asia/Tehran' | 'Iran' | 'Asia/Baku' | 'Asia/Dubai' | 'Asia/Muscat' | 'Asia/Tbilisi' | 'Asia/Yerevan' | 'Etc/GMT-4' | 'Europe/Astrakhan' | 'Europe/Samara' | 'Europe/Saratov' | 'Europe/Ulyanovsk' | 'Indian/Mahe' | 'Indian/Mauritius' | 'Indian/Reunion' | 'Asia/Kabul' | 'Antarctica/Mawson' | 'Antarctica/Vostok' | 'Asia/Almaty' | 'Asia/Aqtau' | 'Asia/Aqtobe' | 'Asia/Ashgabat' | 'Asia/Ashkhabad' | 'Asia/Atyrau' | 'Asia/Dushanbe' | 'Asia/Karachi' | 'Asia/Oral' | 'Asia/Qostanay' | 'Asia/Qyzylorda' | 'Asia/Samarkand' | 'Asia/Tashkent' | 'Asia/Yekaterinburg' | 'Etc/GMT-5' | 'Indian/Kerguelen' | 'Indian/Maldives' | 'Asia/Calcutta' | 'Asia/Colombo' | 'Asia/Kolkata' | 'Asia/Kathmandu' | 'Asia/Katmandu' | 'Asia/Bishkek' | 'Asia/Dacca' | 'Asia/Dhaka' | 'Asia/Kashgar' | 'Asia/Omsk' | 'Asia/Thimbu' | 'Asia/Thimphu' | 'Asia/Urumqi' | 'Etc/GMT-6' | 'Indian/Chagos' | 'Asia/Rangoon' | 'Asia/Yangon' | 'Indian/Cocos' | 'Antarctica/Davis' | 'Asia/Bangkok' | 'Asia/Barnaul' | 'Asia/Ho_Chi_Minh' | 'Asia/Hovd' | 'Asia/Jakarta' | 'Asia/Krasnoyarsk' | 'Asia/Novokuznetsk' | 'Asia/Novosibirsk' | 'Asia/Phnom_Penh' | 'Asia/Pontianak' | 'Asia/Saigon' | 'Asia/Tomsk' | 'Asia/Vientiane' | 'Etc/GMT-7' | 'Indian/Christmas' | 'Antarctica/Casey' | 'Asia/Brunei' | 'Asia/Choibalsan' | 'Asia/Chongqing' | 'Asia/Chungking' | 'Asia/Harbin' | 'Asia/Hong_Kong' | 'Asia/Irkutsk' | 'Asia/Kuala_Lumpur' | 'Asia/Kuching' | 'Asia/Macao' | 'Asia/Macau' | 'Asia/Makassar' | 'Asia/Manila' | 'Asia/Shanghai' | 'Asia/Singapore' | 'Asia/Taipei' | 'Asia/Ujung_Pandang' | 'Asia/Ulaanbaatar' | 'Asia/Ulan_Bator' | 'Australia/Perth' | 'Australia/West' | 'Etc/GMT-8' | 'Hongkong' | 'PRC' | 'ROC' | 'Singapore' | 'Australia/Eucla' | 'Asia/Chita' | 'Asia/Dili' | 'Asia/Jayapura' | 'Asia/Khandyga' | 'Asia/Pyongyang' | 'Asia/Seoul' | 'Asia/Tokyo' | 'Asia/Yakutsk' | 'Etc/GMT-9' | 'Japan' | 'Pacific/Palau' | 'ROK' | 'Australia/Darwin' | 'Australia/North' | 'Antarctica/DumontDUrville' | 'Asia/Ust-Nera' | 'Asia/Vladivostok' | 'Australia/Brisbane' | 'Australia/Lindeman' | 'Australia/Queensland' | 'Etc/GMT-10' | 'Pacific/Chuuk' | 'Pacific/Guam' | 'Pacific/Port_Moresby' | 'Pacific/Saipan' | 'Pacific/Truk' | 'Pacific/Yap' | 'Australia/Adelaide' | 'Australia/Broken_Hill' | 'Australia/South' | 'Australia/Yancowinna' | 'Antarctica/Macquarie' | 'Asia/Magadan' | 'Asia/Sakhalin' | 'Asia/Srednekolymsk' | 'Australia/ACT' | 'Australia/Canberra' | 'Australia/Currie' | 'Australia/Hobart' | 'Australia/LHI' | 'Australia/Lord_Howe' | 'Australia/Melbourne' | 'Australia/NSW' | 'Australia/Sydney' | 'Australia/Tasmania' | 'Australia/Victoria' | 'Etc/GMT-11' | 'Pacific/Bougainville' | 'Pacific/Efate' | 'Pacific/Guadalcanal' | 'Pacific/Kosrae' | 'Pacific/Noumea' | 'Pacific/Pohnpei' | 'Pacific/Ponape' | 'Asia/Anadyr' | 'Asia/Kamchatka' | 'Etc/GMT-12' | 'Kwajalein' | 'Pacific/Fiji' | 'Pacific/Funafuti' | 'Pacific/Kwajalein' | 'Pacific/Majuro' | 'Pacific/Nauru' | 'Pacific/Norfolk' | 'Pacific/Tarawa' | 'Pacific/Wake' | 'Pacific/Wallis' | 'Antarctica/McMurdo' | 'Antarctica/South_Pole' | 'Etc/GMT-13' | 'NZ' | 'Pacific/Apia' | 'Pacific/Auckland' | 'Pacific/Enderbury' | 'Pacific/Fakaofo' | 'Pacific/Kanton' | 'Pacific/Tongatapu' | 'NZ-CHAT' | 'Pacific/Chatham' | 'Etc/GMT-14' | 'Pacific/Kiritimati' | '';
};
type RelatedIssuesResponse = {
    /**
     * Related issues, those matched by more types first
     */
    data: Array<{
        /**
         * The related issue
         */
        issue: {
            /**
             * Whether the issue includes unhandled events
             */
            isUnhandled?: boolean;
            /**
             * Total number of events in the issue
             */
            count?: string;
            /**
             * Number of users affected by the issue
             */
            userCount?: number;
            /**
             * When the issue was first seen (ISO 8601)
             */
            firstSeen?: string | null;
            /**
             * When the issue was last seen (ISO 8601)
             */
            lastSeen?: string | null;
            /**
             * Additional data derived for the issue. Only included when requested with expand
             */
            derivedData?: {
                /**
                 * Action that blocks progress on the issue: none, approve_root_cause, approve_plan, approve_code_changes or merge_pr
                 */
                blocker: string;
                /**
                 * How far the issue is toward resolution: identified, assigned, diagnosed, fix_proposed or fix_applied
                 */
                progress: string;
                /**
                 * Status of the issue from its action log: open or closed
                 */
                status: string;
                /**
                 * Number of times the issue was viewed
                 */
                viewCount: number;
                /**
                 * Whether an open pull request is linked to the issue
                 */
                hasOpenFixPr: boolean;
                /**
                 * Whether the issue has an assignee
                 */
                isAssigned: boolean;
                /**
                 * Whether a root cause was found for the issue
                 */
                hasRootCause: boolean;
                /**
                 * Furthest Autofix step completed: none, root_cause, solution, code_changes, pr_created or pr_iteration
                 */
                lastCompletedAutofixStep: string;
                /**
                 * When the issue's progress last advanced (ISO 8601)
                 */
                lastProgressedAt: string | null;
                /**
                 * The issue's impact assessment, or null when no assessment is available
                 */
                impact?: {
                    /**
                     * Estimated per-occurrence impact on the end user's capability from 0 to 100
                     */
                    score: number | null;
                    /**
                     * Impact level derived from the assessment score
                     */
                    level: 'super_low' | 'low' | 'moderate' | 'high' | 'super_high' | null;
                    /**
                     * Human-readable description of the capability affected by the issue
                     */
                    description: string;
                    /**
                     * Evidence-backed claims supporting the impact assessment
                     */
                    citations: Array<{
                        /**
                         * Stable identifier for the evidence supporting this claim
                         */
                        reference: string;
                        /**
                         * Concise explanation of what the cited evidence establishes
                         */
                        claim: string;
                        /**
                         * The category of evidence cited, such as an event, trace, replay, or log
                         */
                        source: string;
                    }>;
                    /**
                     * ID of the issue event used to generate the impact assessment
                     */
                    sourceEventId: string;
                    /**
                     * UUID of the Seer run that produced the impact assessment
                     */
                    runUuid: string | null;
                    /**
                     * Version of the prompt that produced the impact assessment
                     */
                    promptVersion: string | null;
                } | null;
            };
            /**
             * ID of the issue
             */
            id: string;
            /**
             * ID used in the issue's public share URL. Null when the issue isn't shared
             */
            shareId: string | null;
            /**
             * Short ID of the issue, such as PROJECT-1A
             */
            shortId: string | null;
            /**
             * Title of the issue
             */
            title: string;
            /**
             * Function or module where the issue occurs
             */
            culprit: string | null;
            /**
             * URL of the issue in Sentry
             */
            permalink: string;
            /**
             * Logger of the issue's events
             */
            logger: string | null;
            /**
             * Severity level of the issue
             */
            level: 'sample' | 'debug' | 'info' | 'warning' | 'error' | 'fatal' | 'unknown';
            /**
             * Issue status
             */
            status: 'resolved' | 'ignored' | 'pending_deletion' | 'pending_merge' | 'reprocessing' | 'unresolved';
            /**
             * Details of the issue's status, such as when an ignore expires or which release resolves it
             */
            statusDetails: {
                /**
                 * Number of additional events after which the issue stops being ignored
                 */
                ignoreCount?: number | null;
                /**
                 * When the issue stops being ignored (ISO 8601)
                 */
                ignoreUntil?: string | null;
                /**
                 * Number of additional affected users after which the issue stops being ignored
                 */
                ignoreUserCount?: number | null;
                /**
                 * Time window in minutes for ignoreUserCount
                 */
                ignoreUserWindow?: number | null;
                /**
                 * Time window in minutes for ignoreCount
                 */
                ignoreWindow?: number | null;
                /**
                 * User who ignored or resolved the issue
                 */
                actor?: {
                    /**
                     * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                     */
                    identities?: Array<{
                        /**
                         * SSO identity ID
                         */
                        id: string;
                        /**
                         * User's identifier at the auth provider
                         */
                        name: string;
                        /**
                         * Organization the auth provider belongs to
                         */
                        organization: {
                            /**
                             * Organization slug
                             */
                            slug: string;
                            /**
                             * Organization name
                             */
                            name: string;
                        };
                        /**
                         * Auth provider of the identity
                         */
                        provider: {
                            /**
                             * Auth provider key, such as google or saml2
                             */
                            id: string;
                            /**
                             * Display name of the auth provider
                             */
                            name: string;
                        };
                        /**
                         * When the identity was last verified by signing in through the auth provider
                         */
                        dateVerified: string;
                        /**
                         * When the identity was last synced from the auth provider
                         */
                        dateSynced: string;
                    }>;
                    /**
                     * User avatar
                     */
                    avatar?: {
                        /**
                         * Avatar type
                         */
                        avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                        /**
                         * ID of the uploaded avatar image, or null
                         */
                        avatarUuid?: string | null;
                        /**
                         * URL of the avatar image, or null if none is set
                         */
                        avatarUrl?: string | null;
                    };
                    /**
                     * Two-factor authenticators of the user, without backup methods such as recovery codes
                     */
                    authenticators?: Array<{
                        /**
                         * Authenticator ID
                         */
                        id: string;
                        /**
                         * Authenticator type, such as totp, sms, u2f or recovery
                         */
                        type: string;
                        /**
                         * Display name of the authenticator type
                         */
                        name: string;
                        /**
                         * When the authenticator was added
                         */
                        dateCreated: string;
                        /**
                         * When the authenticator was last used, or null
                         */
                        dateUsed: string | null;
                    }>;
                    /**
                     * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                     */
                    canReset2fa?: boolean;
                    /**
                     * User ID
                     */
                    id: string;
                    /**
                     * Display name: the user's name, or their email or username if no name is set
                     */
                    name: string;
                    /**
                     * Username
                     */
                    username: string;
                    /**
                     * Primary email address
                     */
                    email: string;
                    /**
                     * Gravatar URL for the primary email address
                     */
                    avatarUrl: string;
                    /**
                     * Whether the account is active
                     */
                    isActive: boolean;
                    /**
                     * Whether the account is suspended. Suspended users can't sign in
                     */
                    isSuspended: boolean;
                    /**
                     * Whether the user has a password set
                     */
                    hasPasswordAuth: boolean;
                    /**
                     * Whether the account is managed, which stops the user from changing their username, password and similar details
                     */
                    isManaged: boolean;
                    /**
                     * When the account was created
                     */
                    dateJoined: string;
                    /**
                     * When the user last signed in, or null
                     */
                    lastLogin: string | null;
                    /**
                     * Whether the user has two-factor authentication enabled
                     */
                    has2fa: boolean;
                    /**
                     * When the user was last active, or null
                     */
                    lastActive: string | null;
                    /**
                     * Whether the user is a superuser
                     */
                    isSuperuser: boolean;
                    /**
                     * Whether the user has staff status
                     */
                    isStaff: boolean;
                    /**
                     * Deprecated. Always an empty object
                     */
                    experiments: {
                        [key: string]: string;
                    };
                    /**
                     * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                     */
                    emails: Array<{
                        /**
                         * Email ID
                         */
                        id: string;
                        /**
                         * Email address
                         */
                        email: string;
                        /**
                         * Whether the email address is verified
                         */
                        is_verified: boolean;
                    }>;
                } | null;
                /**
                 * Whether the issue is resolved in the next release
                 */
                inNextRelease?: boolean;
                /**
                 * Version of the release the issue is resolved in
                 */
                inRelease?: string;
                /**
                 * Commit the issue is resolved in
                 */
                inCommit?: {
                    /**
                     * Commit SHA
                     */
                    id: string;
                    /**
                     * Commit message
                     */
                    message: string | null;
                    /**
                     * When the commit was made (ISO 8601)
                     */
                    dateCreated: string;
                    /**
                     * Pull request the commit belongs to
                     */
                    pullRequest: {
                        /**
                         * Number or key of the pull request in the provider
                         */
                        id: string;
                        /**
                         * Title of the pull request
                         */
                        title: string | null;
                        /**
                         * Description of the pull request
                         */
                        message: string | null;
                        /**
                         * When Sentry recorded the pull request (ISO 8601)
                         */
                        dateCreated: string;
                        /**
                         * When the pull request was merged (ISO 8601). Null when it isn't merged
                         */
                        mergedAt: string | null;
                        /**
                         * State of the pull request: merged, open, closed, draft or unknown. Null when not known
                         */
                        status: 'merged' | 'open' | 'closed' | 'draft' | 'unknown' | null;
                        /**
                         * Repository of the pull request
                         */
                        repository: {
                            /**
                             * URL of the repository
                             */
                            url?: string | null;
                            /**
                             * Provider of the repository, with its id and name
                             */
                            provider?: {
                                [key: string]: string;
                            };
                            /**
                             * Status of the repository
                             */
                            status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                            /**
                             * ID of the repository's integration. Null for repositories added without an integration
                             */
                            integrationId?: string | null;
                            /**
                             * Identifier of the repository in the provider, such as owner/name
                             */
                            externalSlug?: string | null;
                            /**
                             * ID of the repository in the provider
                             */
                            externalId?: string | null;
                            /**
                             * Settings of the repository. Only set when expand includes settings. Null when it has none
                             */
                            settings?: {
                                /**
                                 * Whether AI code review is on for the repository
                                 */
                                enabledCodeReview: boolean;
                                /**
                                 * Pull request events that start a code review: on_new_commit or on_ready_for_review
                                 */
                                codeReviewTriggers: Array<string>;
                            } | null;
                            /**
                             * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                             */
                            projects?: Array<{
                                /**
                                 * ID of the project
                                 */
                                id: string;
                                /**
                                 * Slug of the project
                                 */
                                slug: string;
                                /**
                                 * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                                 */
                                source: string;
                                /**
                                 * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                                 */
                                sourceRoots: Array<string>;
                            }>;
                            /**
                             * ID of the repository
                             */
                            id: string;
                            /**
                             * Name of the repository, such as owner/name
                             */
                            name: string;
                            /**
                             * When the repository was added to Sentry (ISO 8601)
                             */
                            dateCreated: string;
                        };
                        /**
                         * Author of the pull request, or an empty object when it has none
                         */
                        author: {
                            /**
                             * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                             */
                            identities?: Array<{
                                /**
                                 * SSO identity ID
                                 */
                                id: string;
                                /**
                                 * User's identifier at the auth provider
                                 */
                                name: string;
                                /**
                                 * Organization the auth provider belongs to
                                 */
                                organization: {
                                    /**
                                     * Organization slug
                                     */
                                    slug: string;
                                    /**
                                     * Organization name
                                     */
                                    name: string;
                                };
                                /**
                                 * Auth provider of the identity
                                 */
                                provider: {
                                    /**
                                     * Auth provider key, such as google or saml2
                                     */
                                    id: string;
                                    /**
                                     * Display name of the auth provider
                                     */
                                    name: string;
                                };
                                /**
                                 * When the identity was last verified by signing in through the auth provider
                                 */
                                dateVerified: string;
                                /**
                                 * When the identity was last synced from the auth provider
                                 */
                                dateSynced: string;
                            }>;
                            /**
                             * User avatar
                             */
                            avatar?: {
                                /**
                                 * Avatar type
                                 */
                                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                                /**
                                 * ID of the uploaded avatar image, or null
                                 */
                                avatarUuid?: string | null;
                                /**
                                 * URL of the avatar image, or null if none is set
                                 */
                                avatarUrl?: string | null;
                            };
                            /**
                             * Two-factor authenticators of the user, without backup methods such as recovery codes
                             */
                            authenticators?: Array<{
                                /**
                                 * Authenticator ID
                                 */
                                id: string;
                                /**
                                 * Authenticator type, such as totp, sms, u2f or recovery
                                 */
                                type: string;
                                /**
                                 * Display name of the authenticator type
                                 */
                                name: string;
                                /**
                                 * When the authenticator was added
                                 */
                                dateCreated: string;
                                /**
                                 * When the authenticator was last used, or null
                                 */
                                dateUsed: string | null;
                            }>;
                            /**
                             * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                             */
                            canReset2fa?: boolean;
                            /**
                             * User ID
                             */
                            id: string;
                            /**
                             * Display name: the user's name, or their email or username if no name is set
                             */
                            name: string;
                            /**
                             * Username
                             */
                            username: string;
                            /**
                             * Primary email address
                             */
                            email: string;
                            /**
                             * Gravatar URL for the primary email address
                             */
                            avatarUrl: string;
                            /**
                             * Whether the account is active
                             */
                            isActive: boolean;
                            /**
                             * Whether the account is suspended. Suspended users can't sign in
                             */
                            isSuspended: boolean;
                            /**
                             * Whether the user has a password set
                             */
                            hasPasswordAuth: boolean;
                            /**
                             * Whether the account is managed, which stops the user from changing their username, password and similar details
                             */
                            isManaged: boolean;
                            /**
                             * When the account was created
                             */
                            dateJoined: string;
                            /**
                             * When the user last signed in, or null
                             */
                            lastLogin: string | null;
                            /**
                             * Whether the user has two-factor authentication enabled
                             */
                            has2fa: boolean;
                            /**
                             * When the user was last active, or null
                             */
                            lastActive: string | null;
                            /**
                             * Whether the user is a superuser
                             */
                            isSuperuser: boolean;
                            /**
                             * Whether the user has staff status
                             */
                            isStaff: boolean;
                            /**
                             * Deprecated. Always an empty object
                             */
                            experiments: {
                                [key: string]: string;
                            };
                            /**
                             * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                             */
                            emails: Array<{
                                /**
                                 * Email ID
                                 */
                                id: string;
                                /**
                                 * Email address
                                 */
                                email: string;
                                /**
                                 * Whether the email address is verified
                                 */
                                is_verified: boolean;
                            }>;
                        } | {
                            /**
                             * Commit author name
                             */
                            name: string | null;
                            /**
                             * Commit author email
                             */
                            email: string;
                        } | {
                            [key: string]: unknown;
                        };
                        /**
                         * URL of the pull request in the provider, or null when the provider can't build one
                         */
                        externalUrl: string | null;
                    } | null;
                    /**
                     * How the commit was found as a suspect commit: via commit in release or via SCM integration. Empty for other commits
                     */
                    suspectCommitType: string;
                    /**
                     * Repository the commit belongs to
                     */
                    repository?: {
                        /**
                         * URL of the repository
                         */
                        url?: string | null;
                        /**
                         * Provider of the repository, with its id and name
                         */
                        provider?: {
                            [key: string]: string;
                        };
                        /**
                         * Status of the repository
                         */
                        status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                        /**
                         * ID of the repository's integration. Null for repositories added without an integration
                         */
                        integrationId?: string | null;
                        /**
                         * Identifier of the repository in the provider, such as owner/name
                         */
                        externalSlug?: string | null;
                        /**
                         * ID of the repository in the provider
                         */
                        externalId?: string | null;
                        /**
                         * Settings of the repository. Only set when expand includes settings. Null when it has none
                         */
                        settings?: {
                            /**
                             * Whether AI code review is on for the repository
                             */
                            enabledCodeReview: boolean;
                            /**
                             * Pull request events that start a code review: on_new_commit or on_ready_for_review
                             */
                            codeReviewTriggers: Array<string>;
                        } | null;
                        /**
                         * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                         */
                        projects?: Array<{
                            /**
                             * ID of the project
                             */
                            id: string;
                            /**
                             * Slug of the project
                             */
                            slug: string;
                            /**
                             * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                             */
                            source: string;
                            /**
                             * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                             */
                            sourceRoots: Array<string>;
                        }>;
                        /**
                         * ID of the repository
                         */
                        id: string;
                        /**
                         * Name of the repository, such as owner/name
                         */
                        name: string;
                        /**
                         * When the repository was added to Sentry (ISO 8601)
                         */
                        dateCreated: string;
                    };
                    /**
                     * Author of the commit: a Sentry user when the email matches one, otherwise the name and email from the commit
                     */
                    author?: {
                        /**
                         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                         */
                        identities?: Array<{
                            /**
                             * SSO identity ID
                             */
                            id: string;
                            /**
                             * User's identifier at the auth provider
                             */
                            name: string;
                            /**
                             * Organization the auth provider belongs to
                             */
                            organization: {
                                /**
                                 * Organization slug
                                 */
                                slug: string;
                                /**
                                 * Organization name
                                 */
                                name: string;
                            };
                            /**
                             * Auth provider of the identity
                             */
                            provider: {
                                /**
                                 * Auth provider key, such as google or saml2
                                 */
                                id: string;
                                /**
                                 * Display name of the auth provider
                                 */
                                name: string;
                            };
                            /**
                             * When the identity was last verified by signing in through the auth provider
                             */
                            dateVerified: string;
                            /**
                             * When the identity was last synced from the auth provider
                             */
                            dateSynced: string;
                        }>;
                        /**
                         * User avatar
                         */
                        avatar?: {
                            /**
                             * Avatar type
                             */
                            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                            /**
                             * ID of the uploaded avatar image, or null
                             */
                            avatarUuid?: string | null;
                            /**
                             * URL of the avatar image, or null if none is set
                             */
                            avatarUrl?: string | null;
                        };
                        /**
                         * Two-factor authenticators of the user, without backup methods such as recovery codes
                         */
                        authenticators?: Array<{
                            /**
                             * Authenticator ID
                             */
                            id: string;
                            /**
                             * Authenticator type, such as totp, sms, u2f or recovery
                             */
                            type: string;
                            /**
                             * Display name of the authenticator type
                             */
                            name: string;
                            /**
                             * When the authenticator was added
                             */
                            dateCreated: string;
                            /**
                             * When the authenticator was last used, or null
                             */
                            dateUsed: string | null;
                        }>;
                        /**
                         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                         */
                        canReset2fa?: boolean;
                        /**
                         * User ID
                         */
                        id: string;
                        /**
                         * Display name: the user's name, or their email or username if no name is set
                         */
                        name: string;
                        /**
                         * Username
                         */
                        username: string;
                        /**
                         * Primary email address
                         */
                        email: string;
                        /**
                         * Gravatar URL for the primary email address
                         */
                        avatarUrl: string;
                        /**
                         * Whether the account is active
                         */
                        isActive: boolean;
                        /**
                         * Whether the account is suspended. Suspended users can't sign in
                         */
                        isSuspended: boolean;
                        /**
                         * Whether the user has a password set
                         */
                        hasPasswordAuth: boolean;
                        /**
                         * Whether the account is managed, which stops the user from changing their username, password and similar details
                         */
                        isManaged: boolean;
                        /**
                         * When the account was created
                         */
                        dateJoined: string;
                        /**
                         * When the user last signed in, or null
                         */
                        lastLogin: string | null;
                        /**
                         * Whether the user has two-factor authentication enabled
                         */
                        has2fa: boolean;
                        /**
                         * When the user was last active, or null
                         */
                        lastActive: string | null;
                        /**
                         * Whether the user is a superuser
                         */
                        isSuperuser: boolean;
                        /**
                         * Whether the user has staff status
                         */
                        isStaff: boolean;
                        /**
                         * Deprecated. Always an empty object
                         */
                        experiments: {
                            [key: string]: string;
                        };
                        /**
                         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                         */
                        emails: Array<{
                            /**
                             * Email ID
                             */
                            id: string;
                            /**
                             * Email address
                             */
                            email: string;
                            /**
                             * Whether the email address is verified
                             */
                            is_verified: boolean;
                        }>;
                    } | {
                        /**
                         * Commit author name
                         */
                        name: string | null;
                        /**
                         * Commit author email
                         */
                        email: string;
                    } | {
                        [key: string]: unknown;
                    };
                    /**
                     * Releases that contain the commit
                     */
                    releases: Array<{
                        /**
                         * Version of the release
                         */
                        version: string;
                        /**
                         * Short version of the release
                         */
                        shortVersion: string;
                        /**
                         * Commit ref of the release
                         */
                        ref: string | null;
                        /**
                         * URL of the release
                         */
                        url: string | null;
                        /**
                         * When the release was released (ISO 8601)
                         */
                        dateReleased: string | null;
                        /**
                         * When the release was created (ISO 8601)
                         */
                        dateCreated: string;
                    }>;
                };
                /**
                 * Number of events still waiting to be reprocessed
                 */
                pendingEvents?: number;
                /**
                 * Reprocessing progress details
                 */
                info?: {
                    /**
                     * When reprocessing started (ISO 8601)
                     */
                    dateCreated: string;
                    /**
                     * Number of events in the issue when reprocessing started
                     */
                    syncCount: number;
                    /**
                     * Number of events to reprocess, at most the requested maximum
                     */
                    totalEvents: number;
                } | null;
            };
            /**
             * Substatus of the issue, such as ongoing, regressed or escalating
             */
            substatus: 'archived_until_escalating' | 'archived_until_condition_met' | 'archived_forever' | 'escalating' | 'ongoing' | 'regressed' | 'new' | null;
            /**
             * Whether the issue is shared publicly
             */
            isPublic: boolean;
            /**
             * Platform of the issue's events
             */
            platform: string | null;
            /**
             * Priority of the issue: high, medium or low
             */
            priority: 'low' | 'medium' | 'high' | null;
            /**
             * When the priority was last set manually, which stops automatic priority updates (ISO 8601)
             */
            priorityLockedAt: string | null;
            /**
             * Seer's score for how likely the issue is to be fixable
             */
            seerFixabilityScore: number | null;
            /**
             * When Seer Autofix was last triggered for the issue (ISO 8601)
             */
            seerAutofixLastTriggered: string | null;
            /**
             * When the Seer explorer agent last completed an Autofix step for the issue (ISO 8601)
             */
            seerExplorerAutofixLastTriggered: string | null;
            /**
             * Project the issue belongs to
             */
            project: {
                /**
                 * ID of the project
                 */
                id: string;
                /**
                 * Name of the project
                 */
                name: string;
                /**
                 * Slug of the project
                 */
                slug: string;
                /**
                 * Platform of the project
                 */
                platform: string | null;
            };
            /**
             * Event type of the issue, such as error or default
             */
            type: 'default' | 'error' | 'csp' | 'nel' | 'hpkp' | 'expectct' | 'expectstaple' | 'transaction' | 'generic' | 'feedback';
            /**
             * Issue type, such as error or performance_n_plus_one_db_queries
             */
            issueType: string;
            /**
             * Issue category, such as error or performance
             */
            issueCategory: string;
            /**
             * Issue metadata
             */
            metadata: {
                /**
                 * Title of default and issue platform events
                 */
                title?: string;
                /**
                 * Exception value, or the subtitle of an issue
                 */
                value?: string;
                /**
                 * Exception type of error events
                 */
                type?: string;
                /**
                 * Whether the SDK fabricated the exception to carry a stacktrace, so its type is a platform label rather than what went wrong
                 */
                synthetic?: boolean;
                /**
                 * File of the frame where the error happened
                 */
                filename?: string;
                /**
                 * Function of the frame where the error happened
                 */
                function?: string;
                /**
                 * Message of default, security and feedback events
                 */
                message?: string;
                /**
                 * URI that a CSP report blocked
                 */
                uri?: string;
                /**
                 * CSP directive that was violated
                 */
                directive?: string;
                /**
                 * Host name of HPKP, Expect-CT and Expect-Staple reports
                 */
                origin?: string;
                /**
                 * Name of the person who sent user feedback
                 */
                name?: string;
                /**
                 * Email of the person who sent user feedback
                 */
                contact_email?: string;
                /**
                 * Where user feedback came from, such as a widget
                 */
                source?: string;
                /**
                 * Whether the stacktrace has in-app frames, system frames or both
                 */
                in_app_frame_mix?: string;
                /**
                 * Whether a crash report was dropped because the issue already stores the most allowed
                 */
                stripped_crash?: boolean;
                /**
                 * SDK of the issue's first event
                 */
                sdk?: {
                    /**
                     * Name of the SDK, or unknown
                     */
                    name: string;
                    /**
                     * Name of the SDK, normalized for grouping
                     */
                    name_normalized: string;
                };
                /**
                 * Severity score of the issue's first event
                 */
                severity?: number;
                /**
                 * Why the severity score is what it is
                 */
                severity_reason?: string;
                /**
                 * Priority the issue was created with
                 */
                initial_priority?: number;
            };
            /**
             * Number of comments on the issue
             */
            numComments: number;
            /**
             * User or team the issue is assigned to
             */
            assignedTo: {
                /**
                 * Whether the actor is a user or a team
                 */
                type: 'user' | 'team';
                /**
                 * ID of the user or team
                 */
                id: string;
                /**
                 * Display name of the user, or slug of the team
                 */
                name: string;
                /**
                 * Email address of the user. Only set for users
                 */
                email?: string;
            } | null;
            /**
             * Whether the requesting user bookmarked the issue
             */
            isBookmarked: boolean;
            /**
             * Whether the requesting user is subscribed to the issue
             */
            isSubscribed: boolean;
            /**
             * Why the requesting user is subscribed to the issue
             */
            subscriptionDetails: {
                /**
                 * Whether the requesting user turned off notifications for the issue
                 */
                disabled?: boolean;
                /**
                 * Why the requesting user is subscribed: commented, assigned, bookmarked, changed_status, mentioned or unknown
                 */
                reason?: string;
            } | null;
            /**
             * Whether the requesting user has seen the issue since it last occurred
             */
            hasSeen: boolean;
            /**
             * External issues linked to the issue
             */
            annotations: Array<{
                /**
                 * Display name of the linked external issue
                 */
                displayName: string;
                /**
                 * URL of the linked external issue
                 */
                url: string;
            }>;
        };
        /**
         * Why the issue is related, one entry per type that matched it
         */
        relations: Array<{
            /**
             * Why this issue is related
             */
            type: 'similar_stacktrace' | 'same_trace' | 'contributing' | 'same_title' | 'same_supergroup' | 'investigations';
            /**
             * Only for similar_stacktrace. How similar the two stack traces are, from 0 to 1. Higher is more similar.
             */
            score?: number;
        }>;
    }>;
    /**
     * Seer investigations that linked this issue, most recently linked first. Empty unless the investigations type ran
     */
    investigations: Array<{
        /**
         * The investigation
         */
        investigation: {
            /**
             * The investigation's ID
             */
            id: string;
            /**
             * The investigation's title
             */
            title: string;
        };
        /**
         * The investigation's hypothesis whose evidence named this issue
         */
        hypothesisStatement: string;
        /**
         * Why Seer found this issue relevant, or null when it gave no reason
         */
        reason: string | null;
    }>;
    meta: {
        /**
         * The outcome of each requested type
         */
        types: Array<{
            /**
             * The type of related issues
             */
            type: 'similar_stacktrace' | 'same_trace' | 'contributing' | 'same_title' | 'same_supergroup' | 'investigations';
            /**
             * ok: the type ran, and an empty result means it found nothing. not_applicable: the type doesn't apply to this issue. unavailable: the type failed; try again later
             */
            status: 'ok' | 'not_applicable' | 'unavailable';
            /**
             * Why the type is not_applicable or unavailable
             */
            detail?: string;
            /**
             * ID of the event whose stack trace was compared: the eventId parameter, else the issue's latest event. Missing when no event was read
             */
            eventId?: string;
        } | {
            /**
             * The type of related issues
             */
            type: 'similar_stacktrace' | 'same_trace' | 'contributing' | 'same_title' | 'same_supergroup' | 'investigations';
            /**
             * ok: the type ran, and an empty result means it found nothing. not_applicable: the type doesn't apply to this issue. unavailable: the type failed; try again later
             */
            status: 'ok' | 'not_applicable' | 'unavailable';
            /**
             * Why the type is not_applicable or unavailable
             */
            detail?: string;
            /**
             * ID of the event whose trace was searched: the eventId parameter, else the issue's latest event. Missing when no event was read
             */
            eventId?: string;
            /**
             * The trace that was searched. Missing when the event has no trace
             */
            traceId?: string;
        } | {
            /**
             * The type of related issues
             */
            type: 'similar_stacktrace' | 'same_trace' | 'contributing' | 'same_title' | 'same_supergroup' | 'investigations';
            /**
             * ok: the type ran, and an empty result means it found nothing. not_applicable: the type doesn't apply to this issue. unavailable: the type failed; try again later
             */
            status: 'ok' | 'not_applicable' | 'unavailable';
            /**
             * Why the type is not_applicable or unavailable
             */
            detail?: string;
            /**
             * ID of the event whose detector query was searched: the eventId parameter, else the issue's latest event. Missing when no event was read
             */
            eventId?: string;
            /**
             * Start of the time range searched: one detector interval and a minute before the metric issue's latest open period started. Missing when no search ran
             */
            start?: string;
            /**
             * End of the time range searched: when the open period ended. Missing while the metric issue is still open, when the search ran up to now
             */
            end?: string;
        } | {
            /**
             * The type of related issues
             */
            type: 'similar_stacktrace' | 'same_trace' | 'contributing' | 'same_title' | 'same_supergroup' | 'investigations';
            /**
             * ok: the type ran, and an empty result means it found nothing. not_applicable: the type doesn't apply to this issue. unavailable: the type failed; try again later
             */
            status: 'ok' | 'not_applicable' | 'unavailable';
            /**
             * Why the type is not_applicable or unavailable
             */
            detail?: string;
            /**
             * ID of the event whose title was searched: the eventId parameter, else the issue's latest event. Missing when no event was read
             */
            eventId?: string;
            /**
             * The title that was searched. Missing when no event was read
             */
            title?: string;
        } | {
            /**
             * The type of related issues
             */
            type: 'similar_stacktrace' | 'same_trace' | 'contributing' | 'same_title' | 'same_supergroup' | 'investigations';
            /**
             * ok: the type ran, and an empty result means it found nothing. not_applicable: the type doesn't apply to this issue. unavailable: the type failed; try again later
             */
            status: 'ok' | 'not_applicable' | 'unavailable';
            /**
             * Why the type is not_applicable or unavailable
             */
            detail?: string;
            /**
             * The issue's supergroup. Missing when the issue isn't in one
             */
            supergroup?: {
                /**
                 * The supergroup's ID
                 */
                id: string;
                /**
                 * What the supergroup's issues have in common, from Seer
                 */
                title: string;
            };
        } | {
            /**
             * The type of related issues
             */
            type: 'similar_stacktrace' | 'same_trace' | 'contributing' | 'same_title' | 'same_supergroup' | 'investigations';
            /**
             * ok: the type ran, and an empty result means it found nothing. not_applicable: the type doesn't apply to this issue. unavailable: the type failed; try again later
             */
            status: 'ok' | 'not_applicable' | 'unavailable';
            /**
             * Why the type is not_applicable or unavailable
             */
            detail?: string;
        }>;
    };
};
type Release = {
    /**
     * An optional commit reference. This is useful if a tagged version has been provided.
     */
    ref?: string | null;
    /**
     * A URL that points to the release. For instance, this can be the path to an online interface to the source code, such as a GitHub URL.
     */
    url?: string | null;
    /**
     * An optional date that indicates when the release went live.  If not provided the current time is used.
     */
    dateReleased?: string | null;
    /**
     * An optional list of commit data to be associated. Very long lists are truncated to the most recent commits.
     */
    commits?: Array<Commit>;
    /**
     * The status of the release. Can be `open` or `archived`.
     */
    status?: string;
};
type ReleaseAssembleResponse = {
    state: string;
    detail?: string | null;
    missingChunks: Array<string>;
};
type ReleaseWithVersion = {
    /**
     * An optional commit reference. This is useful if a tagged version has been provided.
     */
    ref?: string | null;
    /**
     * A URL that points to the release. For instance, this can be the path to an online interface to the source code, such as a GitHub URL.
     */
    url?: string | null;
    /**
     * An optional date that indicates when the release went live.  If not provided the current time is used.
     */
    dateReleased?: string | null;
    /**
     * An optional list of commit data to be associated. Very long lists are truncated to the most recent commits.
     */
    commits?: Array<Commit>;
    /**
     * The status of the release. Can be `open` or `archived`.
     */
    status?: string;
    /**
     * A version identifier for this release. Can be a version number, a commit hash, and so on.
     */
    version: string;
    /**
     * The username of the user to set as the release owner.
     */
    owner?: string;
};
type ReplayEventsMetaResponse = {
    data: Array<{
        'error.type': Array<string> | string;
        id: string;
        'issue.id': number;
        issue: string;
        level: string;
        'project.name': string;
        timestamp: string;
        title: string;
    }>;
    /**
     * Meta envelope emitted by `handle_results_with_meta` and the
     * empty-projects short-circuit. Every key is optional because the path
     * that emits it depends on flags (`standard_meta`, debug, dataset) — the
     * no-projects path only carries `tips`, the standard path carries
     * everything below.
     */
    meta: {
        /**
         * Type of each returned field, keyed by field name
         */
        fields?: {
            [key: string]: string;
        };
        /**
         * Unit of each returned field, keyed by field name, or null if the field has no unit
         */
        units?: {
            [key: string]: string | null;
        };
        /**
         * Suggestions for improving the query, under the `query` and `columns` keys
         */
        tips?: {
            [key: string]: string;
        };
        /**
         * Why the query ran on a different dataset than requested, or unchanged
         */
        datasetReason?: string;
        /**
         * Whether the results came from metrics data
         */
        isMetricsData?: boolean;
        /**
         * Whether the results came from metrics extracted on demand
         */
        isMetricsExtractedData?: boolean;
        /**
         * Dataset that was queried
         */
        dataset?: string;
        /**
         * Dataset the results were taken from when a Discover dashboard widget query was split between errors and transactions
         */
        discoverSplitDecision?: 'error-events' | 'transaction-like';
        /**
         * Whether the query scanned the `full` data set or only a `partial` sample
         */
        dataScanned?: string;
        /**
         * Number of bytes the query scanned
         */
        bytesScanned?: number;
        /**
         * Opaque routing hint of an EAP table query. Pass it unchanged as routing_hint when fetching item details for a row
         */
        routingHint?: string;
        /**
         * Debug information about the query. Only present when `debug` is passed
         */
        debug_info?: unknown;
        /**
         * Ingestion status for the data behind a response.
         */
        ingestion?: {
            /**
             * Ingestion status of the data: healthy, stalled, idle or unknown
             */
            status: string;
            /**
             * Measured ingestion delay in seconds
             */
            delaySeconds?: number;
            /**
             * Time through which the data is complete, as a Unix timestamp in milliseconds
             */
            completeThrough?: number;
        };
    };
} | {
    count: number;
};
type RepoPathParsing = {
    integrationId: number;
    repositoryId: number;
    provider: string;
    stackRoot: string;
    sourceRoot: string;
    defaultBranch: string;
};
type RepoPrefixesResponse = {
    prefixes: Array<{
        /**
         * Path prefix
         */
        path: string;
        /**
         * Number of files under the prefix
         */
        fileCount: number;
    }>;
};
/**
 * Seer-owned workflow projection overlaid with Sentry's authoritative run fields.
 */
type RetrieveInvestigationOrchestrationResponse = {
    runId: string | null;
    investigationId: string;
    sourceType: string;
    workflowVersion: number;
    generation: number;
    phase: string;
    status: string;
    notebookRevision: number;
    broadScan: {
        status: string;
        summary?: string | null;
        heartbeatAt?: string | null;
        error?: {
            code: string;
            message: string;
            retryable?: boolean;
            source?: string | null;
            occurredAt?: string | null;
        } | null;
        toolActivity?: Array<{
            id: string;
            title: string;
            kind: string;
            status: string;
        }>;
        thoughts?: Array<{
            id: string;
            text: string;
            beforeActivityId?: string | null;
        }>;
        generation?: number;
        attempt?: number;
        automaticRetryCount?: number;
        runId?: number | null;
    };
    hypotheses: Array<{
        id: string;
        order: number;
        statement: string;
        rationale: string;
        status: string;
        effectiveStatus: string;
        decisionSource: string;
        confidence?: number | null;
        generation?: number;
        attempt?: number;
        automaticRetryCount?: number;
        investigatorRunId?: number | null;
        planningStatus?: string;
        heartbeatAt?: string | null;
        toolActivity?: Array<{
            id: string;
            title: string;
            kind: string;
            status: string;
        }>;
        thoughts?: Array<{
            id: string;
            text: string;
            beforeActivityId?: string | null;
        }>;
        evidence?: Array<{
            id: string;
            title: string;
            kind: string;
            reference?: string | null;
            url?: string | null;
            summary?: string | null;
            data?: {
                [key: string]: unknown;
            };
            projectIds?: Array<number> | null;
            useInvestigationProjectScope?: boolean;
        }>;
        verificationSteps?: Array<{
            id: string;
            order: number;
            title: string;
            objective: string;
            method: string;
            status: string;
            result?: string | null;
            evidence?: Array<{
                id: string;
                title: string;
                kind: string;
                reference?: string | null;
                url?: string | null;
                summary?: string | null;
                data?: {
                    [key: string]: unknown;
                };
                projectIds?: Array<number> | null;
                useInvestigationProjectScope?: boolean;
            }>;
            error?: {
                code: string;
                message: string;
                retryable?: boolean;
                source?: string | null;
                occurredAt?: string | null;
            } | null;
        }>;
        agentVerdict?: {
            verdict: string;
            confidence: number;
            rationale: string;
            supportingEvidenceIds?: Array<string>;
            refutingEvidenceIds?: Array<string>;
            remainingGaps?: Array<string>;
            decidedAt?: string | null;
        } | null;
        userDisposition?: {
            disposition: string;
            userId?: number | null;
            decidedAt?: string | null;
        } | null;
        error?: {
            code: string;
            message: string;
            retryable?: boolean;
            source?: string | null;
            occurredAt?: string | null;
        } | null;
    }>;
    report: {
        status: string;
        revision: number;
        notebookRevision: number;
        metadata: {
            status: string;
            title?: string | null;
            summary?: string | null;
            summaryDescription?: string | null;
            titleStatus?: string;
            automaticRetryCount?: number;
            error?: {
                code: string;
                message: string;
                retryable?: boolean;
                source?: string | null;
                occurredAt?: string | null;
            } | null;
        };
        includedHypothesisIds?: Array<string>;
        primaryHypothesisId?: string | null;
        currentBlockKey?: string | null;
        currentBlockStatus?: string;
        currentBlockToolActivity?: Array<{
            id: string;
            title: string;
            kind: string;
            status: string;
        }>;
        currentBlockThoughts?: Array<{
            id: string;
            text: string;
            beforeActivityId?: string | null;
        }>;
        heartbeatAt?: string | null;
        automaticRetryCount?: number;
        clearIntent?: {
            id: string;
            revision: number;
            reason: string;
            requestedAt?: string | null;
            completed?: boolean;
        } | null;
        suggestedHypotheses?: Array<{
            statement: string;
            rationale: string;
        }>;
        error?: {
            code: string;
            message: string;
            retryable?: boolean;
            source?: string | null;
            occurredAt?: string | null;
        } | null;
    };
    pendingInput: {
        prompt: string;
        missingFields?: Array<string>;
    } | null;
    errors: Array<{
        code: string;
        message: string;
        retryable?: boolean;
        source?: string | null;
        occurredAt?: string | null;
    }>;
    heartbeatAt: string | null;
    updatedAt: string;
    serverTime: string;
    startedAt?: string | null;
    finishedAt?: string | null;
    activeSince?: string | null;
    activeTimeElapsedSeconds?: number | null;
    investigatorScheduling?: {
        maxConcurrency?: number;
        availableSlots?: number;
        activeHypothesisIds?: Array<string>;
        queuedHypothesisIds?: Array<string>;
        nextHypothesisIds?: Array<string>;
    } | null;
    cancellationIntents?: Array<{
        id: string;
        scope: string;
        generation: number;
        reason: string;
        targetId?: string | null;
        childRunId?: number | null;
        requestedAt?: string | null;
        completed?: boolean;
    }>;
    steeringIntents?: Array<{
        id: string;
        requestId: string;
        instruction: string;
        target: string;
        targetId?: string | null;
        createdAt?: string | null;
        completed?: boolean;
    }>;
};
type RetrieveServiceAccountResponse = {
    id: string;
    name: string;
    scopes: Array<string>;
    projectIds: Array<string>;
    allProjects: boolean;
    ownerKind: string | null;
    dateCreated: string;
};
/**
 * Agent transcript and pending input are Seer-owned JSON payloads. Partial Markdown is available for text blocks while they run.
 */
type RetrieveanInvestigationBlockExecutionResponse = {
    id: string;
    status: string;
    blocks: Array<{
        [key: string]: unknown;
    }>;
    transcriptTruncated: boolean;
    pendingUserInput: {
        [key: string]: unknown;
    } | null;
    partialMarkdown: string | null;
    error: unknown;
};
type RetryCommandValidator = {
    /**
     * Discriminator identifying this source or command variant.
     *
     * * `retry`
     */
    type: 'retry';
    /**
     * Scope of the command.
     *
     * * `run`
     * * `hypothesis`
     * * `report`
     */
    target: 'run' | 'hypothesis' | 'report';
    /**
     * Required when target is hypothesis; use its ID from the latest projection.
     */
    targetId?: string | null;
};
type ScimMemberReplace = {
    sentryOrgRole: string;
};
type SavedQueryListResponse = Array<{
    /**
     * Saved environment filter
     */
    environment?: Array<string>;
    /**
     * Searches, fields and charts saved in the query
     */
    query?: Array<{
        /**
         * Fields shown in the samples table
         */
        fields?: Array<string> | null;
        /**
         * Field the samples are sorted by
         */
        orderby?: string | null;
        /**
         * Fields the aggregates are grouped by
         */
        groupby?: Array<string> | null;
        /**
         * Search query that filters the results
         */
        query?: string | null;
        /**
         * Charts shown for the query
         */
        visualize?: Array<{
            /**
             * Chart type used to plot the aggregates
             */
            chartType?: number;
            /**
             * Transformations applied to the plotted series
             */
            transformations?: Array<string>;
            /**
             * Aggregates to plot
             */
            yAxes: Array<string>;
        }> | null;
        /**
         * Aggregates and group-by fields shown in aggregate mode
         */
        aggregateField?: Array<{
            /**
             * Chart type used to plot the aggregates
             */
            chartType?: number;
            /**
             * Aggregates to plot
             */
            yAxes?: Array<string>;
            /**
             * Field to group the aggregates by
             */
            groupBy?: string;
            /**
             * Transformations applied to the plotted series
             */
            transformations?: Array<string>;
        }> | null;
        /**
         * Field the aggregate results are sorted by
         */
        aggregateOrderby?: string | null;
        /**
         * Metric the query reads, for metric queries
         */
        metric?: {
            /**
             * Unit of the metric. Null when it has none
             */
            unit?: string | null;
            /**
             * Name of the metric
             */
            name: string;
            /**
             * Type of the metric
             */
            type: 'counter' | 'gauge' | 'distribution' | 'histogram';
        } | null;
        /**
         * Whether the search query ignores letter case
         */
        caseInsensitive?: boolean;
        /**
         * Whether the query shows samples or aggregates
         */
        mode: 'samples' | 'aggregate';
    }>;
    /**
     * Saved relative time range, such as `24h`
     */
    statsPeriod?: string;
    /**
     * Saved absolute start time (ISO 8601)
     */
    start?: string;
    /**
     * Saved absolute end time (ISO 8601)
     */
    end?: string;
    /**
     * Saved resolution of the time series
     */
    interval?: string;
    /**
     * Saved queries across other event types
     */
    crossEvents?: Array<{
        /**
         * Metric the cross-event query reads, for metric queries
         */
        metric?: {
            /**
             * Unit of the metric. Null when it has none
             */
            unit?: string | null;
            /**
             * Name of the metric
             */
            name: string;
            /**
             * Type of the metric
             */
            type: 'counter' | 'gauge' | 'distribution' | 'histogram';
        } | null;
        /**
         * Search query of the cross-event query
         */
        query: string;
        /**
         * Event type the cross-event query targets
         */
        type: 'spans' | 'logs' | 'metrics';
    }>;
    /**
     * Agent names that filter AI conversations
     */
    agent?: Array<string>;
    /**
     * Whether only AI conversations with errors are shown
     */
    errorsOnly?: boolean;
    /**
     * ID of the saved query
     */
    id: string;
    /**
     * Name of the saved query
     */
    name: string;
    /**
     * IDs of the projects the query filters by. `[-1]` means all projects
     */
    projects: Array<number>;
    /**
     * Dataset the query reads
     */
    dataset: 'spans' | 'logs' | 'segment_spans' | 'metrics' | 'replays' | 'ai_conversations';
    /**
     * Whether the saved start time is outside the data retention period
     */
    expired: boolean;
    /**
     * When the query was created (ISO 8601)
     */
    dateAdded: string;
    /**
     * When the query was last edited (ISO 8601)
     */
    dateUpdated: string;
    /**
     * When the requesting user last opened the query. Null when they haven't
     */
    lastVisited: string | null;
    /**
     * User who created the query. Null when a token created it or the user is gone
     */
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * Whether the requesting user starred the query
     */
    starred: boolean;
    /**
     * Position in the requesting user's starred list. Null when not starred
     */
    position: number | null;
    /**
     * Whether Sentry provides the query
     */
    isPrebuilt: boolean;
    /**
     * What was dropped when the query was migrated from Discover. Null when it wasn't migrated
     */
    changedReason: {
        /**
         * Sort orders dropped when the query was migrated. Null when none were
         */
        orderby: Array<{
            [key: string]: string;
        }> | null;
        /**
         * Equations dropped when the query was migrated. Null when none were
         */
        equations: Array<{
            [key: string]: string | Array<string>;
        }> | null;
        /**
         * Columns dropped when the query was migrated
         */
        columns: Array<string>;
    } | null;
    /**
     * Whether to run the query faster but at lower accuracy or a balance of accuracy and speed
     */
    queryPriority: string;
    queryType: 'explore';
} | {
    /**
     * Names of the environments the query filters by
     */
    environment?: Array<string>;
    /**
     * Search query that filters the results
     */
    query?: string;
    /**
     * Fields, functions or equations the query requests
     */
    fields?: Array<string>;
    /**
     * Rendered column widths, in the same order as the query's fields
     */
    widths?: Array<string>;
    /**
     * Filter conditions, each as a [column, operator, value] triple
     */
    conditions?: Array<string>;
    /**
     * Aggregate functions to apply, each as a [function, column, alias] triple
     */
    aggregations?: Array<string>;
    /**
     * Saved relative time range, such as 14d
     */
    range?: string;
    /**
     * Saved start time (ISO 8601)
     */
    start?: string;
    /**
     * Saved end time (ISO 8601)
     */
    end?: string;
    /**
     * How the query results are ordered
     */
    orderby?: string;
    /**
     * Maximum number of rows to return
     */
    limit?: string;
    /**
     * Aggregate functions plotted on the chart
     */
    yAxis?: Array<string>;
    /**
     * Chart type for the saved query, such as default, top5, daily or bar
     */
    display?: string;
    /**
     * Number of top events' time series to show
     */
    topEvents?: number;
    /**
     * Resolution of the time series
     */
    interval?: string;
    /**
     * Explore query this saved query was migrated to. Null when there's none
     */
    exploreQuery?: {
        /**
         * Names of the environments the query filters by
         */
        environment?: Array<string>;
        /**
         * Queries shown in Explore
         */
        query?: Array<{
            /**
             * Fields shown in the samples table
             */
            fields?: Array<string> | null;
            /**
             * Field the samples are sorted by
             */
            orderby?: string | null;
            /**
             * Fields the aggregates are grouped by
             */
            groupby?: Array<string> | null;
            /**
             * Search query that filters the results
             */
            query?: string | null;
            /**
             * Charts shown for the query
             */
            visualize?: Array<{
                /**
                 * Chart type used to plot the aggregates
                 */
                chartType?: number;
                /**
                 * Transformations applied to the plotted series
                 */
                transformations?: Array<string>;
                /**
                 * Aggregates to plot
                 */
                yAxes: Array<string>;
            }> | null;
            /**
             * Aggregates and group-by fields shown in aggregate mode
             */
            aggregateField?: Array<{
                /**
                 * Chart type used to plot the aggregates
                 */
                chartType?: number;
                /**
                 * Aggregates to plot
                 */
                yAxes?: Array<string>;
                /**
                 * Field to group the aggregates by
                 */
                groupBy?: string;
                /**
                 * Transformations applied to the plotted series
                 */
                transformations?: Array<string>;
            }> | null;
            /**
             * Field the aggregate results are sorted by
             */
            aggregateOrderby?: string | null;
            /**
             * Metric the query reads, for metric queries
             */
            metric?: {
                /**
                 * Unit of the metric. Null when it has none
                 */
                unit?: string | null;
                /**
                 * Name of the metric
                 */
                name: string;
                /**
                 * Type of the metric
                 */
                type: 'counter' | 'gauge' | 'distribution' | 'histogram';
            } | null;
            /**
             * Whether the search query ignores letter case
             */
            caseInsensitive?: boolean;
            /**
             * Whether the query shows samples or aggregates
             */
            mode: 'samples' | 'aggregate';
        }>;
        /**
         * Relative time range of the query, such as 14d
         */
        statsPeriod?: string;
        /**
         * Start of the absolute time range (ISO 8601)
         */
        start?: string;
        /**
         * End of the absolute time range (ISO 8601)
         */
        end?: string;
        /**
         * Resolution of the time series
         */
        interval?: string;
        /**
         * ID of the Explore query
         */
        id: string;
        /**
         * Name of the Explore query
         */
        name: string;
        /**
         * IDs of the projects the query covers
         */
        projects: Array<number>;
        /**
         * Dataset the query reads
         */
        dataset: 'spans' | 'logs' | 'segment_spans' | 'metrics' | 'replays' | 'ai_conversations';
        /**
         * Whether the query's time range is outside the retention period
         */
        expired: boolean;
        /**
         * Whether Sentry provides the query
         */
        isPrebuilt: boolean;
        /**
         * Parts of the Discover query dropped by the migration. Null when none were
         */
        changedReason: {
            /**
             * Sort orders dropped when the query was migrated. Null when none were
             */
            orderby: Array<{
                [key: string]: string;
            }> | null;
            /**
             * Equations dropped when the query was migrated. Null when none were
             */
            equations: Array<{
                [key: string]: string | Array<string>;
            }> | null;
            /**
             * Columns dropped when the query was migrated
             */
            columns: Array<string>;
        } | null;
    } | null;
    /**
     * When the requesting user last viewed the query (ISO 8601)
     */
    lastVisited?: string | null;
    /**
     * Whether the requesting user starred the query
     */
    starred?: boolean;
    /**
     * Position of the query in the requesting user's starred list. Null when it isn't starred
     */
    position?: number | null;
    /**
     * ID of the saved query
     */
    id: string;
    /**
     * Name of the saved query
     */
    name: string;
    /**
     * IDs of the projects the query filters by. [-1] means all projects
     */
    projects: Array<number>;
    /**
     * Schema version of the saved query: 1 for the legacy shape, 2 for the current one
     */
    version: number;
    /**
     * Dataset the query runs on, such as error-events or transaction-like
     */
    queryDataset: string;
    /**
     * How the dataset was chosen: unknown, inferred, user or forced
     */
    datasetSource: string;
    /**
     * Whether the saved time range is outside data retention
     */
    expired: boolean;
    /**
     * When the saved query was created (ISO 8601)
     */
    dateCreated: string;
    /**
     * When the saved query was last updated (ISO 8601)
     */
    dateUpdated: string;
    /**
     * User who created the saved query
     */
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    queryType: 'discover';
}>;
type SavedQueryRef = {
    /**
     * Which product the saved query belongs to.
     *
     * * `discover`
     * * `explore`
     */
    type: 'discover' | 'explore';
    /**
     * The ID of the starred saved query.
     */
    query_id: number;
};
type SavedQueryStarredOrder = {
    /**
     * The starred saved queries in their new order. Each query may appear only once.
     */
    queries: Array<SavedQueryRef>;
};
type SavedWorkflowNotebookSummary = {
    version: number;
    summary: string;
};
type SeerWorkflowConfig = {
    slackChannel: {
        integrationId: string;
        channelId: string;
        channelName: string;
    } | null;
    id: string;
    strategy: string;
    enabled: boolean;
    version: number;
    projects: Array<number>;
    monitorIds: Array<number>;
    serviceAccount: {
        serviceAccountId: string;
        scopes: Array<string>;
        projectIds: Array<number>;
        allProjects: boolean;
    } | null;
    environments: Array<string>;
    filters: {
        [key: string]: unknown;
    };
    outputPolicy: {
        [key: string]: unknown;
    };
    seededDefault: string | null;
    actionSettings: {
        prompt?: string;
        skill?: 'agentic_triage';
    };
    cronSchedules: Array<{
        crontab: string;
        timezone: string;
    }> | null;
    nextFireAt: string | null;
    dateAdded: string;
    dateUpdated: string;
    dateLastRun?: string;
    lastRunStatus?: string | null;
    name?: string;
    createdBy?: string;
    updatedBy?: string;
};
type SeerWorkflowConfigListError = {
    detail: {
        [key: string]: string;
    };
};
type SeerWorkflowConfigs = {
    configs: Array<{
        slackChannel: {
            integrationId: string;
            channelId: string;
            channelName: string;
        } | null;
        id: string;
        strategy: string;
        enabled: boolean;
        version: number;
        projects: Array<number>;
        monitorIds: Array<number>;
        serviceAccount: {
            serviceAccountId: string;
            scopes: Array<string>;
            projectIds: Array<number>;
            allProjects: boolean;
        } | null;
        environments: Array<string>;
        filters: {
            [key: string]: unknown;
        };
        outputPolicy: {
            [key: string]: unknown;
        };
        seededDefault: string | null;
        actionSettings: {
            prompt?: string;
            skill?: 'agentic_triage';
        };
        cronSchedules: Array<{
            crontab: string;
            timezone: string;
        }> | null;
        nextFireAt: string | null;
        dateAdded: string;
        dateUpdated: string;
        dateLastRun?: string;
        lastRunStatus?: string | null;
        name?: string;
        createdBy?: string;
        updatedBy?: string;
    }>;
};
type SeerWorkflowManualRun = {
    runId: string;
};
type SeerWorkflowRunCreate = {
    runId: string;
};
type SeerWorkflowRunListError = {
    detail: string | {
        [key: string]: Array<string>;
    };
};
type SeerWorkflowRuns = {
    runs: Array<{
        id: string;
        configId: string;
        configName: string | null;
        strategy: string;
        trigger: {
            type: 'monitor';
            detectorId: string;
            detectorName: string | null;
            environment: string | null;
            eventId: string;
            groupExists: boolean;
            groupId: string;
            groupShortId: string | null;
            observedAt: string;
            occurrenceId: string;
            projectId: string;
        } | {
            type: 'cron';
        } | {
            type: 'manual';
            userId: string | null;
        } | null;
        dateAdded: string;
        dateUpdated: string;
        dateCompleted: string | null;
        executions: Array<{
            id: string;
            seerRunId: string | null;
            dateAdded: string;
            dateUpdated: string;
            dateCompleted: string | null;
            outputs: Array<{
                type: 'investigation';
                id: string;
                title: string;
            }>;
            status: 'queued' | 'running' | 'complete' | null;
        } | {
            id: string;
            seerRunId: string | null;
            dateAdded: string;
            dateUpdated: string;
            dateCompleted: string | null;
            outputs: Array<{
                type: 'investigation';
                id: string;
                title: string;
            }>;
            status: 'failed';
            error: {
                code: string;
                message: string;
            };
        }>;
        status: 'queued' | 'running' | 'complete' | null;
    } | {
        id: string;
        configId: string;
        configName: string | null;
        strategy: string;
        trigger: {
            type: 'monitor';
            detectorId: string;
            detectorName: string | null;
            environment: string | null;
            eventId: string;
            groupExists: boolean;
            groupId: string;
            groupShortId: string | null;
            observedAt: string;
            occurrenceId: string;
            projectId: string;
        } | {
            type: 'cron';
        } | {
            type: 'manual';
            userId: string | null;
        } | null;
        dateAdded: string;
        dateUpdated: string;
        dateCompleted: string | null;
        executions: Array<{
            id: string;
            seerRunId: string | null;
            dateAdded: string;
            dateUpdated: string;
            dateCompleted: string | null;
            outputs: Array<{
                type: 'investigation';
                id: string;
                title: string;
            }>;
            status: 'queued' | 'running' | 'complete' | null;
        } | {
            id: string;
            seerRunId: string | null;
            dateAdded: string;
            dateUpdated: string;
            dateCompleted: string | null;
            outputs: Array<{
                type: 'investigation';
                id: string;
                title: string;
            }>;
            status: 'failed';
            error: {
                code: string;
                message: string;
            };
        }>;
        status: 'failed' | 'rejected';
        error: {
            code: string;
            message: string;
        } | null;
    }>;
};
type SentryAppInstallation = {
    /**
     * Custom integration that's installed
     */
    app: {
        /**
         * UUID of the custom integration
         */
        uuid: string;
        /**
         * Slug of the custom integration
         */
        slug: string;
        /**
         * ID of the custom integration
         */
        sentryAppId: number;
    };
    /**
     * Organization the integration is installed in
     */
    organization: {
        /**
         * Slug of the organization the integration is installed in
         */
        slug: string;
        /**
         * ID of the organization the integration is installed in
         */
        id: number;
    };
    /**
     * UUID of the installation
     */
    uuid: string;
    /**
     * Status of the installation, such as pending or installed
     */
    status: string;
    /**
     * OAuth grant code for the installation. Only included for callers with the org:integrations scope
     */
    code?: string;
};
type SentryAppInstallationParser = {
    /**
     * The new status of the installation. The only accepted value is `installed`, which marks a pending installation as installed.
     */
    status: string;
};
type SentryAppStats = {
    totalInstalls: number;
    totalUninstalls: number;
    installStats: Array<Array<number>>;
    uninstallStats: Array<Array<number>>;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type ServerlessAction = {
    /**
     * The action to perform on the serverless function.
     *
     * * `enable`
     * * `disable`
     * * `updateVersion`
     */
    action: 'enable' | 'disable' | 'updateVersion';
    /**
     * The identifier of the serverless function to act on.
     */
    target: string;
};
type ServerlessFunction = {
    name: string;
    runtime: string;
    version: number;
    outOfDate: boolean;
    enabled: boolean;
};
type ServiceAccountCreate = {
    /**
     * The name of the service account.
     */
    name: string;
    /**
     * Scopes granted to the service account. You can only grant scopes you have.
     */
    scopes: Array<'alerts:read' | 'alerts:write' | 'attachment:read' | 'attachment:write' | 'bundle:read_only' | 'dashboard:read' | 'dashboard:write' | 'event:admin' | 'event:read' | 'event:write' | 'member:admin' | 'member:invite' | 'member:read' | 'member:write' | 'membership:admin' | 'membership:invite' | 'membership:read' | 'membership:write' | 'org:admin' | 'org:ci' | 'org:integrations' | 'org:read' | 'org:tokens' | 'org:write' | 'project:admin' | 'project:distribution' | 'project:read' | 'project:releases' | 'project:write' | 'replay:read' | 'replay:write' | 'saved_query:read' | 'saved_query:write' | 'seer:read' | 'seer:write' | 'team:admin' | 'team:read' | 'team:write' | 'user_preference:read' | 'user_preference:write'>;
    /**
     * Projects the service account can access. Must be empty when `allProjects` is true.
     */
    projectIds?: Array<number> | null;
    /**
     * Whether the service account can access every active project in the organization, including projects created later. Defaults to false. Setting it to true removes the account's listed projects and requires a role with access to all projects, such as Manager or Owner.
     */
    allProjects?: boolean;
};
type ServiceAccountGrant = {
    scopes: Array<'alerts:read' | 'alerts:write' | 'attachment:read' | 'attachment:write' | 'bundle:read_only' | 'dashboard:read' | 'dashboard:write' | 'event:admin' | 'event:read' | 'event:write' | 'member:admin' | 'member:invite' | 'member:read' | 'member:write' | 'membership:admin' | 'membership:invite' | 'membership:read' | 'membership:write' | 'org:admin' | 'org:ci' | 'org:integrations' | 'org:read' | 'org:tokens' | 'org:write' | 'project:admin' | 'project:distribution' | 'project:read' | 'project:releases' | 'project:write' | 'replay:read' | 'replay:write' | 'saved_query:read' | 'saved_query:write' | 'seer:read' | 'seer:write' | 'team:admin' | 'team:read' | 'team:write' | 'user_preference:read' | 'user_preference:write'>;
    projectIds?: Array<number>;
    allProjects?: boolean;
};
type ServiceAccountTokenCreate = {
    /**
     * The name of the token.
     */
    name: string;
    /**
     * Scopes granted to the token. Each must be granted to the account and held by you.
     */
    scopes: Array<string>;
    /**
     * When the token stops working. Defaults to 30 days from now. Send null for a token that never expires.
     */
    expiresAt?: string | null;
};
type ServiceAccountUpdate = {
    /**
     * The name of the service account.
     */
    name?: string;
    /**
     * Scopes granted to the service account. You can only grant scopes you have.
     */
    scopes?: Array<'alerts:read' | 'alerts:write' | 'attachment:read' | 'attachment:write' | 'bundle:read_only' | 'dashboard:read' | 'dashboard:write' | 'event:admin' | 'event:read' | 'event:write' | 'member:admin' | 'member:invite' | 'member:read' | 'member:write' | 'membership:admin' | 'membership:invite' | 'membership:read' | 'membership:write' | 'org:admin' | 'org:ci' | 'org:integrations' | 'org:read' | 'org:tokens' | 'org:write' | 'project:admin' | 'project:distribution' | 'project:read' | 'project:releases' | 'project:write' | 'replay:read' | 'replay:write' | 'saved_query:read' | 'saved_query:write' | 'seer:read' | 'seer:write' | 'team:admin' | 'team:read' | 'team:write' | 'user_preference:read' | 'user_preference:write'>;
    /**
     * Projects the service account can access. Must be empty when `allProjects` is true.
     */
    projectIds?: Array<number> | null;
    /**
     * Whether the service account can access every active project in the organization, including projects created later. Defaults to false. Setting it to true removes the account's listed projects and requires a role with access to all projects, such as Manager or Owner.
     */
    allProjects?: boolean;
};
type ServiceAccountViewerContextResponse = {
    viewerContext: string;
    expiresAt: string;
    scopes: Array<string>;
};
type SetHypothesisDispositionCommandValidator = {
    /**
     * Discriminator identifying this source or command variant.
     *
     * * `set_hypothesis_disposition`
     */
    type: 'set_hypothesis_disposition';
    /**
     * ID of the hypothesis from the latest projection.
     */
    hypothesisId: string;
    /**
     * Accept or reject a hypothesis; omit or pass null to clear the disposition.
     *
     * * `accepted`
     * * `rejected`
     */
    disposition?: 'accepted' | 'rejected' | null;
};
type SlackChannel = {
    integrationId: number;
    channelId?: string;
    channelName?: string;
};
type StartWorkflowRequest = {
    /**
     * The registered workflow name.
     */
    workflow: string;
    /**
     * Input fields declared by the workflow.
     */
    input: {
        [key: string]: unknown;
    };
    /**
     * A stable request ID used to deduplicate retries.
     */
    requestId: string;
    /**
     * Maximum attempts for a node.
     */
    maxAttempts?: number;
};
type SteerCommandValidator = {
    /**
     * Discriminator identifying this source or command variant.
     *
     * * `steer`
     */
    type: 'steer';
    /**
     * Scope of the command.
     *
     * * `workflow`
     * * `hypothesis`
     * * `report`
     * * `block`
     */
    target: 'workflow' | 'hypothesis' | 'report' | 'block';
    /**
     * Required for hypothesis targets and block steering; use the ID from the latest projection or block.
     */
    targetId?: string | null;
    /**
     * Guidance for the selected target, up to 4,000 characters.
     */
    instruction: string;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type SummaryWrite = {
    /**
     * Registered Seer writer attempt.
     */
    writerRunId: number;
    /**
     * ID of the saved embed block.
     */
    blockId: number;
    /**
     * Version of the block used to generate the finding.
     */
    version: number;
    /**
     * One sentence describing what the widget shows.
     */
    finding: string;
};
type SyntheticMetricBreach = {
    issueId: string;
    issueUrl: string;
    eventId: string;
};
/**
 * DRF's standard error-body shape: `{"detail": str}`.
 *
 * Use in `Response[T] | Response[DetailResponse]` annotations on endpoints
 * whose inline error returns are exactly `Response({"detail": "..."}, status=4xx)`.
 * Endpoints whose error bodies have richer or different shapes should
 * declare their own local TypedDicts instead.
 */
type SyntheticMetricBreachConflict = {
    detail: string;
};
/**
 * DRF's standard error-body shape: `{"detail": str}`.
 *
 * Use in `Response[T] | Response[DetailResponse]` annotations on endpoints
 * whose inline error returns are exactly `Response({"detail": "..."}, status=4xx)`.
 * Endpoints whose error bodies have richer or different shapes should
 * declare their own local TypedDicts instead.
 */
type SyntheticMetricBreachFailure = {
    detail: string;
};
/**
 * DRF's standard error-body shape: `{"detail": str}`.
 *
 * Use in `Response[T] | Response[DetailResponse]` annotations on endpoints
 * whose inline error returns are exactly `Response({"detail": "..."}, status=4xx)`.
 * Endpoints whose error bodies have richer or different shapes should
 * declare their own local TypedDicts instead.
 */
type SyntheticMetricBreachForbidden = {
    detail: string;
};
/**
 * DRF's standard error-body shape: `{"detail": str}`.
 *
 * Use in `Response[T] | Response[DetailResponse]` annotations on endpoints
 * whose inline error returns are exactly `Response({"detail": "..."}, status=4xx)`.
 * Endpoints whose error bodies have richer or different shapes should
 * declare their own local TypedDicts instead.
 */
type SyntheticMetricBreachNotFound = {
    detail: string;
};
/**
 * DRF's standard error-body shape: `{"detail": str}`.
 *
 * Use in `Response[T] | Response[DetailResponse]` annotations on endpoints
 * whose inline error returns are exactly `Response({"detail": "..."}, status=4xx)`.
 * Endpoints whose error bodies have richer or different shapes should
 * declare their own local TypedDicts instead.
 */
type SyntheticMetricBreachRateLimited = {
    detail: string;
};
type SyntheticMetricBreachRequest = {
    organizationId: number;
    monitorId: number;
};
/**
 * DRF's standard error-body shape: `{"detail": str}`.
 *
 * Use in `Response[T] | Response[DetailResponse]` annotations on endpoints
 * whose inline error returns are exactly `Response({"detail": "..."}, status=4xx)`.
 * Endpoints whose error bodies have richer or different shapes should
 * declare their own local TypedDicts instead.
 */
type SyntheticMetricBreachUnauthorized = {
    detail: string;
};
type SyntheticMetricBreachValidation = {
    detail: {
        [key: string]: unknown;
    };
};
type TagKeyResponse = {
    /**
     * Number of distinct values seen for the tag key
     */
    uniqueValues?: number | null;
    /**
     * Number of events counted for the tag key. For an issue tag, this is the issue's retained event count, including events without the tag
     */
    totalValues?: number | null;
    /**
     * Most frequent values of the tag key, ordered by count
     */
    topValues?: Array<{
        /**
         * Search query that matches events with the tag value. Only set for the user tag
         */
        query?: string | null;
        /**
         * Tag key, with the `sentry:` prefix removed from built-in keys
         */
        key: string;
        /**
         * Display label of the tag value. For the user tag, the `id:`, `email:`, `username:` or `ip:` prefix is removed
         */
        name: string | null;
        /**
         * Tag value
         */
        value: string | null;
        /**
         * Number of events with the tag value. Null for an empty value
         */
        count: number | null;
        /**
         * When the tag value was last seen (ISO 8601). Null for an empty value
         */
        lastSeen: string | null;
        /**
         * When the tag value was first seen (ISO 8601). Null for an empty value
         */
        firstSeen: string | null;
    }> | null;
    /**
     * Tag key, with the `sentry:` prefix removed from built-in keys
     */
    key: string;
    /**
     * Display label of the tag key
     */
    name: string;
};
type TeamKeyTransaction = {
    /**
     * The name of the transaction.
     */
    transaction: string;
    /**
     * The IDs of the teams to mark or unmark the transaction as key for.
     */
    team: Array<number>;
};
type TeamKeyTransactionsResponse = Array<{
    team: string;
    count: number;
    keyed: Array<{
        project_id: string;
        transaction: string;
    }>;
}>;
type TeamRoleAssignment = {
    /**
     * The slug of the team to assign the member to.
     */
    teamSlug: string;
    /**
     * The team role to assign. Use null for the default team role.
     *
     * * `contributor`
     * * `admin`
     */
    role: 'contributor' | 'admin' | null;
};
type TelemetryClassifierDetailsResponse = {
    id: string;
    projectId: string;
    name: string;
    resultAttribute: string;
    dataset: 'conversation' | 'trace_spans';
    filterQuery: string;
    status: 'disabled' | 'enabled';
    prebuiltClassifierKey: string | null;
    naturalLanguagePrompt: string | null;
    outputType: 'binary' | 'choice' | 'score';
    binaryThreshold: number | null;
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    dateAdded: string;
    dateUpdated: string;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type TelemetryClassifierRequest = {
    /**
     * The ID or slug of the project the classifier runs on.
     */
    project: string;
    name: string;
    /**
     * The attribute the classifier writes its result to, without the enrichment prefix. Must be unique per project.
     */
    result_attribute: string;
    /**
     * * `conversation` - Conversation
     * * `trace_spans` - Trace spans
     */
    dataset: 'conversation' | 'trace_spans';
    /**
     * Search query selecting the telemetry to classify.
     */
    filter_query?: string;
    /**
     * * `disabled` - Disabled
     * * `enabled` - Enabled
     */
    status?: 'disabled' | 'enabled';
    /**
     * Key of the prebuilt classifier to run.
     *
     * * `conversation_user_frustration`
     */
    prebuilt_classifier_key: 'conversation_user_frustration';
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type TelemetryClassifierUpdateRequest = {
    /**
     * * `disabled` - Disabled
     * * `enabled` - Enabled
     */
    status: 'disabled' | 'enabled';
};
type TraceItemAttributeValidateResponse = {
    attributes: {
        [key: string]: {
            valid: boolean;
            type?: 'string' | 'number' | 'boolean' | 'array';
            error?: string;
        };
    };
};
type TraceItemMetricContextResponse = {
    id: string;
    attributeName: string;
    attributeValue: string;
    dataset: string | null;
    attributeType: string | null;
    brief: string | null;
    additionalContext: string | null;
    dateCreated: string;
    dateUpdated: string;
};
type UpdateGroupNote = {
    /**
     * ID of the activity, or 0 for a first-seen item built from the issue
     */
    id: string;
    /**
     * ID to pass to the notes endpoints for a comment, otherwise null
     */
    commentId: string | null;
    /**
     * User who acted, or null for Sentry, an integration or a Sentry App
     */
    user: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * Sentry App that acted, if one did
     */
    sentry_app: {
        /**
         * ID of the Sentry App
         */
        id: string;
        /**
         * Name of the Sentry App
         */
        name: string;
        /**
         * Slug of the Sentry App
         */
        slug: string;
        /**
         * Avatars of the Sentry App
         */
        avatars: Array<{
            /**
             * Avatar type: `default` or `upload`
             */
            avatarType: string;
            /**
             * Unique identifier of the uploaded avatar file, or an empty string if none is set
             */
            avatarUuid: string;
            /**
             * Absolute URL of the avatar image
             */
            avatarUrl: string;
            /**
             * Whether this is the color logo (`true`) or the simple icon (`false`)
             */
            color: boolean;
            /**
             * Kind of image: `logo` for the color logo or `icon` for the simple icon
             */
            photoType: string;
        }>;
    } | null;
    /**
     * Type of the activity, which decides the shape of data
     */
    type: string;
    /**
     * Details of the activity, which depend on type
     */
    data: {
        [key: string]: unknown;
    };
    /**
     * When the activity happened (ISO 8601)
     */
    dateCreated: string;
    source: string | null;
};
type UpdateProjectReleaseResponse = {
    /**
     * Version control reference, such as a commit SHA or tag
     */
    ref?: string | null;
    /**
     * Release URL
     */
    url?: string | null;
    /**
     * When the release went live (ISO 8601)
     */
    dateReleased?: string | null;
    /**
     * When the release was created (ISO 8601)
     */
    dateCreated?: string | null;
    /**
     * When the release started (ISO 8601)
     */
    dateStarted?: string | null;
    /**
     * Release owner
     */
    owner?: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    /**
     * Most recent commit in the release
     */
    lastCommit?: {
        /**
         * Commit SHA
         */
        id: string;
        /**
         * Commit message
         */
        message: string | null;
        /**
         * When the commit was made (ISO 8601)
         */
        dateCreated: string;
        /**
         * Pull request the commit belongs to
         */
        pullRequest: {
            /**
             * Number or key of the pull request in the provider
             */
            id: string;
            /**
             * Title of the pull request
             */
            title: string | null;
            /**
             * Description of the pull request
             */
            message: string | null;
            /**
             * When Sentry recorded the pull request (ISO 8601)
             */
            dateCreated: string;
            /**
             * When the pull request was merged (ISO 8601). Null when it isn't merged
             */
            mergedAt: string | null;
            /**
             * State of the pull request: merged, open, closed, draft or unknown. Null when not known
             */
            status: 'merged' | 'open' | 'closed' | 'draft' | 'unknown' | null;
            /**
             * Repository of the pull request
             */
            repository: {
                /**
                 * URL of the repository
                 */
                url?: string | null;
                /**
                 * Provider of the repository, with its id and name
                 */
                provider?: {
                    [key: string]: string;
                };
                /**
                 * Status of the repository
                 */
                status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                /**
                 * ID of the repository's integration. Null for repositories added without an integration
                 */
                integrationId?: string | null;
                /**
                 * Identifier of the repository in the provider, such as owner/name
                 */
                externalSlug?: string | null;
                /**
                 * ID of the repository in the provider
                 */
                externalId?: string | null;
                /**
                 * Settings of the repository. Only set when expand includes settings. Null when it has none
                 */
                settings?: {
                    /**
                     * Whether AI code review is on for the repository
                     */
                    enabledCodeReview: boolean;
                    /**
                     * Pull request events that start a code review: on_new_commit or on_ready_for_review
                     */
                    codeReviewTriggers: Array<string>;
                } | null;
                /**
                 * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                 */
                projects?: Array<{
                    /**
                     * ID of the project
                     */
                    id: string;
                    /**
                     * Slug of the project
                     */
                    slug: string;
                    /**
                     * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                     */
                    source: string;
                    /**
                     * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                     */
                    sourceRoots: Array<string>;
                }>;
                /**
                 * ID of the repository
                 */
                id: string;
                /**
                 * Name of the repository, such as owner/name
                 */
                name: string;
                /**
                 * When the repository was added to Sentry (ISO 8601)
                 */
                dateCreated: string;
            };
            /**
             * Author of the pull request, or an empty object when it has none
             */
            author: {
                /**
                 * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                 */
                identities?: Array<{
                    /**
                     * SSO identity ID
                     */
                    id: string;
                    /**
                     * User's identifier at the auth provider
                     */
                    name: string;
                    /**
                     * Organization the auth provider belongs to
                     */
                    organization: {
                        /**
                         * Organization slug
                         */
                        slug: string;
                        /**
                         * Organization name
                         */
                        name: string;
                    };
                    /**
                     * Auth provider of the identity
                     */
                    provider: {
                        /**
                         * Auth provider key, such as google or saml2
                         */
                        id: string;
                        /**
                         * Display name of the auth provider
                         */
                        name: string;
                    };
                    /**
                     * When the identity was last verified by signing in through the auth provider
                     */
                    dateVerified: string;
                    /**
                     * When the identity was last synced from the auth provider
                     */
                    dateSynced: string;
                }>;
                /**
                 * User avatar
                 */
                avatar?: {
                    /**
                     * Avatar type
                     */
                    avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                    /**
                     * ID of the uploaded avatar image, or null
                     */
                    avatarUuid?: string | null;
                    /**
                     * URL of the avatar image, or null if none is set
                     */
                    avatarUrl?: string | null;
                };
                /**
                 * Two-factor authenticators of the user, without backup methods such as recovery codes
                 */
                authenticators?: Array<{
                    /**
                     * Authenticator ID
                     */
                    id: string;
                    /**
                     * Authenticator type, such as totp, sms, u2f or recovery
                     */
                    type: string;
                    /**
                     * Display name of the authenticator type
                     */
                    name: string;
                    /**
                     * When the authenticator was added
                     */
                    dateCreated: string;
                    /**
                     * When the authenticator was last used, or null
                     */
                    dateUsed: string | null;
                }>;
                /**
                 * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                 */
                canReset2fa?: boolean;
                /**
                 * User ID
                 */
                id: string;
                /**
                 * Display name: the user's name, or their email or username if no name is set
                 */
                name: string;
                /**
                 * Username
                 */
                username: string;
                /**
                 * Primary email address
                 */
                email: string;
                /**
                 * Gravatar URL for the primary email address
                 */
                avatarUrl: string;
                /**
                 * Whether the account is active
                 */
                isActive: boolean;
                /**
                 * Whether the account is suspended. Suspended users can't sign in
                 */
                isSuspended: boolean;
                /**
                 * Whether the user has a password set
                 */
                hasPasswordAuth: boolean;
                /**
                 * Whether the account is managed, which stops the user from changing their username, password and similar details
                 */
                isManaged: boolean;
                /**
                 * When the account was created
                 */
                dateJoined: string;
                /**
                 * When the user last signed in, or null
                 */
                lastLogin: string | null;
                /**
                 * Whether the user has two-factor authentication enabled
                 */
                has2fa: boolean;
                /**
                 * When the user was last active, or null
                 */
                lastActive: string | null;
                /**
                 * Whether the user is a superuser
                 */
                isSuperuser: boolean;
                /**
                 * Whether the user has staff status
                 */
                isStaff: boolean;
                /**
                 * Deprecated. Always an empty object
                 */
                experiments: {
                    [key: string]: string;
                };
                /**
                 * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                 */
                emails: Array<{
                    /**
                     * Email ID
                     */
                    id: string;
                    /**
                     * Email address
                     */
                    email: string;
                    /**
                     * Whether the email address is verified
                     */
                    is_verified: boolean;
                }>;
            } | {
                /**
                 * Commit author name
                 */
                name: string | null;
                /**
                 * Commit author email
                 */
                email: string;
            } | {
                [key: string]: unknown;
            };
            /**
             * URL of the pull request in the provider, or null when the provider can't build one
             */
            externalUrl: string | null;
        } | null;
        /**
         * How the commit was found as a suspect commit: via commit in release or via SCM integration. Empty for other commits
         */
        suspectCommitType: string;
        /**
         * Repository the commit belongs to
         */
        repository?: {
            /**
             * URL of the repository
             */
            url?: string | null;
            /**
             * Provider of the repository, with its id and name
             */
            provider?: {
                [key: string]: string;
            };
            /**
             * Status of the repository
             */
            status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
            /**
             * ID of the repository's integration. Null for repositories added without an integration
             */
            integrationId?: string | null;
            /**
             * Identifier of the repository in the provider, such as owner/name
             */
            externalSlug?: string | null;
            /**
             * ID of the repository in the provider
             */
            externalId?: string | null;
            /**
             * Settings of the repository. Only set when expand includes settings. Null when it has none
             */
            settings?: {
                /**
                 * Whether AI code review is on for the repository
                 */
                enabledCodeReview: boolean;
                /**
                 * Pull request events that start a code review: on_new_commit or on_ready_for_review
                 */
                codeReviewTriggers: Array<string>;
            } | null;
            /**
             * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
             */
            projects?: Array<{
                /**
                 * ID of the project
                 */
                id: string;
                /**
                 * Slug of the project
                 */
                slug: string;
                /**
                 * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                 */
                source: string;
                /**
                 * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                 */
                sourceRoots: Array<string>;
            }>;
            /**
             * ID of the repository
             */
            id: string;
            /**
             * Name of the repository, such as owner/name
             */
            name: string;
            /**
             * When the repository was added to Sentry (ISO 8601)
             */
            dateCreated: string;
        };
        /**
         * Author of the commit: a Sentry user when the email matches one, otherwise the name and email from the commit
         */
        author?: {
            /**
             * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
             */
            identities?: Array<{
                /**
                 * SSO identity ID
                 */
                id: string;
                /**
                 * User's identifier at the auth provider
                 */
                name: string;
                /**
                 * Organization the auth provider belongs to
                 */
                organization: {
                    /**
                     * Organization slug
                     */
                    slug: string;
                    /**
                     * Organization name
                     */
                    name: string;
                };
                /**
                 * Auth provider of the identity
                 */
                provider: {
                    /**
                     * Auth provider key, such as google or saml2
                     */
                    id: string;
                    /**
                     * Display name of the auth provider
                     */
                    name: string;
                };
                /**
                 * When the identity was last verified by signing in through the auth provider
                 */
                dateVerified: string;
                /**
                 * When the identity was last synced from the auth provider
                 */
                dateSynced: string;
            }>;
            /**
             * User avatar
             */
            avatar?: {
                /**
                 * Avatar type
                 */
                avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                /**
                 * ID of the uploaded avatar image, or null
                 */
                avatarUuid?: string | null;
                /**
                 * URL of the avatar image, or null if none is set
                 */
                avatarUrl?: string | null;
            };
            /**
             * Two-factor authenticators of the user, without backup methods such as recovery codes
             */
            authenticators?: Array<{
                /**
                 * Authenticator ID
                 */
                id: string;
                /**
                 * Authenticator type, such as totp, sms, u2f or recovery
                 */
                type: string;
                /**
                 * Display name of the authenticator type
                 */
                name: string;
                /**
                 * When the authenticator was added
                 */
                dateCreated: string;
                /**
                 * When the authenticator was last used, or null
                 */
                dateUsed: string | null;
            }>;
            /**
             * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
             */
            canReset2fa?: boolean;
            /**
             * User ID
             */
            id: string;
            /**
             * Display name: the user's name, or their email or username if no name is set
             */
            name: string;
            /**
             * Username
             */
            username: string;
            /**
             * Primary email address
             */
            email: string;
            /**
             * Gravatar URL for the primary email address
             */
            avatarUrl: string;
            /**
             * Whether the account is active
             */
            isActive: boolean;
            /**
             * Whether the account is suspended. Suspended users can't sign in
             */
            isSuspended: boolean;
            /**
             * Whether the user has a password set
             */
            hasPasswordAuth: boolean;
            /**
             * Whether the account is managed, which stops the user from changing their username, password and similar details
             */
            isManaged: boolean;
            /**
             * When the account was created
             */
            dateJoined: string;
            /**
             * When the user last signed in, or null
             */
            lastLogin: string | null;
            /**
             * Whether the user has two-factor authentication enabled
             */
            has2fa: boolean;
            /**
             * When the user was last active, or null
             */
            lastActive: string | null;
            /**
             * Whether the user is a superuser
             */
            isSuperuser: boolean;
            /**
             * Whether the user has staff status
             */
            isStaff: boolean;
            /**
             * Deprecated. Always an empty object
             */
            experiments: {
                [key: string]: string;
            };
            /**
             * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
             */
            emails: Array<{
                /**
                 * Email ID
                 */
                id: string;
                /**
                 * Email address
                 */
                email: string;
                /**
                 * Whether the email address is verified
                 */
                is_verified: boolean;
            }>;
        } | {
            /**
             * Commit author name
             */
            name: string | null;
            /**
             * Commit author email
             */
            email: string;
        } | {
            [key: string]: unknown;
        };
    } | null;
    /**
     * Most recent deploy of the release
     */
    lastDeploy?: {
        /**
         * When the deploy started (ISO 8601)
         */
        dateStarted?: string | null;
        /**
         * URL of the deploy
         */
        url?: string | null;
        /**
         * ID of the deploy
         */
        id: string;
        /**
         * Environment the release was deployed to
         */
        environment: string;
        /**
         * When the deploy finished (ISO 8601)
         */
        dateFinished: string;
        /**
         * Name of the deploy
         */
        name: string | null;
    } | null;
    /**
     * When the release received its first event (ISO 8601)
     */
    firstEvent?: string | null;
    /**
     * When the release received its most recent event (ISO 8601)
     */
    lastEvent?: string | null;
    /**
     * Session bounds and neighboring release versions in the current project, when a project is requested
     */
    currentProjectMeta?: {
        /**
         * Start of the release's sessions in the project (ISO 8601)
         */
        sessionsLowerBound?: string | null;
        /**
         * End of the release's sessions in the project (ISO 8601)
         */
        sessionsUpperBound?: string | null;
        /**
         * Version of the next release in the project
         */
        nextReleaseVersion?: string | null;
        /**
         * Version of the previous release in the project
         */
        prevReleaseVersion?: string | null;
        /**
         * Version of the first release in the project
         */
        firstReleaseVersion?: string | null;
        /**
         * Version of the latest release in the project
         */
        lastReleaseVersion?: string | null;
    } | null;
    /**
     * User agent of the client that created the release
     */
    userAgent?: string | null;
    /**
     * Adoption stage of the release in each project, keyed by project slug
     */
    adoptionStages?: {
        [key: string]: {
            /**
             * Adoption stage of the release
             */
            stage: 'adopted' | 'low_adoption' | 'replaced';
            /**
             * When the release was adopted (ISO 8601)
             */
            adopted: string | null;
            /**
             * When the release stopped being adopted (ISO 8601)
             */
            unadopted: string | null;
        };
    } | null;
    /**
     * Release ID
     */
    id: number;
    /**
     * Version of the release
     */
    version: string;
    /**
     * Number of new issues first seen in the release
     */
    newGroups: number;
    /**
     * Release status
     */
    status: 'open' | 'archived';
    /**
     * Shortened release version
     */
    shortVersion: string;
    /**
     * Parsed version information
     */
    versionInfo: {
        /**
         * Human-readable version, such as 1.0.0 (123)
         */
        description?: string;
        /**
         * Package name parsed from the release version, such as com.example.app
         */
        package: string | null;
        /**
         * Parsed version: the raw string, plus major, minor, patch, pre, buildCode and components when it's a semantic version
         */
        version: {
            /**
             * Major version
             */
            major?: number;
            /**
             * Minor version
             */
            minor?: number;
            /**
             * Patch version
             */
            patch?: number;
            /**
             * Pre-release identifier, such as rc1
             */
            pre?: string | null;
            /**
             * Build code, such as 123
             */
            buildCode?: string | null;
            /**
             * Number of version components given
             */
            components?: number;
            /**
             * Version string the release was created with
             */
            raw: string;
        };
        /**
         * Build hash parsed from the release version
         */
        buildHash: string | null;
    } | null;
    /**
     * Extra data stored on the release
     */
    data: {
        [key: string]: unknown;
    };
    /**
     * Number of commits in the release
     */
    commitCount: number;
    /**
     * Number of deploys of the release
     */
    deployCount: number;
    /**
     * Authors of the release's commits
     */
    authors: Array<{
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | {
        /**
         * Commit author name
         */
        name: string | null;
        /**
         * Commit author email
         */
        email: string;
    }>;
    /**
     * Projects in the release
     */
    projects: Array<{
        /**
         * Release health data for the project. Only included when health data is requested
         */
        healthData?: {
            /**
             * Median session duration in seconds
             */
            durationP50?: number | null;
            /**
             * 90th percentile session duration in seconds
             */
            durationP90?: number | null;
            /**
             * Percentage of users who didn't experience a crash
             */
            crashFreeUsers?: number | null;
            /**
             * Percentage of sessions that didn't crash
             */
            crashFreeSessions?: number | null;
            /**
             * Total number of users in the release
             */
            totalUsers?: number | null;
            /**
             * Number of users in the release over the last 24 hours
             */
            totalUsers24h?: number | null;
            /**
             * Number of users in the project over the last 24 hours
             */
            totalProjectUsers24h?: number | null;
            /**
             * Total number of sessions in the release
             */
            totalSessions?: number | null;
            /**
             * Number of sessions in the release over the last 24 hours
             */
            totalSessions24h?: number | null;
            /**
             * Number of sessions in the project over the last 24 hours
             */
            totalProjectSessions24h?: number | null;
            /**
             * Percentage of the project's users over the last 24 hours that were on the release
             */
            adoption?: number | null;
            /**
             * Percentage of the project's sessions over the last 24 hours that were on the release
             */
            sessionsAdoption?: number | null;
            /**
             * Number of crashed sessions
             */
            sessionsCrashed: number;
            /**
             * Number of sessions with errors
             */
            sessionsErrored: number;
            /**
             * Whether the release has session data
             */
            hasHealthData: boolean;
            /**
             * Session or user counts over time, keyed by stats period
             */
            stats: {
                [key: string]: Array<Array<number>>;
            };
        } | null;
        /**
         * When the release was released in the project (ISO 8601)
         */
        dateReleased?: string | null;
        /**
         * When the release was created (ISO 8601)
         */
        dateCreated?: string | null;
        /**
         * When work on the release started (ISO 8601)
         */
        dateStarted?: string | null;
        /**
         * ID of the project
         */
        id: number;
        /**
         * Slug of the project
         */
        slug: string;
        /**
         * Name of the project
         */
        name: string;
        /**
         * Platform of the project
         */
        platform: string | null;
        /**
         * Platforms of the project
         */
        platforms: Array<string> | null;
        /**
         * Whether the release has session data in the project
         */
        hasHealthData: boolean;
        /**
         * Number of new issues first seen in the release in the project
         */
        newGroups: number;
    }>;
};
type UpdateServiceAccountResponse = {
    id: string;
    name: string;
    scopes: Array<string>;
    projectIds: Array<string>;
    allProjects: boolean;
    ownerKind: string | null;
    dateCreated: string;
};
type UpdateTelemetryClassifierResponse = {
    id: string;
    projectId: string;
    name: string;
    resultAttribute: string;
    dataset: 'conversation' | 'trace_spans';
    filterQuery: string;
    status: 'disabled' | 'enabled';
    prebuiltClassifierKey: string | null;
    naturalLanguagePrompt: string | null;
    outputType: 'binary' | 'choice' | 'score';
    binaryThreshold: number | null;
    createdBy: {
        /**
         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
         */
        identities?: Array<{
            /**
             * SSO identity ID
             */
            id: string;
            /**
             * User's identifier at the auth provider
             */
            name: string;
            /**
             * Organization the auth provider belongs to
             */
            organization: {
                /**
                 * Organization slug
                 */
                slug: string;
                /**
                 * Organization name
                 */
                name: string;
            };
            /**
             * Auth provider of the identity
             */
            provider: {
                /**
                 * Auth provider key, such as google or saml2
                 */
                id: string;
                /**
                 * Display name of the auth provider
                 */
                name: string;
            };
            /**
             * When the identity was last verified by signing in through the auth provider
             */
            dateVerified: string;
            /**
             * When the identity was last synced from the auth provider
             */
            dateSynced: string;
        }>;
        /**
         * User avatar
         */
        avatar?: {
            /**
             * Avatar type
             */
            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
            /**
             * ID of the uploaded avatar image, or null
             */
            avatarUuid?: string | null;
            /**
             * URL of the avatar image, or null if none is set
             */
            avatarUrl?: string | null;
        };
        /**
         * Two-factor authenticators of the user, without backup methods such as recovery codes
         */
        authenticators?: Array<{
            /**
             * Authenticator ID
             */
            id: string;
            /**
             * Authenticator type, such as totp, sms, u2f or recovery
             */
            type: string;
            /**
             * Display name of the authenticator type
             */
            name: string;
            /**
             * When the authenticator was added
             */
            dateCreated: string;
            /**
             * When the authenticator was last used, or null
             */
            dateUsed: string | null;
        }>;
        /**
         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
         */
        canReset2fa?: boolean;
        /**
         * User ID
         */
        id: string;
        /**
         * Display name: the user's name, or their email or username if no name is set
         */
        name: string;
        /**
         * Username
         */
        username: string;
        /**
         * Primary email address
         */
        email: string;
        /**
         * Gravatar URL for the primary email address
         */
        avatarUrl: string;
        /**
         * Whether the account is active
         */
        isActive: boolean;
        /**
         * Whether the account is suspended. Suspended users can't sign in
         */
        isSuspended: boolean;
        /**
         * Whether the user has a password set
         */
        hasPasswordAuth: boolean;
        /**
         * Whether the account is managed, which stops the user from changing their username, password and similar details
         */
        isManaged: boolean;
        /**
         * When the account was created
         */
        dateJoined: string;
        /**
         * When the user last signed in, or null
         */
        lastLogin: string | null;
        /**
         * Whether the user has two-factor authentication enabled
         */
        has2fa: boolean;
        /**
         * When the user was last active, or null
         */
        lastActive: string | null;
        /**
         * Whether the user is a superuser
         */
        isSuperuser: boolean;
        /**
         * Whether the user has staff status
         */
        isStaff: boolean;
        /**
         * Deprecated. Always an empty object
         */
        experiments: {
            [key: string]: string;
        };
        /**
         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
         */
        emails: Array<{
            /**
             * Email ID
             */
            id: string;
            /**
             * Email address
             */
            email: string;
            /**
             * Whether the email address is verified
             */
            is_verified: boolean;
        }>;
    } | null;
    dateAdded: string;
    dateUpdated: string;
};
type UptimeAlertList = Array<{
    /**
     * URL the check requests
     */
    url: string;
    /**
     * HTTP method of the check request, such as GET
     */
    method: string;
    /**
     * Body of the check request. Null when it has none
     */
    body: string | null;
    /**
     * Headers of the check request, each a name and value pair
     */
    headers: Array<Array<string>>;
    /**
     * How often the check runs, in seconds
     */
    intervalSeconds: number;
    /**
     * How long the check waits for a response, in milliseconds
     */
    timeoutMs: number;
    /**
     * Whether the check request samples a trace
     */
    traceSampling: boolean;
    /**
     * Whether failed checks capture the response body and headers
     */
    responseCaptureEnabled: boolean;
    /**
     * Assertion the response must pass. Null when the check has none
     */
    assertion: {
        /**
         * All possible assertion operations
         */
        root?: {
            /**
             * Operation, always and
             */
            op?: 'and';
            /**
             * Operations that must all pass
             */
            children?: Array<{
                [key: string]: unknown;
            }>;
        } | {
            /**
             * Operation, always or
             */
            op?: 'or';
            /**
             * Operations of which at least one must pass
             */
            children?: Array<{
                [key: string]: unknown;
            }>;
        } | {
            /**
             * Operation, always not
             */
            op?: 'not';
            /**
             * All possible assertion operations. Its fields are the same as the one this is inside, so they're left out here.
             */
            operand?: {
                [key: string]: unknown;
            };
        } | {
            /**
             * HTTP status code to compare the response status code against
             */
            value?: number;
            /**
             * The kind of comparison to make.
             */
            operator?: 'always' | 'never' | 'less_than' | 'greater_than' | 'equals' | 'not_equals';
        } | {
            /**
             * Operation, always json_path
             */
            op?: 'json_path';
            /**
             * JSONPath query to run on the response body
             */
            value?: string;
            /**
             * The kind of comparison to make.
             */
            operator?: 'always' | 'never' | 'less_than' | 'greater_than' | 'equals' | 'not_equals' | null;
            /**
             * An operand for comparison against json path values
             */
            operand?: {
                /**
                 * Kind of operand, always glob
                 */
                header_op?: 'glob';
                /**
                 * The actual glob pattern, as a string
                 */
                pattern?: {
                    /**
                     * Glob pattern
                     */
                    value?: string;
                };
            } | {
                /**
                 * Kind of operand, always literal
                 */
                jsonpath_op?: 'literal';
                /**
                 * Value to compare the query result against
                 */
                value?: string;
            } | {
                /**
                 * Kind of operand, always none
                 */
                header_op?: 'none';
            } | null;
        } | {
            /**
             * The kind of comparison to make.
             */
            key_op?: 'always' | 'never' | 'less_than' | 'greater_than' | 'equals' | 'not_equals';
            /**
             * A operand for comparison against HTTP header keys and values
             */
            key_operand?: {
                /**
                 * Kind of operand, always glob
                 */
                header_op?: 'glob';
                /**
                 * The actual glob pattern, as a string
                 */
                pattern?: {
                    /**
                     * Glob pattern
                     */
                    value?: string;
                };
            } | {
                /**
                 * Kind of operand, always literal
                 */
                header_op?: 'literal';
                /**
                 * Value to compare the header key or value against
                 */
                value?: string;
            } | {
                /**
                 * Kind of operand, always none
                 */
                header_op?: 'none';
            };
            /**
             * The kind of comparison to make.
             */
            value_op?: 'always' | 'never' | 'less_than' | 'greater_than' | 'equals' | 'not_equals';
            /**
             * A operand for comparison against HTTP header keys and values
             */
            value_operand?: {
                /**
                 * Kind of operand, always glob
                 */
                header_op?: 'glob';
                /**
                 * The actual glob pattern, as a string
                 */
                pattern?: {
                    /**
                     * Glob pattern
                     */
                    value?: string;
                };
            } | {
                /**
                 * Kind of operand, always literal
                 */
                header_op?: 'literal';
                /**
                 * Value to compare the header key or value against
                 */
                value?: string;
            } | {
                /**
                 * Kind of operand, always none
                 */
                header_op?: 'none';
            };
        };
    } | null;
    id: string;
    projectSlug: string;
    environment: string | null;
    name: string;
    status: string;
    uptimeStatus: number;
    mode: number;
    owner: {
        /**
         * Whether the actor is a user or a team
         */
        type: 'user' | 'team';
        /**
         * ID of the user or team
         */
        id: string;
        /**
         * Display name of the user, or slug of the team
         */
        name: string;
        /**
         * Email address of the user. Only set for users
         */
        email?: string;
    };
    recoveryThreshold: number;
    downtimeThreshold: number;
}>;
type UptimeDetector = {
    /**
     * URL the check requests
     */
    url: string;
    /**
     * HTTP method of the check request, such as GET
     */
    method: string;
    /**
     * Body of the check request. Null when it has none
     */
    body: string | null;
    /**
     * Headers of the check request, each a name and value pair
     */
    headers: Array<Array<string>>;
    /**
     * How often the check runs, in seconds
     */
    intervalSeconds: number;
    /**
     * How long the check waits for a response, in milliseconds
     */
    timeoutMs: number;
    /**
     * Whether the check request samples a trace
     */
    traceSampling: boolean;
    /**
     * Whether failed checks capture the response body and headers
     */
    responseCaptureEnabled: boolean;
    /**
     * Assertion the response must pass. Null when the check has none
     */
    assertion: {
        /**
         * All possible assertion operations
         */
        root?: {
            /**
             * Operation, always and
             */
            op?: 'and';
            /**
             * Operations that must all pass
             */
            children?: Array<{
                [key: string]: unknown;
            }>;
        } | {
            /**
             * Operation, always or
             */
            op?: 'or';
            /**
             * Operations of which at least one must pass
             */
            children?: Array<{
                [key: string]: unknown;
            }>;
        } | {
            /**
             * Operation, always not
             */
            op?: 'not';
            /**
             * All possible assertion operations. Its fields are the same as the one this is inside, so they're left out here.
             */
            operand?: {
                [key: string]: unknown;
            };
        } | {
            /**
             * HTTP status code to compare the response status code against
             */
            value?: number;
            /**
             * The kind of comparison to make.
             */
            operator?: 'always' | 'never' | 'less_than' | 'greater_than' | 'equals' | 'not_equals';
        } | {
            /**
             * Operation, always json_path
             */
            op?: 'json_path';
            /**
             * JSONPath query to run on the response body
             */
            value?: string;
            /**
             * The kind of comparison to make.
             */
            operator?: 'always' | 'never' | 'less_than' | 'greater_than' | 'equals' | 'not_equals' | null;
            /**
             * An operand for comparison against json path values
             */
            operand?: {
                /**
                 * Kind of operand, always glob
                 */
                header_op?: 'glob';
                /**
                 * The actual glob pattern, as a string
                 */
                pattern?: {
                    /**
                     * Glob pattern
                     */
                    value?: string;
                };
            } | {
                /**
                 * Kind of operand, always literal
                 */
                jsonpath_op?: 'literal';
                /**
                 * Value to compare the query result against
                 */
                value?: string;
            } | {
                /**
                 * Kind of operand, always none
                 */
                header_op?: 'none';
            } | null;
        } | {
            /**
             * The kind of comparison to make.
             */
            key_op?: 'always' | 'never' | 'less_than' | 'greater_than' | 'equals' | 'not_equals';
            /**
             * A operand for comparison against HTTP header keys and values
             */
            key_operand?: {
                /**
                 * Kind of operand, always glob
                 */
                header_op?: 'glob';
                /**
                 * The actual glob pattern, as a string
                 */
                pattern?: {
                    /**
                     * Glob pattern
                     */
                    value?: string;
                };
            } | {
                /**
                 * Kind of operand, always literal
                 */
                header_op?: 'literal';
                /**
                 * Value to compare the header key or value against
                 */
                value?: string;
            } | {
                /**
                 * Kind of operand, always none
                 */
                header_op?: 'none';
            };
            /**
             * The kind of comparison to make.
             */
            value_op?: 'always' | 'never' | 'less_than' | 'greater_than' | 'equals' | 'not_equals';
            /**
             * A operand for comparison against HTTP header keys and values
             */
            value_operand?: {
                /**
                 * Kind of operand, always glob
                 */
                header_op?: 'glob';
                /**
                 * The actual glob pattern, as a string
                 */
                pattern?: {
                    /**
                     * Glob pattern
                     */
                    value?: string;
                };
            } | {
                /**
                 * Kind of operand, always literal
                 */
                header_op?: 'literal';
                /**
                 * Value to compare the header key or value against
                 */
                value?: string;
            } | {
                /**
                 * Kind of operand, always none
                 */
                header_op?: 'none';
            };
        };
    } | null;
    id: string;
    projectSlug: string;
    environment: string | null;
    name: string;
    status: string;
    uptimeStatus: number;
    mode: number;
    owner: {
        /**
         * Whether the actor is a user or a team
         */
        type: 'user' | 'team';
        /**
         * ID of the user or team
         */
        id: string;
        /**
         * Display name of the user, or slug of the team
         */
        name: string;
        /**
         * Email address of the user. Only set for users
         */
        email?: string;
    };
    recoveryThreshold: number;
    downtimeThreshold: number;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type UptimeMonitorValidator = {
    url: string;
    /**
     * The number of milliseconds the request will wait for a response before timing-out.
     */
    timeout_ms: number;
    /**
     * The HTTP method used to make the check request.
     *
     * * `GET`
     * * `POST`
     * * `HEAD`
     * * `PUT`
     * * `DELETE`
     * * `PATCH`
     * * `OPTIONS`
     */
    method?: 'GET' | 'POST' | 'HEAD' | 'PUT' | 'DELETE' | 'PATCH' | 'OPTIONS';
    /**
     * Additional headers to send with the check request.
     */
    headers?: {
        [key: string]: unknown;
    };
    /**
     * The body to send with the check request.
     */
    body?: string | null;
    /**
     * The assertion to send with the check request.
     */
    assertion?: {
        [key: string]: unknown;
    } | null;
    /**
     * Name of the uptime monitor.
     */
    name: string;
    /**
     * Status of the uptime monitor. Disabled uptime monitors will not perform checks and do not count against the uptime monitor quota.
     *
     * * `active`
     * * `disabled`
     */
    status?: 'active' | 'disabled';
    /**
     * The ID of the team or user that owns the uptime monitor. (eg. user:51 or team:6)
     */
    owner?: string | null;
    /**
     * Name of the environment to create uptime issues in.
     */
    environment?: string | null;
    /**
     * Time in seconds between uptime checks.
     *
     * * `60` - 1 minute
     * * `300` - 5 minutes
     * * `600` - 10 minutes
     * * `1200` - 20 minutes
     * * `1800` - 30 minutes
     * * `3600` - 1 hour
     */
    interval_seconds: 60 | 300 | 600 | 1200 | 1800 | 3600;
    mode?: number;
    /**
     * When enabled allows check requets to be considered for dowstream performance tracing.
     */
    trace_sampling?: boolean;
    /**
     * When enabled, response body and headers will be captured on check failures.
     */
    response_capture_enabled?: boolean;
    /**
     * Number of consecutive successful checks required to mark monitor as recovered.
     */
    recovery_threshold?: number;
    /**
     * Number of consecutive failed checks required to mark monitor as down.
     */
    downtime_threshold?: number;
};
type UserDisplayPreferences = {
    /**
     * UI theme: "light", "dark" or "system". Defaults to "system"
     */
    theme: 'light' | 'dark' | 'system';
    /**
     * Palette used in dark mode. Defaults to `default`
     */
    themeVariantDark: 'default' | 'ash' | 'midnight';
    /**
     * UI language code, such as `en`
     */
    language: string;
    /**
     * Stack trace frame order: -1 for the default (most recent first), 1 for most recent last, 2 for most recent first
     */
    stacktraceOrder: -1 | 1 | 2;
    /**
     * Event shown by default on issue details: "recommended", "latest" or "oldest"
     */
    defaultIssueEvent: 'recommended' | 'latest' | 'oldest';
    /**
     * Time zone for displayed dates, such as `UTC`
     */
    timezone: string;
    /**
     * Whether times are shown in 24-hour format
     */
    clock24Hours: boolean;
    /**
     * Whether the user prefers the streamlined issue details UI, or null if they haven't chosen
     */
    prefersIssueDetailsStreamlinedUI: boolean | null;
};
type UserOptions = {
    /**
     * * `af` - Afrikaans
     * * `ar` - Arabic
     * * `bg` - Bulgarian
     * * `ca` - Catalan
     * * `cs` - Czech
     * * `da` - Danish
     * * `de` - German
     * * `el` - Greek
     * * `en` - English
     * * `es` - Spanish
     * * `et` - Estonian
     * * `fa` - Persian
     * * `fi` - Finnish
     * * `fr` - French
     * * `gl` - Galician
     * * `he` - Hebrew
     * * `hi` - Hindi
     * * `hu` - Hungarian
     * * `id` - Indonesian
     * * `it` - Italian
     * * `ja` - Japanese
     * * `ko` - Korean
     * * `lt` - Lithuanian
     * * `lv` - Latvian
     * * `pl` - Polish
     * * `pt` - Portuguese
     * * `pt-br` - Brazilian Portuguese
     * * `ro` - Romanian
     * * `ru` - Russian
     * * `sk` - Slovak
     * * `sl` - Slovenian
     * * `sv-se` - Swedish
     * * `th` - Thai
     * * `tr` - Turkish
     * * `uk` - Ukrainian
     * * `vi` - Vietnamese
     * * `zh-cn` - Simplified Chinese
     * * `zh-tw` - Traditional Chinese
     */
    language?: 'af' | 'ar' | 'bg' | 'ca' | 'cs' | 'da' | 'de' | 'el' | 'en' | 'es' | 'et' | 'fa' | 'fi' | 'fr' | 'gl' | 'he' | 'hi' | 'hu' | 'id' | 'it' | 'ja' | 'ko' | 'lt' | 'lv' | 'pl' | 'pt' | 'pt-br' | 'ro' | 'ru' | 'sk' | 'sl' | 'sv-se' | 'th' | 'tr' | 'uk' | 'vi' | 'zh-cn' | 'zh-tw';
    /**
     * * `-1` - Default (let Sentry decide)
     * * `1` - Most recent call last
     * * `2` - Most recent call first
     */
    stacktraceOrder?: '-1' | '1' | '2';
    /**
     * * `Etc/GMT+12` - (UTC-1200) Etc/GMT+12
     * * `Etc/GMT+11` - (UTC-1100) Etc/GMT+11
     * * `Pacific/Midway` - (UTC-1100) Pacific/Midway
     * * `Pacific/Niue` - (UTC-1100) Pacific/Niue
     * * `Pacific/Pago_Pago` - (UTC-1100) Pacific/Pago_Pago
     * * `Pacific/Samoa` - (UTC-1100) Pacific/Samoa
     * * `US/Samoa` - (UTC-1100) US/Samoa
     * * `America/Adak` - (UTC-1000) America/Adak
     * * `America/Atka` - (UTC-1000) America/Atka
     * * `Etc/GMT+10` - (UTC-1000) Etc/GMT+10
     * * `HST` - (UTC-1000) HST
     * * `Pacific/Honolulu` - (UTC-1000) Pacific/Honolulu
     * * `Pacific/Johnston` - (UTC-1000) Pacific/Johnston
     * * `Pacific/Rarotonga` - (UTC-1000) Pacific/Rarotonga
     * * `Pacific/Tahiti` - (UTC-1000) Pacific/Tahiti
     * * `US/Aleutian` - (UTC-1000) US/Aleutian
     * * `US/Hawaii` - (UTC-1000) US/Hawaii
     * * `Pacific/Marquesas` - (UTC-0930) Pacific/Marquesas
     * * `America/Anchorage` - (UTC-0900) America/Anchorage
     * * `America/Juneau` - (UTC-0900) America/Juneau
     * * `America/Metlakatla` - (UTC-0900) America/Metlakatla
     * * `America/Nome` - (UTC-0900) America/Nome
     * * `America/Sitka` - (UTC-0900) America/Sitka
     * * `America/Yakutat` - (UTC-0900) America/Yakutat
     * * `Etc/GMT+9` - (UTC-0900) Etc/GMT+9
     * * `Pacific/Gambier` - (UTC-0900) Pacific/Gambier
     * * `US/Alaska` - (UTC-0900) US/Alaska
     * * `America/Ensenada` - (UTC-0800) America/Ensenada
     * * `America/Los_Angeles` - (UTC-0800) America/Los_Angeles
     * * `America/Santa_Isabel` - (UTC-0800) America/Santa_Isabel
     * * `America/Tijuana` - (UTC-0800) America/Tijuana
     * * `Etc/GMT+8` - (UTC-0800) Etc/GMT+8
     * * `Mexico/BajaNorte` - (UTC-0800) Mexico/BajaNorte
     * * `PST8PDT` - (UTC-0800) PST8PDT
     * * `Pacific/Pitcairn` - (UTC-0800) Pacific/Pitcairn
     * * `US/Pacific` - (UTC-0800) US/Pacific
     * * `America/Boise` - (UTC-0700) America/Boise
     * * `America/Cambridge_Bay` - (UTC-0700) America/Cambridge_Bay
     * * `America/Ciudad_Juarez` - (UTC-0700) America/Ciudad_Juarez
     * * `America/Creston` - (UTC-0700) America/Creston
     * * `America/Dawson` - (UTC-0700) America/Dawson
     * * `America/Dawson_Creek` - (UTC-0700) America/Dawson_Creek
     * * `America/Denver` - (UTC-0700) America/Denver
     * * `America/Fort_Nelson` - (UTC-0700) America/Fort_Nelson
     * * `America/Hermosillo` - (UTC-0700) America/Hermosillo
     * * `America/Mazatlan` - (UTC-0700) America/Mazatlan
     * * `America/Phoenix` - (UTC-0700) America/Phoenix
     * * `America/Shiprock` - (UTC-0700) America/Shiprock
     * * `America/Vancouver` - (UTC-0700) America/Vancouver
     * * `America/Whitehorse` - (UTC-0700) America/Whitehorse
     * * `Canada/Pacific` - (UTC-0700) Canada/Pacific
     * * `Canada/Yukon` - (UTC-0700) Canada/Yukon
     * * `Etc/GMT+7` - (UTC-0700) Etc/GMT+7
     * * `MST` - (UTC-0700) MST
     * * `MST7MDT` - (UTC-0700) MST7MDT
     * * `Mexico/BajaSur` - (UTC-0700) Mexico/BajaSur
     * * `Navajo` - (UTC-0700) Navajo
     * * `US/Arizona` - (UTC-0700) US/Arizona
     * * `US/Mountain` - (UTC-0700) US/Mountain
     * * `America/Bahia_Banderas` - (UTC-0600) America/Bahia_Banderas
     * * `America/Belize` - (UTC-0600) America/Belize
     * * `America/Chicago` - (UTC-0600) America/Chicago
     * * `America/Chihuahua` - (UTC-0600) America/Chihuahua
     * * `America/Costa_Rica` - (UTC-0600) America/Costa_Rica
     * * `America/Edmonton` - (UTC-0600) America/Edmonton
     * * `America/El_Salvador` - (UTC-0600) America/El_Salvador
     * * `America/Guatemala` - (UTC-0600) America/Guatemala
     * * `America/Indiana/Knox` - (UTC-0600) America/Indiana/Knox
     * * `America/Indiana/Tell_City` - (UTC-0600) America/Indiana/Tell_City
     * * `America/Inuvik` - (UTC-0600) America/Inuvik
     * * `America/Knox_IN` - (UTC-0600) America/Knox_IN
     * * `America/Managua` - (UTC-0600) America/Managua
     * * `America/Matamoros` - (UTC-0600) America/Matamoros
     * * `America/Menominee` - (UTC-0600) America/Menominee
     * * `America/Merida` - (UTC-0600) America/Merida
     * * `America/Mexico_City` - (UTC-0600) America/Mexico_City
     * * `America/Monterrey` - (UTC-0600) America/Monterrey
     * * `America/North_Dakota/Beulah` - (UTC-0600) America/North_Dakota/Beulah
     * * `America/North_Dakota/Center` - (UTC-0600) America/North_Dakota/Center
     * * `America/North_Dakota/New_Salem` - (UTC-0600) America/North_Dakota/New_Salem
     * * `America/Ojinaga` - (UTC-0600) America/Ojinaga
     * * `America/Rankin_Inlet` - (UTC-0600) America/Rankin_Inlet
     * * `America/Regina` - (UTC-0600) America/Regina
     * * `America/Resolute` - (UTC-0600) America/Resolute
     * * `America/Swift_Current` - (UTC-0600) America/Swift_Current
     * * `America/Tegucigalpa` - (UTC-0600) America/Tegucigalpa
     * * `America/Yellowknife` - (UTC-0600) America/Yellowknife
     * * `CST6CDT` - (UTC-0600) CST6CDT
     * * `Canada/Central` - (UTC-0600) Canada/Central
     * * `Canada/Mountain` - (UTC-0600) Canada/Mountain
     * * `Canada/Saskatchewan` - (UTC-0600) Canada/Saskatchewan
     * * `Etc/GMT+6` - (UTC-0600) Etc/GMT+6
     * * `Mexico/General` - (UTC-0600) Mexico/General
     * * `Pacific/Galapagos` - (UTC-0600) Pacific/Galapagos
     * * `US/Central` - (UTC-0600) US/Central
     * * `US/Indiana-Starke` - (UTC-0600) US/Indiana-Starke
     * * `America/Atikokan` - (UTC-0500) America/Atikokan
     * * `America/Bogota` - (UTC-0500) America/Bogota
     * * `America/Cancun` - (UTC-0500) America/Cancun
     * * `America/Cayman` - (UTC-0500) America/Cayman
     * * `America/Coral_Harbour` - (UTC-0500) America/Coral_Harbour
     * * `America/Detroit` - (UTC-0500) America/Detroit
     * * `America/Eirunepe` - (UTC-0500) America/Eirunepe
     * * `America/Fort_Wayne` - (UTC-0500) America/Fort_Wayne
     * * `America/Grand_Turk` - (UTC-0500) America/Grand_Turk
     * * `America/Guayaquil` - (UTC-0500) America/Guayaquil
     * * `America/Indiana/Indianapolis` - (UTC-0500) America/Indiana/Indianapolis
     * * `America/Indiana/Marengo` - (UTC-0500) America/Indiana/Marengo
     * * `America/Indiana/Petersburg` - (UTC-0500) America/Indiana/Petersburg
     * * `America/Indiana/Vevay` - (UTC-0500) America/Indiana/Vevay
     * * `America/Indiana/Vincennes` - (UTC-0500) America/Indiana/Vincennes
     * * `America/Indiana/Winamac` - (UTC-0500) America/Indiana/Winamac
     * * `America/Indianapolis` - (UTC-0500) America/Indianapolis
     * * `America/Iqaluit` - (UTC-0500) America/Iqaluit
     * * `America/Jamaica` - (UTC-0500) America/Jamaica
     * * `America/Kentucky/Louisville` - (UTC-0500) America/Kentucky/Louisville
     * * `America/Kentucky/Monticello` - (UTC-0500) America/Kentucky/Monticello
     * * `America/Lima` - (UTC-0500) America/Lima
     * * `America/Louisville` - (UTC-0500) America/Louisville
     * * `America/Montreal` - (UTC-0500) America/Montreal
     * * `America/Nassau` - (UTC-0500) America/Nassau
     * * `America/New_York` - (UTC-0500) America/New_York
     * * `America/Nipigon` - (UTC-0500) America/Nipigon
     * * `America/Panama` - (UTC-0500) America/Panama
     * * `America/Pangnirtung` - (UTC-0500) America/Pangnirtung
     * * `America/Port-au-Prince` - (UTC-0500) America/Port-au-Prince
     * * `America/Porto_Acre` - (UTC-0500) America/Porto_Acre
     * * `America/Rainy_River` - (UTC-0500) America/Rainy_River
     * * `America/Rio_Branco` - (UTC-0500) America/Rio_Branco
     * * `America/Thunder_Bay` - (UTC-0500) America/Thunder_Bay
     * * `America/Toronto` - (UTC-0500) America/Toronto
     * * `America/Winnipeg` - (UTC-0500) America/Winnipeg
     * * `Brazil/Acre` - (UTC-0500) Brazil/Acre
     * * `Canada/Eastern` - (UTC-0500) Canada/Eastern
     * * `Chile/EasterIsland` - (UTC-0500) Chile/EasterIsland
     * * `Cuba` - (UTC-0500) Cuba
     * * `EST` - (UTC-0500) EST
     * * `EST5EDT` - (UTC-0500) EST5EDT
     * * `Etc/GMT+5` - (UTC-0500) Etc/GMT+5
     * * `Jamaica` - (UTC-0500) Jamaica
     * * `Pacific/Easter` - (UTC-0500) Pacific/Easter
     * * `US/East-Indiana` - (UTC-0500) US/East-Indiana
     * * `US/Eastern` - (UTC-0500) US/Eastern
     * * `US/Michigan` - (UTC-0500) US/Michigan
     * * `America/Anguilla` - (UTC-0400) America/Anguilla
     * * `America/Antigua` - (UTC-0400) America/Antigua
     * * `America/Aruba` - (UTC-0400) America/Aruba
     * * `America/Barbados` - (UTC-0400) America/Barbados
     * * `America/Blanc-Sablon` - (UTC-0400) America/Blanc-Sablon
     * * `America/Boa_Vista` - (UTC-0400) America/Boa_Vista
     * * `America/Campo_Grande` - (UTC-0400) America/Campo_Grande
     * * `America/Caracas` - (UTC-0400) America/Caracas
     * * `America/Cuiaba` - (UTC-0400) America/Cuiaba
     * * `America/Curacao` - (UTC-0400) America/Curacao
     * * `America/Dominica` - (UTC-0400) America/Dominica
     * * `America/Glace_Bay` - (UTC-0400) America/Glace_Bay
     * * `America/Goose_Bay` - (UTC-0400) America/Goose_Bay
     * * `America/Grenada` - (UTC-0400) America/Grenada
     * * `America/Guadeloupe` - (UTC-0400) America/Guadeloupe
     * * `America/Guyana` - (UTC-0400) America/Guyana
     * * `America/Halifax` - (UTC-0400) America/Halifax
     * * `America/Havana` - (UTC-0400) America/Havana
     * * `America/Kralendijk` - (UTC-0400) America/Kralendijk
     * * `America/La_Paz` - (UTC-0400) America/La_Paz
     * * `America/Lower_Princes` - (UTC-0400) America/Lower_Princes
     * * `America/Manaus` - (UTC-0400) America/Manaus
     * * `America/Marigot` - (UTC-0400) America/Marigot
     * * `America/Martinique` - (UTC-0400) America/Martinique
     * * `America/Moncton` - (UTC-0400) America/Moncton
     * * `America/Montserrat` - (UTC-0400) America/Montserrat
     * * `America/Port_of_Spain` - (UTC-0400) America/Port_of_Spain
     * * `America/Porto_Velho` - (UTC-0400) America/Porto_Velho
     * * `America/Puerto_Rico` - (UTC-0400) America/Puerto_Rico
     * * `America/Santo_Domingo` - (UTC-0400) America/Santo_Domingo
     * * `America/St_Barthelemy` - (UTC-0400) America/St_Barthelemy
     * * `America/St_Kitts` - (UTC-0400) America/St_Kitts
     * * `America/St_Lucia` - (UTC-0400) America/St_Lucia
     * * `America/St_Thomas` - (UTC-0400) America/St_Thomas
     * * `America/St_Vincent` - (UTC-0400) America/St_Vincent
     * * `America/Thule` - (UTC-0400) America/Thule
     * * `America/Tortola` - (UTC-0400) America/Tortola
     * * `America/Virgin` - (UTC-0400) America/Virgin
     * * `Atlantic/Bermuda` - (UTC-0400) Atlantic/Bermuda
     * * `Brazil/West` - (UTC-0400) Brazil/West
     * * `Canada/Atlantic` - (UTC-0400) Canada/Atlantic
     * * `Etc/GMT+4` - (UTC-0400) Etc/GMT+4
     * * `America/St_Johns` - (UTC-0330) America/St_Johns
     * * `Canada/Newfoundland` - (UTC-0330) Canada/Newfoundland
     * * `America/Araguaina` - (UTC-0300) America/Araguaina
     * * `America/Argentina/Buenos_Aires` - (UTC-0300) America/Argentina/Buenos_Aires
     * * `America/Argentina/Catamarca` - (UTC-0300) America/Argentina/Catamarca
     * * `America/Argentina/ComodRivadavia` - (UTC-0300) America/Argentina/ComodRivadavia
     * * `America/Argentina/Cordoba` - (UTC-0300) America/Argentina/Cordoba
     * * `America/Argentina/Jujuy` - (UTC-0300) America/Argentina/Jujuy
     * * `America/Argentina/La_Rioja` - (UTC-0300) America/Argentina/La_Rioja
     * * `America/Argentina/Mendoza` - (UTC-0300) America/Argentina/Mendoza
     * * `America/Argentina/Rio_Gallegos` - (UTC-0300) America/Argentina/Rio_Gallegos
     * * `America/Argentina/Salta` - (UTC-0300) America/Argentina/Salta
     * * `America/Argentina/San_Juan` - (UTC-0300) America/Argentina/San_Juan
     * * `America/Argentina/San_Luis` - (UTC-0300) America/Argentina/San_Luis
     * * `America/Argentina/Tucuman` - (UTC-0300) America/Argentina/Tucuman
     * * `America/Argentina/Ushuaia` - (UTC-0300) America/Argentina/Ushuaia
     * * `America/Asuncion` - (UTC-0300) America/Asuncion
     * * `America/Bahia` - (UTC-0300) America/Bahia
     * * `America/Belem` - (UTC-0300) America/Belem
     * * `America/Buenos_Aires` - (UTC-0300) America/Buenos_Aires
     * * `America/Catamarca` - (UTC-0300) America/Catamarca
     * * `America/Cayenne` - (UTC-0300) America/Cayenne
     * * `America/Cordoba` - (UTC-0300) America/Cordoba
     * * `America/Coyhaique` - (UTC-0300) America/Coyhaique
     * * `America/Fortaleza` - (UTC-0300) America/Fortaleza
     * * `America/Jujuy` - (UTC-0300) America/Jujuy
     * * `America/Maceio` - (UTC-0300) America/Maceio
     * * `America/Mendoza` - (UTC-0300) America/Mendoza
     * * `America/Miquelon` - (UTC-0300) America/Miquelon
     * * `America/Montevideo` - (UTC-0300) America/Montevideo
     * * `America/Paramaribo` - (UTC-0300) America/Paramaribo
     * * `America/Punta_Arenas` - (UTC-0300) America/Punta_Arenas
     * * `America/Recife` - (UTC-0300) America/Recife
     * * `America/Rosario` - (UTC-0300) America/Rosario
     * * `America/Santarem` - (UTC-0300) America/Santarem
     * * `America/Santiago` - (UTC-0300) America/Santiago
     * * `America/Sao_Paulo` - (UTC-0300) America/Sao_Paulo
     * * `Antarctica/Palmer` - (UTC-0300) Antarctica/Palmer
     * * `Antarctica/Rothera` - (UTC-0300) Antarctica/Rothera
     * * `Atlantic/Stanley` - (UTC-0300) Atlantic/Stanley
     * * `Brazil/East` - (UTC-0300) Brazil/East
     * * `Chile/Continental` - (UTC-0300) Chile/Continental
     * * `Etc/GMT+3` - (UTC-0300) Etc/GMT+3
     * * `America/Godthab` - (UTC-0200) America/Godthab
     * * `America/Noronha` - (UTC-0200) America/Noronha
     * * `America/Nuuk` - (UTC-0200) America/Nuuk
     * * `America/Scoresbysund` - (UTC-0200) America/Scoresbysund
     * * `Atlantic/South_Georgia` - (UTC-0200) Atlantic/South_Georgia
     * * `Brazil/DeNoronha` - (UTC-0200) Brazil/DeNoronha
     * * `Etc/GMT+2` - (UTC-0200) Etc/GMT+2
     * * `Atlantic/Azores` - (UTC-0100) Atlantic/Azores
     * * `Atlantic/Cape_Verde` - (UTC-0100) Atlantic/Cape_Verde
     * * `Etc/GMT+1` - (UTC-0100) Etc/GMT+1
     * * `Africa/Abidjan` - (UTC+0000) Africa/Abidjan
     * * `Africa/Accra` - (UTC+0000) Africa/Accra
     * * `Africa/Bamako` - (UTC+0000) Africa/Bamako
     * * `Africa/Banjul` - (UTC+0000) Africa/Banjul
     * * `Africa/Bissau` - (UTC+0000) Africa/Bissau
     * * `Africa/Casablanca` - (UTC+0000) Africa/Casablanca
     * * `Africa/Conakry` - (UTC+0000) Africa/Conakry
     * * `Africa/Dakar` - (UTC+0000) Africa/Dakar
     * * `Africa/El_Aaiun` - (UTC+0000) Africa/El_Aaiun
     * * `Africa/Freetown` - (UTC+0000) Africa/Freetown
     * * `Africa/Lome` - (UTC+0000) Africa/Lome
     * * `Africa/Monrovia` - (UTC+0000) Africa/Monrovia
     * * `Africa/Nouakchott` - (UTC+0000) Africa/Nouakchott
     * * `Africa/Ouagadougou` - (UTC+0000) Africa/Ouagadougou
     * * `Africa/Sao_Tome` - (UTC+0000) Africa/Sao_Tome
     * * `Africa/Timbuktu` - (UTC+0000) Africa/Timbuktu
     * * `America/Danmarkshavn` - (UTC+0000) America/Danmarkshavn
     * * `Antarctica/Troll` - (UTC+0000) Antarctica/Troll
     * * `Atlantic/Canary` - (UTC+0000) Atlantic/Canary
     * * `Atlantic/Faeroe` - (UTC+0000) Atlantic/Faeroe
     * * `Atlantic/Faroe` - (UTC+0000) Atlantic/Faroe
     * * `Atlantic/Madeira` - (UTC+0000) Atlantic/Madeira
     * * `Atlantic/Reykjavik` - (UTC+0000) Atlantic/Reykjavik
     * * `Atlantic/St_Helena` - (UTC+0000) Atlantic/St_Helena
     * * `Eire` - (UTC+0000) Eire
     * * `Etc/GMT` - (UTC+0000) Etc/GMT
     * * `Etc/GMT+0` - (UTC+0000) Etc/GMT+0
     * * `Etc/GMT-0` - (UTC+0000) Etc/GMT-0
     * * `Etc/GMT0` - (UTC+0000) Etc/GMT0
     * * `Etc/Greenwich` - (UTC+0000) Etc/Greenwich
     * * `Etc/UCT` - (UTC+0000) Etc/UCT
     * * `Etc/UTC` - (UTC+0000) Etc/UTC
     * * `Etc/Universal` - (UTC+0000) Etc/Universal
     * * `Etc/Zulu` - (UTC+0000) Etc/Zulu
     * * `Europe/Belfast` - (UTC+0000) Europe/Belfast
     * * `Europe/Dublin` - (UTC+0000) Europe/Dublin
     * * `Europe/Guernsey` - (UTC+0000) Europe/Guernsey
     * * `Europe/Isle_of_Man` - (UTC+0000) Europe/Isle_of_Man
     * * `Europe/Jersey` - (UTC+0000) Europe/Jersey
     * * `Europe/Lisbon` - (UTC+0000) Europe/Lisbon
     * * `Europe/London` - (UTC+0000) Europe/London
     * * `GB` - (UTC+0000) GB
     * * `GB-Eire` - (UTC+0000) GB-Eire
     * * `GMT` - (UTC+0000) GMT
     * * `GMT+0` - (UTC+0000) GMT+0
     * * `GMT-0` - (UTC+0000) GMT-0
     * * `GMT0` - (UTC+0000) GMT0
     * * `Greenwich` - (UTC+0000) Greenwich
     * * `Iceland` - (UTC+0000) Iceland
     * * `Portugal` - (UTC+0000) Portugal
     * * `UCT` - (UTC+0000) UCT
     * * `UTC` - (UTC+0000) UTC
     * * `Universal` - (UTC+0000) Universal
     * * `WET` - (UTC+0000) WET
     * * `Zulu` - (UTC+0000) Zulu
     * * `localtime` - (UTC+0000) localtime
     * * `Africa/Algiers` - (UTC+0100) Africa/Algiers
     * * `Africa/Bangui` - (UTC+0100) Africa/Bangui
     * * `Africa/Brazzaville` - (UTC+0100) Africa/Brazzaville
     * * `Africa/Ceuta` - (UTC+0100) Africa/Ceuta
     * * `Africa/Douala` - (UTC+0100) Africa/Douala
     * * `Africa/Kinshasa` - (UTC+0100) Africa/Kinshasa
     * * `Africa/Lagos` - (UTC+0100) Africa/Lagos
     * * `Africa/Libreville` - (UTC+0100) Africa/Libreville
     * * `Africa/Luanda` - (UTC+0100) Africa/Luanda
     * * `Africa/Malabo` - (UTC+0100) Africa/Malabo
     * * `Africa/Ndjamena` - (UTC+0100) Africa/Ndjamena
     * * `Africa/Niamey` - (UTC+0100) Africa/Niamey
     * * `Africa/Porto-Novo` - (UTC+0100) Africa/Porto-Novo
     * * `Africa/Tunis` - (UTC+0100) Africa/Tunis
     * * `Arctic/Longyearbyen` - (UTC+0100) Arctic/Longyearbyen
     * * `Atlantic/Jan_Mayen` - (UTC+0100) Atlantic/Jan_Mayen
     * * `CET` - (UTC+0100) CET
     * * `Etc/GMT-1` - (UTC+0100) Etc/GMT-1
     * * `Europe/Amsterdam` - (UTC+0100) Europe/Amsterdam
     * * `Europe/Andorra` - (UTC+0100) Europe/Andorra
     * * `Europe/Belgrade` - (UTC+0100) Europe/Belgrade
     * * `Europe/Berlin` - (UTC+0100) Europe/Berlin
     * * `Europe/Bratislava` - (UTC+0100) Europe/Bratislava
     * * `Europe/Brussels` - (UTC+0100) Europe/Brussels
     * * `Europe/Budapest` - (UTC+0100) Europe/Budapest
     * * `Europe/Busingen` - (UTC+0100) Europe/Busingen
     * * `Europe/Copenhagen` - (UTC+0100) Europe/Copenhagen
     * * `Europe/Gibraltar` - (UTC+0100) Europe/Gibraltar
     * * `Europe/Ljubljana` - (UTC+0100) Europe/Ljubljana
     * * `Europe/Luxembourg` - (UTC+0100) Europe/Luxembourg
     * * `Europe/Madrid` - (UTC+0100) Europe/Madrid
     * * `Europe/Malta` - (UTC+0100) Europe/Malta
     * * `Europe/Monaco` - (UTC+0100) Europe/Monaco
     * * `Europe/Oslo` - (UTC+0100) Europe/Oslo
     * * `Europe/Paris` - (UTC+0100) Europe/Paris
     * * `Europe/Podgorica` - (UTC+0100) Europe/Podgorica
     * * `Europe/Prague` - (UTC+0100) Europe/Prague
     * * `Europe/Rome` - (UTC+0100) Europe/Rome
     * * `Europe/San_Marino` - (UTC+0100) Europe/San_Marino
     * * `Europe/Sarajevo` - (UTC+0100) Europe/Sarajevo
     * * `Europe/Skopje` - (UTC+0100) Europe/Skopje
     * * `Europe/Stockholm` - (UTC+0100) Europe/Stockholm
     * * `Europe/Tirane` - (UTC+0100) Europe/Tirane
     * * `Europe/Vaduz` - (UTC+0100) Europe/Vaduz
     * * `Europe/Vatican` - (UTC+0100) Europe/Vatican
     * * `Europe/Vienna` - (UTC+0100) Europe/Vienna
     * * `Europe/Warsaw` - (UTC+0100) Europe/Warsaw
     * * `Europe/Zagreb` - (UTC+0100) Europe/Zagreb
     * * `Europe/Zurich` - (UTC+0100) Europe/Zurich
     * * `MET` - (UTC+0100) MET
     * * `Poland` - (UTC+0100) Poland
     * * `Africa/Blantyre` - (UTC+0200) Africa/Blantyre
     * * `Africa/Bujumbura` - (UTC+0200) Africa/Bujumbura
     * * `Africa/Cairo` - (UTC+0200) Africa/Cairo
     * * `Africa/Gaborone` - (UTC+0200) Africa/Gaborone
     * * `Africa/Harare` - (UTC+0200) Africa/Harare
     * * `Africa/Johannesburg` - (UTC+0200) Africa/Johannesburg
     * * `Africa/Juba` - (UTC+0200) Africa/Juba
     * * `Africa/Khartoum` - (UTC+0200) Africa/Khartoum
     * * `Africa/Kigali` - (UTC+0200) Africa/Kigali
     * * `Africa/Lubumbashi` - (UTC+0200) Africa/Lubumbashi
     * * `Africa/Lusaka` - (UTC+0200) Africa/Lusaka
     * * `Africa/Maputo` - (UTC+0200) Africa/Maputo
     * * `Africa/Maseru` - (UTC+0200) Africa/Maseru
     * * `Africa/Mbabane` - (UTC+0200) Africa/Mbabane
     * * `Africa/Tripoli` - (UTC+0200) Africa/Tripoli
     * * `Africa/Windhoek` - (UTC+0200) Africa/Windhoek
     * * `Asia/Beirut` - (UTC+0200) Asia/Beirut
     * * `Asia/Famagusta` - (UTC+0200) Asia/Famagusta
     * * `Asia/Gaza` - (UTC+0200) Asia/Gaza
     * * `Asia/Hebron` - (UTC+0200) Asia/Hebron
     * * `Asia/Jerusalem` - (UTC+0200) Asia/Jerusalem
     * * `Asia/Nicosia` - (UTC+0200) Asia/Nicosia
     * * `Asia/Tel_Aviv` - (UTC+0200) Asia/Tel_Aviv
     * * `EET` - (UTC+0200) EET
     * * `Egypt` - (UTC+0200) Egypt
     * * `Etc/GMT-2` - (UTC+0200) Etc/GMT-2
     * * `Europe/Athens` - (UTC+0200) Europe/Athens
     * * `Europe/Bucharest` - (UTC+0200) Europe/Bucharest
     * * `Europe/Chisinau` - (UTC+0200) Europe/Chisinau
     * * `Europe/Helsinki` - (UTC+0200) Europe/Helsinki
     * * `Europe/Kaliningrad` - (UTC+0200) Europe/Kaliningrad
     * * `Europe/Kiev` - (UTC+0200) Europe/Kiev
     * * `Europe/Kyiv` - (UTC+0200) Europe/Kyiv
     * * `Europe/Mariehamn` - (UTC+0200) Europe/Mariehamn
     * * `Europe/Nicosia` - (UTC+0200) Europe/Nicosia
     * * `Europe/Riga` - (UTC+0200) Europe/Riga
     * * `Europe/Sofia` - (UTC+0200) Europe/Sofia
     * * `Europe/Tallinn` - (UTC+0200) Europe/Tallinn
     * * `Europe/Tiraspol` - (UTC+0200) Europe/Tiraspol
     * * `Europe/Uzhgorod` - (UTC+0200) Europe/Uzhgorod
     * * `Europe/Vilnius` - (UTC+0200) Europe/Vilnius
     * * `Europe/Zaporozhye` - (UTC+0200) Europe/Zaporozhye
     * * `Israel` - (UTC+0200) Israel
     * * `Libya` - (UTC+0200) Libya
     * * `Africa/Addis_Ababa` - (UTC+0300) Africa/Addis_Ababa
     * * `Africa/Asmara` - (UTC+0300) Africa/Asmara
     * * `Africa/Asmera` - (UTC+0300) Africa/Asmera
     * * `Africa/Dar_es_Salaam` - (UTC+0300) Africa/Dar_es_Salaam
     * * `Africa/Djibouti` - (UTC+0300) Africa/Djibouti
     * * `Africa/Kampala` - (UTC+0300) Africa/Kampala
     * * `Africa/Mogadishu` - (UTC+0300) Africa/Mogadishu
     * * `Africa/Nairobi` - (UTC+0300) Africa/Nairobi
     * * `Antarctica/Syowa` - (UTC+0300) Antarctica/Syowa
     * * `Asia/Aden` - (UTC+0300) Asia/Aden
     * * `Asia/Amman` - (UTC+0300) Asia/Amman
     * * `Asia/Baghdad` - (UTC+0300) Asia/Baghdad
     * * `Asia/Bahrain` - (UTC+0300) Asia/Bahrain
     * * `Asia/Damascus` - (UTC+0300) Asia/Damascus
     * * `Asia/Istanbul` - (UTC+0300) Asia/Istanbul
     * * `Asia/Kuwait` - (UTC+0300) Asia/Kuwait
     * * `Asia/Qatar` - (UTC+0300) Asia/Qatar
     * * `Asia/Riyadh` - (UTC+0300) Asia/Riyadh
     * * `Etc/GMT-3` - (UTC+0300) Etc/GMT-3
     * * `Europe/Istanbul` - (UTC+0300) Europe/Istanbul
     * * `Europe/Kirov` - (UTC+0300) Europe/Kirov
     * * `Europe/Minsk` - (UTC+0300) Europe/Minsk
     * * `Europe/Moscow` - (UTC+0300) Europe/Moscow
     * * `Europe/Simferopol` - (UTC+0300) Europe/Simferopol
     * * `Europe/Volgograd` - (UTC+0300) Europe/Volgograd
     * * `Indian/Antananarivo` - (UTC+0300) Indian/Antananarivo
     * * `Indian/Comoro` - (UTC+0300) Indian/Comoro
     * * `Indian/Mayotte` - (UTC+0300) Indian/Mayotte
     * * `Turkey` - (UTC+0300) Turkey
     * * `W-SU` - (UTC+0300) W-SU
     * * `Asia/Tehran` - (UTC+0330) Asia/Tehran
     * * `Iran` - (UTC+0330) Iran
     * * `Asia/Baku` - (UTC+0400) Asia/Baku
     * * `Asia/Dubai` - (UTC+0400) Asia/Dubai
     * * `Asia/Muscat` - (UTC+0400) Asia/Muscat
     * * `Asia/Tbilisi` - (UTC+0400) Asia/Tbilisi
     * * `Asia/Yerevan` - (UTC+0400) Asia/Yerevan
     * * `Etc/GMT-4` - (UTC+0400) Etc/GMT-4
     * * `Europe/Astrakhan` - (UTC+0400) Europe/Astrakhan
     * * `Europe/Samara` - (UTC+0400) Europe/Samara
     * * `Europe/Saratov` - (UTC+0400) Europe/Saratov
     * * `Europe/Ulyanovsk` - (UTC+0400) Europe/Ulyanovsk
     * * `Indian/Mahe` - (UTC+0400) Indian/Mahe
     * * `Indian/Mauritius` - (UTC+0400) Indian/Mauritius
     * * `Indian/Reunion` - (UTC+0400) Indian/Reunion
     * * `Asia/Kabul` - (UTC+0430) Asia/Kabul
     * * `Antarctica/Mawson` - (UTC+0500) Antarctica/Mawson
     * * `Antarctica/Vostok` - (UTC+0500) Antarctica/Vostok
     * * `Asia/Almaty` - (UTC+0500) Asia/Almaty
     * * `Asia/Aqtau` - (UTC+0500) Asia/Aqtau
     * * `Asia/Aqtobe` - (UTC+0500) Asia/Aqtobe
     * * `Asia/Ashgabat` - (UTC+0500) Asia/Ashgabat
     * * `Asia/Ashkhabad` - (UTC+0500) Asia/Ashkhabad
     * * `Asia/Atyrau` - (UTC+0500) Asia/Atyrau
     * * `Asia/Dushanbe` - (UTC+0500) Asia/Dushanbe
     * * `Asia/Karachi` - (UTC+0500) Asia/Karachi
     * * `Asia/Oral` - (UTC+0500) Asia/Oral
     * * `Asia/Qostanay` - (UTC+0500) Asia/Qostanay
     * * `Asia/Qyzylorda` - (UTC+0500) Asia/Qyzylorda
     * * `Asia/Samarkand` - (UTC+0500) Asia/Samarkand
     * * `Asia/Tashkent` - (UTC+0500) Asia/Tashkent
     * * `Asia/Yekaterinburg` - (UTC+0500) Asia/Yekaterinburg
     * * `Etc/GMT-5` - (UTC+0500) Etc/GMT-5
     * * `Indian/Kerguelen` - (UTC+0500) Indian/Kerguelen
     * * `Indian/Maldives` - (UTC+0500) Indian/Maldives
     * * `Asia/Calcutta` - (UTC+0530) Asia/Calcutta
     * * `Asia/Colombo` - (UTC+0530) Asia/Colombo
     * * `Asia/Kolkata` - (UTC+0530) Asia/Kolkata
     * * `Asia/Kathmandu` - (UTC+0545) Asia/Kathmandu
     * * `Asia/Katmandu` - (UTC+0545) Asia/Katmandu
     * * `Asia/Bishkek` - (UTC+0600) Asia/Bishkek
     * * `Asia/Dacca` - (UTC+0600) Asia/Dacca
     * * `Asia/Dhaka` - (UTC+0600) Asia/Dhaka
     * * `Asia/Kashgar` - (UTC+0600) Asia/Kashgar
     * * `Asia/Omsk` - (UTC+0600) Asia/Omsk
     * * `Asia/Thimbu` - (UTC+0600) Asia/Thimbu
     * * `Asia/Thimphu` - (UTC+0600) Asia/Thimphu
     * * `Asia/Urumqi` - (UTC+0600) Asia/Urumqi
     * * `Etc/GMT-6` - (UTC+0600) Etc/GMT-6
     * * `Indian/Chagos` - (UTC+0600) Indian/Chagos
     * * `Asia/Rangoon` - (UTC+0630) Asia/Rangoon
     * * `Asia/Yangon` - (UTC+0630) Asia/Yangon
     * * `Indian/Cocos` - (UTC+0630) Indian/Cocos
     * * `Antarctica/Davis` - (UTC+0700) Antarctica/Davis
     * * `Asia/Bangkok` - (UTC+0700) Asia/Bangkok
     * * `Asia/Barnaul` - (UTC+0700) Asia/Barnaul
     * * `Asia/Ho_Chi_Minh` - (UTC+0700) Asia/Ho_Chi_Minh
     * * `Asia/Hovd` - (UTC+0700) Asia/Hovd
     * * `Asia/Jakarta` - (UTC+0700) Asia/Jakarta
     * * `Asia/Krasnoyarsk` - (UTC+0700) Asia/Krasnoyarsk
     * * `Asia/Novokuznetsk` - (UTC+0700) Asia/Novokuznetsk
     * * `Asia/Novosibirsk` - (UTC+0700) Asia/Novosibirsk
     * * `Asia/Phnom_Penh` - (UTC+0700) Asia/Phnom_Penh
     * * `Asia/Pontianak` - (UTC+0700) Asia/Pontianak
     * * `Asia/Saigon` - (UTC+0700) Asia/Saigon
     * * `Asia/Tomsk` - (UTC+0700) Asia/Tomsk
     * * `Asia/Vientiane` - (UTC+0700) Asia/Vientiane
     * * `Etc/GMT-7` - (UTC+0700) Etc/GMT-7
     * * `Indian/Christmas` - (UTC+0700) Indian/Christmas
     * * `Antarctica/Casey` - (UTC+0800) Antarctica/Casey
     * * `Asia/Brunei` - (UTC+0800) Asia/Brunei
     * * `Asia/Choibalsan` - (UTC+0800) Asia/Choibalsan
     * * `Asia/Chongqing` - (UTC+0800) Asia/Chongqing
     * * `Asia/Chungking` - (UTC+0800) Asia/Chungking
     * * `Asia/Harbin` - (UTC+0800) Asia/Harbin
     * * `Asia/Hong_Kong` - (UTC+0800) Asia/Hong_Kong
     * * `Asia/Irkutsk` - (UTC+0800) Asia/Irkutsk
     * * `Asia/Kuala_Lumpur` - (UTC+0800) Asia/Kuala_Lumpur
     * * `Asia/Kuching` - (UTC+0800) Asia/Kuching
     * * `Asia/Macao` - (UTC+0800) Asia/Macao
     * * `Asia/Macau` - (UTC+0800) Asia/Macau
     * * `Asia/Makassar` - (UTC+0800) Asia/Makassar
     * * `Asia/Manila` - (UTC+0800) Asia/Manila
     * * `Asia/Shanghai` - (UTC+0800) Asia/Shanghai
     * * `Asia/Singapore` - (UTC+0800) Asia/Singapore
     * * `Asia/Taipei` - (UTC+0800) Asia/Taipei
     * * `Asia/Ujung_Pandang` - (UTC+0800) Asia/Ujung_Pandang
     * * `Asia/Ulaanbaatar` - (UTC+0800) Asia/Ulaanbaatar
     * * `Asia/Ulan_Bator` - (UTC+0800) Asia/Ulan_Bator
     * * `Australia/Perth` - (UTC+0800) Australia/Perth
     * * `Australia/West` - (UTC+0800) Australia/West
     * * `Etc/GMT-8` - (UTC+0800) Etc/GMT-8
     * * `Hongkong` - (UTC+0800) Hongkong
     * * `PRC` - (UTC+0800) PRC
     * * `ROC` - (UTC+0800) ROC
     * * `Singapore` - (UTC+0800) Singapore
     * * `Australia/Eucla` - (UTC+0845) Australia/Eucla
     * * `Asia/Chita` - (UTC+0900) Asia/Chita
     * * `Asia/Dili` - (UTC+0900) Asia/Dili
     * * `Asia/Jayapura` - (UTC+0900) Asia/Jayapura
     * * `Asia/Khandyga` - (UTC+0900) Asia/Khandyga
     * * `Asia/Pyongyang` - (UTC+0900) Asia/Pyongyang
     * * `Asia/Seoul` - (UTC+0900) Asia/Seoul
     * * `Asia/Tokyo` - (UTC+0900) Asia/Tokyo
     * * `Asia/Yakutsk` - (UTC+0900) Asia/Yakutsk
     * * `Etc/GMT-9` - (UTC+0900) Etc/GMT-9
     * * `Japan` - (UTC+0900) Japan
     * * `Pacific/Palau` - (UTC+0900) Pacific/Palau
     * * `ROK` - (UTC+0900) ROK
     * * `Australia/Darwin` - (UTC+0930) Australia/Darwin
     * * `Australia/North` - (UTC+0930) Australia/North
     * * `Antarctica/DumontDUrville` - (UTC+1000) Antarctica/DumontDUrville
     * * `Asia/Ust-Nera` - (UTC+1000) Asia/Ust-Nera
     * * `Asia/Vladivostok` - (UTC+1000) Asia/Vladivostok
     * * `Australia/Brisbane` - (UTC+1000) Australia/Brisbane
     * * `Australia/Lindeman` - (UTC+1000) Australia/Lindeman
     * * `Australia/Queensland` - (UTC+1000) Australia/Queensland
     * * `Etc/GMT-10` - (UTC+1000) Etc/GMT-10
     * * `Pacific/Chuuk` - (UTC+1000) Pacific/Chuuk
     * * `Pacific/Guam` - (UTC+1000) Pacific/Guam
     * * `Pacific/Port_Moresby` - (UTC+1000) Pacific/Port_Moresby
     * * `Pacific/Saipan` - (UTC+1000) Pacific/Saipan
     * * `Pacific/Truk` - (UTC+1000) Pacific/Truk
     * * `Pacific/Yap` - (UTC+1000) Pacific/Yap
     * * `Australia/Adelaide` - (UTC+1030) Australia/Adelaide
     * * `Australia/Broken_Hill` - (UTC+1030) Australia/Broken_Hill
     * * `Australia/South` - (UTC+1030) Australia/South
     * * `Australia/Yancowinna` - (UTC+1030) Australia/Yancowinna
     * * `Antarctica/Macquarie` - (UTC+1100) Antarctica/Macquarie
     * * `Asia/Magadan` - (UTC+1100) Asia/Magadan
     * * `Asia/Sakhalin` - (UTC+1100) Asia/Sakhalin
     * * `Asia/Srednekolymsk` - (UTC+1100) Asia/Srednekolymsk
     * * `Australia/ACT` - (UTC+1100) Australia/ACT
     * * `Australia/Canberra` - (UTC+1100) Australia/Canberra
     * * `Australia/Currie` - (UTC+1100) Australia/Currie
     * * `Australia/Hobart` - (UTC+1100) Australia/Hobart
     * * `Australia/LHI` - (UTC+1100) Australia/LHI
     * * `Australia/Lord_Howe` - (UTC+1100) Australia/Lord_Howe
     * * `Australia/Melbourne` - (UTC+1100) Australia/Melbourne
     * * `Australia/NSW` - (UTC+1100) Australia/NSW
     * * `Australia/Sydney` - (UTC+1100) Australia/Sydney
     * * `Australia/Tasmania` - (UTC+1100) Australia/Tasmania
     * * `Australia/Victoria` - (UTC+1100) Australia/Victoria
     * * `Etc/GMT-11` - (UTC+1100) Etc/GMT-11
     * * `Pacific/Bougainville` - (UTC+1100) Pacific/Bougainville
     * * `Pacific/Efate` - (UTC+1100) Pacific/Efate
     * * `Pacific/Guadalcanal` - (UTC+1100) Pacific/Guadalcanal
     * * `Pacific/Kosrae` - (UTC+1100) Pacific/Kosrae
     * * `Pacific/Noumea` - (UTC+1100) Pacific/Noumea
     * * `Pacific/Pohnpei` - (UTC+1100) Pacific/Pohnpei
     * * `Pacific/Ponape` - (UTC+1100) Pacific/Ponape
     * * `Asia/Anadyr` - (UTC+1200) Asia/Anadyr
     * * `Asia/Kamchatka` - (UTC+1200) Asia/Kamchatka
     * * `Etc/GMT-12` - (UTC+1200) Etc/GMT-12
     * * `Kwajalein` - (UTC+1200) Kwajalein
     * * `Pacific/Fiji` - (UTC+1200) Pacific/Fiji
     * * `Pacific/Funafuti` - (UTC+1200) Pacific/Funafuti
     * * `Pacific/Kwajalein` - (UTC+1200) Pacific/Kwajalein
     * * `Pacific/Majuro` - (UTC+1200) Pacific/Majuro
     * * `Pacific/Nauru` - (UTC+1200) Pacific/Nauru
     * * `Pacific/Norfolk` - (UTC+1200) Pacific/Norfolk
     * * `Pacific/Tarawa` - (UTC+1200) Pacific/Tarawa
     * * `Pacific/Wake` - (UTC+1200) Pacific/Wake
     * * `Pacific/Wallis` - (UTC+1200) Pacific/Wallis
     * * `Antarctica/McMurdo` - (UTC+1300) Antarctica/McMurdo
     * * `Antarctica/South_Pole` - (UTC+1300) Antarctica/South_Pole
     * * `Etc/GMT-13` - (UTC+1300) Etc/GMT-13
     * * `NZ` - (UTC+1300) NZ
     * * `Pacific/Apia` - (UTC+1300) Pacific/Apia
     * * `Pacific/Auckland` - (UTC+1300) Pacific/Auckland
     * * `Pacific/Enderbury` - (UTC+1300) Pacific/Enderbury
     * * `Pacific/Fakaofo` - (UTC+1300) Pacific/Fakaofo
     * * `Pacific/Kanton` - (UTC+1300) Pacific/Kanton
     * * `Pacific/Tongatapu` - (UTC+1300) Pacific/Tongatapu
     * * `NZ-CHAT` - (UTC+1345) NZ-CHAT
     * * `Pacific/Chatham` - (UTC+1345) Pacific/Chatham
     * * `Etc/GMT-14` - (UTC+1400) Etc/GMT-14
     * * `Pacific/Kiritimati` - (UTC+1400) Pacific/Kiritimati
     */
    timezone?: 'Etc/GMT+12' | 'Etc/GMT+11' | 'Pacific/Midway' | 'Pacific/Niue' | 'Pacific/Pago_Pago' | 'Pacific/Samoa' | 'US/Samoa' | 'America/Adak' | 'America/Atka' | 'Etc/GMT+10' | 'HST' | 'Pacific/Honolulu' | 'Pacific/Johnston' | 'Pacific/Rarotonga' | 'Pacific/Tahiti' | 'US/Aleutian' | 'US/Hawaii' | 'Pacific/Marquesas' | 'America/Anchorage' | 'America/Juneau' | 'America/Metlakatla' | 'America/Nome' | 'America/Sitka' | 'America/Yakutat' | 'Etc/GMT+9' | 'Pacific/Gambier' | 'US/Alaska' | 'America/Ensenada' | 'America/Los_Angeles' | 'America/Santa_Isabel' | 'America/Tijuana' | 'Etc/GMT+8' | 'Mexico/BajaNorte' | 'PST8PDT' | 'Pacific/Pitcairn' | 'US/Pacific' | 'America/Boise' | 'America/Cambridge_Bay' | 'America/Ciudad_Juarez' | 'America/Creston' | 'America/Dawson' | 'America/Dawson_Creek' | 'America/Denver' | 'America/Fort_Nelson' | 'America/Hermosillo' | 'America/Mazatlan' | 'America/Phoenix' | 'America/Shiprock' | 'America/Vancouver' | 'America/Whitehorse' | 'Canada/Pacific' | 'Canada/Yukon' | 'Etc/GMT+7' | 'MST' | 'MST7MDT' | 'Mexico/BajaSur' | 'Navajo' | 'US/Arizona' | 'US/Mountain' | 'America/Bahia_Banderas' | 'America/Belize' | 'America/Chicago' | 'America/Chihuahua' | 'America/Costa_Rica' | 'America/Edmonton' | 'America/El_Salvador' | 'America/Guatemala' | 'America/Indiana/Knox' | 'America/Indiana/Tell_City' | 'America/Inuvik' | 'America/Knox_IN' | 'America/Managua' | 'America/Matamoros' | 'America/Menominee' | 'America/Merida' | 'America/Mexico_City' | 'America/Monterrey' | 'America/North_Dakota/Beulah' | 'America/North_Dakota/Center' | 'America/North_Dakota/New_Salem' | 'America/Ojinaga' | 'America/Rankin_Inlet' | 'America/Regina' | 'America/Resolute' | 'America/Swift_Current' | 'America/Tegucigalpa' | 'America/Yellowknife' | 'CST6CDT' | 'Canada/Central' | 'Canada/Mountain' | 'Canada/Saskatchewan' | 'Etc/GMT+6' | 'Mexico/General' | 'Pacific/Galapagos' | 'US/Central' | 'US/Indiana-Starke' | 'America/Atikokan' | 'America/Bogota' | 'America/Cancun' | 'America/Cayman' | 'America/Coral_Harbour' | 'America/Detroit' | 'America/Eirunepe' | 'America/Fort_Wayne' | 'America/Grand_Turk' | 'America/Guayaquil' | 'America/Indiana/Indianapolis' | 'America/Indiana/Marengo' | 'America/Indiana/Petersburg' | 'America/Indiana/Vevay' | 'America/Indiana/Vincennes' | 'America/Indiana/Winamac' | 'America/Indianapolis' | 'America/Iqaluit' | 'America/Jamaica' | 'America/Kentucky/Louisville' | 'America/Kentucky/Monticello' | 'America/Lima' | 'America/Louisville' | 'America/Montreal' | 'America/Nassau' | 'America/New_York' | 'America/Nipigon' | 'America/Panama' | 'America/Pangnirtung' | 'America/Port-au-Prince' | 'America/Porto_Acre' | 'America/Rainy_River' | 'America/Rio_Branco' | 'America/Thunder_Bay' | 'America/Toronto' | 'America/Winnipeg' | 'Brazil/Acre' | 'Canada/Eastern' | 'Chile/EasterIsland' | 'Cuba' | 'EST' | 'EST5EDT' | 'Etc/GMT+5' | 'Jamaica' | 'Pacific/Easter' | 'US/East-Indiana' | 'US/Eastern' | 'US/Michigan' | 'America/Anguilla' | 'America/Antigua' | 'America/Aruba' | 'America/Barbados' | 'America/Blanc-Sablon' | 'America/Boa_Vista' | 'America/Campo_Grande' | 'America/Caracas' | 'America/Cuiaba' | 'America/Curacao' | 'America/Dominica' | 'America/Glace_Bay' | 'America/Goose_Bay' | 'America/Grenada' | 'America/Guadeloupe' | 'America/Guyana' | 'America/Halifax' | 'America/Havana' | 'America/Kralendijk' | 'America/La_Paz' | 'America/Lower_Princes' | 'America/Manaus' | 'America/Marigot' | 'America/Martinique' | 'America/Moncton' | 'America/Montserrat' | 'America/Port_of_Spain' | 'America/Porto_Velho' | 'America/Puerto_Rico' | 'America/Santo_Domingo' | 'America/St_Barthelemy' | 'America/St_Kitts' | 'America/St_Lucia' | 'America/St_Thomas' | 'America/St_Vincent' | 'America/Thule' | 'America/Tortola' | 'America/Virgin' | 'Atlantic/Bermuda' | 'Brazil/West' | 'Canada/Atlantic' | 'Etc/GMT+4' | 'America/St_Johns' | 'Canada/Newfoundland' | 'America/Araguaina' | 'America/Argentina/Buenos_Aires' | 'America/Argentina/Catamarca' | 'America/Argentina/ComodRivadavia' | 'America/Argentina/Cordoba' | 'America/Argentina/Jujuy' | 'America/Argentina/La_Rioja' | 'America/Argentina/Mendoza' | 'America/Argentina/Rio_Gallegos' | 'America/Argentina/Salta' | 'America/Argentina/San_Juan' | 'America/Argentina/San_Luis' | 'America/Argentina/Tucuman' | 'America/Argentina/Ushuaia' | 'America/Asuncion' | 'America/Bahia' | 'America/Belem' | 'America/Buenos_Aires' | 'America/Catamarca' | 'America/Cayenne' | 'America/Cordoba' | 'America/Coyhaique' | 'America/Fortaleza' | 'America/Jujuy' | 'America/Maceio' | 'America/Mendoza' | 'America/Miquelon' | 'America/Montevideo' | 'America/Paramaribo' | 'America/Punta_Arenas' | 'America/Recife' | 'America/Rosario' | 'America/Santarem' | 'America/Santiago' | 'America/Sao_Paulo' | 'Antarctica/Palmer' | 'Antarctica/Rothera' | 'Atlantic/Stanley' | 'Brazil/East' | 'Chile/Continental' | 'Etc/GMT+3' | 'America/Godthab' | 'America/Noronha' | 'America/Nuuk' | 'America/Scoresbysund' | 'Atlantic/South_Georgia' | 'Brazil/DeNoronha' | 'Etc/GMT+2' | 'Atlantic/Azores' | 'Atlantic/Cape_Verde' | 'Etc/GMT+1' | 'Africa/Abidjan' | 'Africa/Accra' | 'Africa/Bamako' | 'Africa/Banjul' | 'Africa/Bissau' | 'Africa/Casablanca' | 'Africa/Conakry' | 'Africa/Dakar' | 'Africa/El_Aaiun' | 'Africa/Freetown' | 'Africa/Lome' | 'Africa/Monrovia' | 'Africa/Nouakchott' | 'Africa/Ouagadougou' | 'Africa/Sao_Tome' | 'Africa/Timbuktu' | 'America/Danmarkshavn' | 'Antarctica/Troll' | 'Atlantic/Canary' | 'Atlantic/Faeroe' | 'Atlantic/Faroe' | 'Atlantic/Madeira' | 'Atlantic/Reykjavik' | 'Atlantic/St_Helena' | 'Eire' | 'Etc/GMT' | 'Etc/GMT+0' | 'Etc/GMT-0' | 'Etc/GMT0' | 'Etc/Greenwich' | 'Etc/UCT' | 'Etc/UTC' | 'Etc/Universal' | 'Etc/Zulu' | 'Europe/Belfast' | 'Europe/Dublin' | 'Europe/Guernsey' | 'Europe/Isle_of_Man' | 'Europe/Jersey' | 'Europe/Lisbon' | 'Europe/London' | 'GB' | 'GB-Eire' | 'GMT' | 'GMT+0' | 'GMT-0' | 'GMT0' | 'Greenwich' | 'Iceland' | 'Portugal' | 'UCT' | 'UTC' | 'Universal' | 'WET' | 'Zulu' | 'localtime' | 'Africa/Algiers' | 'Africa/Bangui' | 'Africa/Brazzaville' | 'Africa/Ceuta' | 'Africa/Douala' | 'Africa/Kinshasa' | 'Africa/Lagos' | 'Africa/Libreville' | 'Africa/Luanda' | 'Africa/Malabo' | 'Africa/Ndjamena' | 'Africa/Niamey' | 'Africa/Porto-Novo' | 'Africa/Tunis' | 'Arctic/Longyearbyen' | 'Atlantic/Jan_Mayen' | 'CET' | 'Etc/GMT-1' | 'Europe/Amsterdam' | 'Europe/Andorra' | 'Europe/Belgrade' | 'Europe/Berlin' | 'Europe/Bratislava' | 'Europe/Brussels' | 'Europe/Budapest' | 'Europe/Busingen' | 'Europe/Copenhagen' | 'Europe/Gibraltar' | 'Europe/Ljubljana' | 'Europe/Luxembourg' | 'Europe/Madrid' | 'Europe/Malta' | 'Europe/Monaco' | 'Europe/Oslo' | 'Europe/Paris' | 'Europe/Podgorica' | 'Europe/Prague' | 'Europe/Rome' | 'Europe/San_Marino' | 'Europe/Sarajevo' | 'Europe/Skopje' | 'Europe/Stockholm' | 'Europe/Tirane' | 'Europe/Vaduz' | 'Europe/Vatican' | 'Europe/Vienna' | 'Europe/Warsaw' | 'Europe/Zagreb' | 'Europe/Zurich' | 'MET' | 'Poland' | 'Africa/Blantyre' | 'Africa/Bujumbura' | 'Africa/Cairo' | 'Africa/Gaborone' | 'Africa/Harare' | 'Africa/Johannesburg' | 'Africa/Juba' | 'Africa/Khartoum' | 'Africa/Kigali' | 'Africa/Lubumbashi' | 'Africa/Lusaka' | 'Africa/Maputo' | 'Africa/Maseru' | 'Africa/Mbabane' | 'Africa/Tripoli' | 'Africa/Windhoek' | 'Asia/Beirut' | 'Asia/Famagusta' | 'Asia/Gaza' | 'Asia/Hebron' | 'Asia/Jerusalem' | 'Asia/Nicosia' | 'Asia/Tel_Aviv' | 'EET' | 'Egypt' | 'Etc/GMT-2' | 'Europe/Athens' | 'Europe/Bucharest' | 'Europe/Chisinau' | 'Europe/Helsinki' | 'Europe/Kaliningrad' | 'Europe/Kiev' | 'Europe/Kyiv' | 'Europe/Mariehamn' | 'Europe/Nicosia' | 'Europe/Riga' | 'Europe/Sofia' | 'Europe/Tallinn' | 'Europe/Tiraspol' | 'Europe/Uzhgorod' | 'Europe/Vilnius' | 'Europe/Zaporozhye' | 'Israel' | 'Libya' | 'Africa/Addis_Ababa' | 'Africa/Asmara' | 'Africa/Asmera' | 'Africa/Dar_es_Salaam' | 'Africa/Djibouti' | 'Africa/Kampala' | 'Africa/Mogadishu' | 'Africa/Nairobi' | 'Antarctica/Syowa' | 'Asia/Aden' | 'Asia/Amman' | 'Asia/Baghdad' | 'Asia/Bahrain' | 'Asia/Damascus' | 'Asia/Istanbul' | 'Asia/Kuwait' | 'Asia/Qatar' | 'Asia/Riyadh' | 'Etc/GMT-3' | 'Europe/Istanbul' | 'Europe/Kirov' | 'Europe/Minsk' | 'Europe/Moscow' | 'Europe/Simferopol' | 'Europe/Volgograd' | 'Indian/Antananarivo' | 'Indian/Comoro' | 'Indian/Mayotte' | 'Turkey' | 'W-SU' | 'Asia/Tehran' | 'Iran' | 'Asia/Baku' | 'Asia/Dubai' | 'Asia/Muscat' | 'Asia/Tbilisi' | 'Asia/Yerevan' | 'Etc/GMT-4' | 'Europe/Astrakhan' | 'Europe/Samara' | 'Europe/Saratov' | 'Europe/Ulyanovsk' | 'Indian/Mahe' | 'Indian/Mauritius' | 'Indian/Reunion' | 'Asia/Kabul' | 'Antarctica/Mawson' | 'Antarctica/Vostok' | 'Asia/Almaty' | 'Asia/Aqtau' | 'Asia/Aqtobe' | 'Asia/Ashgabat' | 'Asia/Ashkhabad' | 'Asia/Atyrau' | 'Asia/Dushanbe' | 'Asia/Karachi' | 'Asia/Oral' | 'Asia/Qostanay' | 'Asia/Qyzylorda' | 'Asia/Samarkand' | 'Asia/Tashkent' | 'Asia/Yekaterinburg' | 'Etc/GMT-5' | 'Indian/Kerguelen' | 'Indian/Maldives' | 'Asia/Calcutta' | 'Asia/Colombo' | 'Asia/Kolkata' | 'Asia/Kathmandu' | 'Asia/Katmandu' | 'Asia/Bishkek' | 'Asia/Dacca' | 'Asia/Dhaka' | 'Asia/Kashgar' | 'Asia/Omsk' | 'Asia/Thimbu' | 'Asia/Thimphu' | 'Asia/Urumqi' | 'Etc/GMT-6' | 'Indian/Chagos' | 'Asia/Rangoon' | 'Asia/Yangon' | 'Indian/Cocos' | 'Antarctica/Davis' | 'Asia/Bangkok' | 'Asia/Barnaul' | 'Asia/Ho_Chi_Minh' | 'Asia/Hovd' | 'Asia/Jakarta' | 'Asia/Krasnoyarsk' | 'Asia/Novokuznetsk' | 'Asia/Novosibirsk' | 'Asia/Phnom_Penh' | 'Asia/Pontianak' | 'Asia/Saigon' | 'Asia/Tomsk' | 'Asia/Vientiane' | 'Etc/GMT-7' | 'Indian/Christmas' | 'Antarctica/Casey' | 'Asia/Brunei' | 'Asia/Choibalsan' | 'Asia/Chongqing' | 'Asia/Chungking' | 'Asia/Harbin' | 'Asia/Hong_Kong' | 'Asia/Irkutsk' | 'Asia/Kuala_Lumpur' | 'Asia/Kuching' | 'Asia/Macao' | 'Asia/Macau' | 'Asia/Makassar' | 'Asia/Manila' | 'Asia/Shanghai' | 'Asia/Singapore' | 'Asia/Taipei' | 'Asia/Ujung_Pandang' | 'Asia/Ulaanbaatar' | 'Asia/Ulan_Bator' | 'Australia/Perth' | 'Australia/West' | 'Etc/GMT-8' | 'Hongkong' | 'PRC' | 'ROC' | 'Singapore' | 'Australia/Eucla' | 'Asia/Chita' | 'Asia/Dili' | 'Asia/Jayapura' | 'Asia/Khandyga' | 'Asia/Pyongyang' | 'Asia/Seoul' | 'Asia/Tokyo' | 'Asia/Yakutsk' | 'Etc/GMT-9' | 'Japan' | 'Pacific/Palau' | 'ROK' | 'Australia/Darwin' | 'Australia/North' | 'Antarctica/DumontDUrville' | 'Asia/Ust-Nera' | 'Asia/Vladivostok' | 'Australia/Brisbane' | 'Australia/Lindeman' | 'Australia/Queensland' | 'Etc/GMT-10' | 'Pacific/Chuuk' | 'Pacific/Guam' | 'Pacific/Port_Moresby' | 'Pacific/Saipan' | 'Pacific/Truk' | 'Pacific/Yap' | 'Australia/Adelaide' | 'Australia/Broken_Hill' | 'Australia/South' | 'Australia/Yancowinna' | 'Antarctica/Macquarie' | 'Asia/Magadan' | 'Asia/Sakhalin' | 'Asia/Srednekolymsk' | 'Australia/ACT' | 'Australia/Canberra' | 'Australia/Currie' | 'Australia/Hobart' | 'Australia/LHI' | 'Australia/Lord_Howe' | 'Australia/Melbourne' | 'Australia/NSW' | 'Australia/Sydney' | 'Australia/Tasmania' | 'Australia/Victoria' | 'Etc/GMT-11' | 'Pacific/Bougainville' | 'Pacific/Efate' | 'Pacific/Guadalcanal' | 'Pacific/Kosrae' | 'Pacific/Noumea' | 'Pacific/Pohnpei' | 'Pacific/Ponape' | 'Asia/Anadyr' | 'Asia/Kamchatka' | 'Etc/GMT-12' | 'Kwajalein' | 'Pacific/Fiji' | 'Pacific/Funafuti' | 'Pacific/Kwajalein' | 'Pacific/Majuro' | 'Pacific/Nauru' | 'Pacific/Norfolk' | 'Pacific/Tarawa' | 'Pacific/Wake' | 'Pacific/Wallis' | 'Antarctica/McMurdo' | 'Antarctica/South_Pole' | 'Etc/GMT-13' | 'NZ' | 'Pacific/Apia' | 'Pacific/Auckland' | 'Pacific/Enderbury' | 'Pacific/Fakaofo' | 'Pacific/Kanton' | 'Pacific/Tongatapu' | 'NZ-CHAT' | 'Pacific/Chatham' | 'Etc/GMT-14' | 'Pacific/Kiritimati';
    clock24Hours?: boolean;
    /**
     * * `light` - Light
     * * `dark` - Dark
     * * `system` - Default to system
     */
    theme?: 'light' | 'dark' | 'system';
    /**
     * * `default` - Default
     * * `ash` - Ash
     * * `midnight` - Midnight
     */
    themeVariantDark?: 'default' | 'ash' | 'midnight';
    /**
     * * `recommended` - Recommended
     * * `latest` - Latest
     * * `oldest` - Oldest
     */
    defaultIssueEvent?: 'recommended' | 'latest' | 'oldest';
    prefersIssueDetailsStreamlinedUI?: boolean;
};
type Visualize = {
    chartType?: number;
    yAxes: Array<string>;
    /**
     * Ordered fill(...) and smooth(...) expressions. Use an empty list to clear the pipeline.
     */
    transformations?: Array<string>;
};
/**
 * Widget grid layout position and dimensions.
 *
 * The dashboard uses a 6-column grid. Required keys: x, y, w, h, minH.
 * Constraints: x (0-5), y (>= 0), w (1-6), h (>= 1), minH (>= 1), and x + w <= 6.
 */
type WidgetLayout = {
    /**
     * Column position (0-indexed).
     */
    x: number;
    /**
     * Row position (0-indexed).
     */
    y: number;
    /**
     * Width in grid columns (1-6).
     */
    w: number;
    /**
     * Height in grid rows.
     */
    h: number;
    /**
     * Minimum height in grid rows.
     */
    min_h: number;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type WizardSessionInitialize = {
    organization_slug?: string | null;
    project_slug?: string | null;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type WizardSessionSelect = {
    organization_id: number;
    project_id: number;
};
type WorkflowCommandRequest = {
    /**
     * Stable ID for retrying this command.
     */
    requestId?: string;
    /**
     * ID of the node awaiting input.
     */
    nodeId?: string;
    /**
     * ID of the pending input request.
     */
    inputId?: string;
    /**
     * Answers in question order.
     */
    answers?: Array<string>;
    /**
     * Optional instructions to the running investigation.
     */
    note?: string;
    /**
     * The command to deliver.
     *
     * * `cancel`
     * * `provide_input`
     * * `steer`
     * * `retry`
     * * `recheck`
     */
    command: 'cancel' | 'provide_input' | 'steer' | 'retry' | 'recheck';
};
type WorkflowConfigCreate = {
    slackChannel?: SlackChannel | null;
    /**
     * * `breached_metric_investigation`
     * * `scheduled_investigation`
     */
    strategy: 'breached_metric_investigation' | 'scheduled_investigation';
    enabled?: boolean;
    environments?: Array<string>;
    projectIds?: Array<number>;
    name?: string | null;
    serviceAccount: ServiceAccountGrant;
    actionSettings?: ActionSettings;
    cronSchedules?: Array<CronSchedule>;
    monitorIds?: Array<number>;
};
type WorkflowConfigUpdate = {
    slackChannel?: SlackChannel | null;
    enabled?: boolean;
    serviceAccount?: ServiceAccountGrant;
    name?: string;
    actionSettings?: ActionSettings;
    cronSchedules?: Array<CronSchedule>;
    environments?: Array<string>;
    projectIds?: Array<number>;
    monitorIds?: Array<number>;
};
type WorkflowGroupHistory = {
    group: {
        /**
         * Whether the issue includes unhandled events
         */
        isUnhandled?: boolean;
        /**
         * Total number of events in the issue
         */
        count?: string;
        /**
         * Number of users affected by the issue
         */
        userCount?: number;
        /**
         * When the issue was first seen (ISO 8601)
         */
        firstSeen?: string | null;
        /**
         * When the issue was last seen (ISO 8601)
         */
        lastSeen?: string | null;
        /**
         * Additional data derived for the issue. Only included when requested with expand
         */
        derivedData?: {
            /**
             * Action that blocks progress on the issue: none, approve_root_cause, approve_plan, approve_code_changes or merge_pr
             */
            blocker: string;
            /**
             * How far the issue is toward resolution: identified, assigned, diagnosed, fix_proposed or fix_applied
             */
            progress: string;
            /**
             * Status of the issue from its action log: open or closed
             */
            status: string;
            /**
             * Number of times the issue was viewed
             */
            viewCount: number;
            /**
             * Whether an open pull request is linked to the issue
             */
            hasOpenFixPr: boolean;
            /**
             * Whether the issue has an assignee
             */
            isAssigned: boolean;
            /**
             * Whether a root cause was found for the issue
             */
            hasRootCause: boolean;
            /**
             * Furthest Autofix step completed: none, root_cause, solution, code_changes, pr_created or pr_iteration
             */
            lastCompletedAutofixStep: string;
            /**
             * When the issue's progress last advanced (ISO 8601)
             */
            lastProgressedAt: string | null;
            /**
             * The issue's impact assessment, or null when no assessment is available
             */
            impact?: {
                /**
                 * Estimated per-occurrence impact on the end user's capability from 0 to 100
                 */
                score: number | null;
                /**
                 * Impact level derived from the assessment score
                 */
                level: 'super_low' | 'low' | 'moderate' | 'high' | 'super_high' | null;
                /**
                 * Human-readable description of the capability affected by the issue
                 */
                description: string;
                /**
                 * Evidence-backed claims supporting the impact assessment
                 */
                citations: Array<{
                    /**
                     * Stable identifier for the evidence supporting this claim
                     */
                    reference: string;
                    /**
                     * Concise explanation of what the cited evidence establishes
                     */
                    claim: string;
                    /**
                     * The category of evidence cited, such as an event, trace, replay, or log
                     */
                    source: string;
                }>;
                /**
                 * ID of the issue event used to generate the impact assessment
                 */
                sourceEventId: string;
                /**
                 * UUID of the Seer run that produced the impact assessment
                 */
                runUuid: string | null;
                /**
                 * Version of the prompt that produced the impact assessment
                 */
                promptVersion: string | null;
            } | null;
        };
        /**
         * ID of the issue
         */
        id: string;
        /**
         * ID used in the issue's public share URL. Null when the issue isn't shared
         */
        shareId: string | null;
        /**
         * Short ID of the issue, such as PROJECT-1A
         */
        shortId: string | null;
        /**
         * Title of the issue
         */
        title: string;
        /**
         * Function or module where the issue occurs
         */
        culprit: string | null;
        /**
         * URL of the issue in Sentry
         */
        permalink: string;
        /**
         * Logger of the issue's events
         */
        logger: string | null;
        /**
         * Severity level of the issue
         */
        level: 'sample' | 'debug' | 'info' | 'warning' | 'error' | 'fatal' | 'unknown';
        /**
         * Issue status
         */
        status: 'resolved' | 'ignored' | 'pending_deletion' | 'pending_merge' | 'reprocessing' | 'unresolved';
        /**
         * Details of the issue's status, such as when an ignore expires or which release resolves it
         */
        statusDetails: {
            /**
             * Number of additional events after which the issue stops being ignored
             */
            ignoreCount?: number | null;
            /**
             * When the issue stops being ignored (ISO 8601)
             */
            ignoreUntil?: string | null;
            /**
             * Number of additional affected users after which the issue stops being ignored
             */
            ignoreUserCount?: number | null;
            /**
             * Time window in minutes for ignoreUserCount
             */
            ignoreUserWindow?: number | null;
            /**
             * Time window in minutes for ignoreCount
             */
            ignoreWindow?: number | null;
            /**
             * User who ignored or resolved the issue
             */
            actor?: {
                /**
                 * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                 */
                identities?: Array<{
                    /**
                     * SSO identity ID
                     */
                    id: string;
                    /**
                     * User's identifier at the auth provider
                     */
                    name: string;
                    /**
                     * Organization the auth provider belongs to
                     */
                    organization: {
                        /**
                         * Organization slug
                         */
                        slug: string;
                        /**
                         * Organization name
                         */
                        name: string;
                    };
                    /**
                     * Auth provider of the identity
                     */
                    provider: {
                        /**
                         * Auth provider key, such as google or saml2
                         */
                        id: string;
                        /**
                         * Display name of the auth provider
                         */
                        name: string;
                    };
                    /**
                     * When the identity was last verified by signing in through the auth provider
                     */
                    dateVerified: string;
                    /**
                     * When the identity was last synced from the auth provider
                     */
                    dateSynced: string;
                }>;
                /**
                 * User avatar
                 */
                avatar?: {
                    /**
                     * Avatar type
                     */
                    avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                    /**
                     * ID of the uploaded avatar image, or null
                     */
                    avatarUuid?: string | null;
                    /**
                     * URL of the avatar image, or null if none is set
                     */
                    avatarUrl?: string | null;
                };
                /**
                 * Two-factor authenticators of the user, without backup methods such as recovery codes
                 */
                authenticators?: Array<{
                    /**
                     * Authenticator ID
                     */
                    id: string;
                    /**
                     * Authenticator type, such as totp, sms, u2f or recovery
                     */
                    type: string;
                    /**
                     * Display name of the authenticator type
                     */
                    name: string;
                    /**
                     * When the authenticator was added
                     */
                    dateCreated: string;
                    /**
                     * When the authenticator was last used, or null
                     */
                    dateUsed: string | null;
                }>;
                /**
                 * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                 */
                canReset2fa?: boolean;
                /**
                 * User ID
                 */
                id: string;
                /**
                 * Display name: the user's name, or their email or username if no name is set
                 */
                name: string;
                /**
                 * Username
                 */
                username: string;
                /**
                 * Primary email address
                 */
                email: string;
                /**
                 * Gravatar URL for the primary email address
                 */
                avatarUrl: string;
                /**
                 * Whether the account is active
                 */
                isActive: boolean;
                /**
                 * Whether the account is suspended. Suspended users can't sign in
                 */
                isSuspended: boolean;
                /**
                 * Whether the user has a password set
                 */
                hasPasswordAuth: boolean;
                /**
                 * Whether the account is managed, which stops the user from changing their username, password and similar details
                 */
                isManaged: boolean;
                /**
                 * When the account was created
                 */
                dateJoined: string;
                /**
                 * When the user last signed in, or null
                 */
                lastLogin: string | null;
                /**
                 * Whether the user has two-factor authentication enabled
                 */
                has2fa: boolean;
                /**
                 * When the user was last active, or null
                 */
                lastActive: string | null;
                /**
                 * Whether the user is a superuser
                 */
                isSuperuser: boolean;
                /**
                 * Whether the user has staff status
                 */
                isStaff: boolean;
                /**
                 * Deprecated. Always an empty object
                 */
                experiments: {
                    [key: string]: string;
                };
                /**
                 * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                 */
                emails: Array<{
                    /**
                     * Email ID
                     */
                    id: string;
                    /**
                     * Email address
                     */
                    email: string;
                    /**
                     * Whether the email address is verified
                     */
                    is_verified: boolean;
                }>;
            } | null;
            /**
             * Whether the issue is resolved in the next release
             */
            inNextRelease?: boolean;
            /**
             * Version of the release the issue is resolved in
             */
            inRelease?: string;
            /**
             * Commit the issue is resolved in
             */
            inCommit?: {
                /**
                 * Commit SHA
                 */
                id: string;
                /**
                 * Commit message
                 */
                message: string | null;
                /**
                 * When the commit was made (ISO 8601)
                 */
                dateCreated: string;
                /**
                 * Pull request the commit belongs to
                 */
                pullRequest: {
                    /**
                     * Number or key of the pull request in the provider
                     */
                    id: string;
                    /**
                     * Title of the pull request
                     */
                    title: string | null;
                    /**
                     * Description of the pull request
                     */
                    message: string | null;
                    /**
                     * When Sentry recorded the pull request (ISO 8601)
                     */
                    dateCreated: string;
                    /**
                     * When the pull request was merged (ISO 8601). Null when it isn't merged
                     */
                    mergedAt: string | null;
                    /**
                     * State of the pull request: merged, open, closed, draft or unknown. Null when not known
                     */
                    status: 'merged' | 'open' | 'closed' | 'draft' | 'unknown' | null;
                    /**
                     * Repository of the pull request
                     */
                    repository: {
                        /**
                         * URL of the repository
                         */
                        url?: string | null;
                        /**
                         * Provider of the repository, with its id and name
                         */
                        provider?: {
                            [key: string]: string;
                        };
                        /**
                         * Status of the repository
                         */
                        status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                        /**
                         * ID of the repository's integration. Null for repositories added without an integration
                         */
                        integrationId?: string | null;
                        /**
                         * Identifier of the repository in the provider, such as owner/name
                         */
                        externalSlug?: string | null;
                        /**
                         * ID of the repository in the provider
                         */
                        externalId?: string | null;
                        /**
                         * Settings of the repository. Only set when expand includes settings. Null when it has none
                         */
                        settings?: {
                            /**
                             * Whether AI code review is on for the repository
                             */
                            enabledCodeReview: boolean;
                            /**
                             * Pull request events that start a code review: on_new_commit or on_ready_for_review
                             */
                            codeReviewTriggers: Array<string>;
                        } | null;
                        /**
                         * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                         */
                        projects?: Array<{
                            /**
                             * ID of the project
                             */
                            id: string;
                            /**
                             * Slug of the project
                             */
                            slug: string;
                            /**
                             * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                             */
                            source: string;
                            /**
                             * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                             */
                            sourceRoots: Array<string>;
                        }>;
                        /**
                         * ID of the repository
                         */
                        id: string;
                        /**
                         * Name of the repository, such as owner/name
                         */
                        name: string;
                        /**
                         * When the repository was added to Sentry (ISO 8601)
                         */
                        dateCreated: string;
                    };
                    /**
                     * Author of the pull request, or an empty object when it has none
                     */
                    author: {
                        /**
                         * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                         */
                        identities?: Array<{
                            /**
                             * SSO identity ID
                             */
                            id: string;
                            /**
                             * User's identifier at the auth provider
                             */
                            name: string;
                            /**
                             * Organization the auth provider belongs to
                             */
                            organization: {
                                /**
                                 * Organization slug
                                 */
                                slug: string;
                                /**
                                 * Organization name
                                 */
                                name: string;
                            };
                            /**
                             * Auth provider of the identity
                             */
                            provider: {
                                /**
                                 * Auth provider key, such as google or saml2
                                 */
                                id: string;
                                /**
                                 * Display name of the auth provider
                                 */
                                name: string;
                            };
                            /**
                             * When the identity was last verified by signing in through the auth provider
                             */
                            dateVerified: string;
                            /**
                             * When the identity was last synced from the auth provider
                             */
                            dateSynced: string;
                        }>;
                        /**
                         * User avatar
                         */
                        avatar?: {
                            /**
                             * Avatar type
                             */
                            avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                            /**
                             * ID of the uploaded avatar image, or null
                             */
                            avatarUuid?: string | null;
                            /**
                             * URL of the avatar image, or null if none is set
                             */
                            avatarUrl?: string | null;
                        };
                        /**
                         * Two-factor authenticators of the user, without backup methods such as recovery codes
                         */
                        authenticators?: Array<{
                            /**
                             * Authenticator ID
                             */
                            id: string;
                            /**
                             * Authenticator type, such as totp, sms, u2f or recovery
                             */
                            type: string;
                            /**
                             * Display name of the authenticator type
                             */
                            name: string;
                            /**
                             * When the authenticator was added
                             */
                            dateCreated: string;
                            /**
                             * When the authenticator was last used, or null
                             */
                            dateUsed: string | null;
                        }>;
                        /**
                         * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                         */
                        canReset2fa?: boolean;
                        /**
                         * User ID
                         */
                        id: string;
                        /**
                         * Display name: the user's name, or their email or username if no name is set
                         */
                        name: string;
                        /**
                         * Username
                         */
                        username: string;
                        /**
                         * Primary email address
                         */
                        email: string;
                        /**
                         * Gravatar URL for the primary email address
                         */
                        avatarUrl: string;
                        /**
                         * Whether the account is active
                         */
                        isActive: boolean;
                        /**
                         * Whether the account is suspended. Suspended users can't sign in
                         */
                        isSuspended: boolean;
                        /**
                         * Whether the user has a password set
                         */
                        hasPasswordAuth: boolean;
                        /**
                         * Whether the account is managed, which stops the user from changing their username, password and similar details
                         */
                        isManaged: boolean;
                        /**
                         * When the account was created
                         */
                        dateJoined: string;
                        /**
                         * When the user last signed in, or null
                         */
                        lastLogin: string | null;
                        /**
                         * Whether the user has two-factor authentication enabled
                         */
                        has2fa: boolean;
                        /**
                         * When the user was last active, or null
                         */
                        lastActive: string | null;
                        /**
                         * Whether the user is a superuser
                         */
                        isSuperuser: boolean;
                        /**
                         * Whether the user has staff status
                         */
                        isStaff: boolean;
                        /**
                         * Deprecated. Always an empty object
                         */
                        experiments: {
                            [key: string]: string;
                        };
                        /**
                         * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                         */
                        emails: Array<{
                            /**
                             * Email ID
                             */
                            id: string;
                            /**
                             * Email address
                             */
                            email: string;
                            /**
                             * Whether the email address is verified
                             */
                            is_verified: boolean;
                        }>;
                    } | {
                        /**
                         * Commit author name
                         */
                        name: string | null;
                        /**
                         * Commit author email
                         */
                        email: string;
                    } | {
                        [key: string]: unknown;
                    };
                    /**
                     * URL of the pull request in the provider, or null when the provider can't build one
                     */
                    externalUrl: string | null;
                } | null;
                /**
                 * How the commit was found as a suspect commit: via commit in release or via SCM integration. Empty for other commits
                 */
                suspectCommitType: string;
                /**
                 * Repository the commit belongs to
                 */
                repository?: {
                    /**
                     * URL of the repository
                     */
                    url?: string | null;
                    /**
                     * Provider of the repository, with its id and name
                     */
                    provider?: {
                        [key: string]: string;
                    };
                    /**
                     * Status of the repository
                     */
                    status?: 'active' | 'disabled' | 'pending_deletion' | 'deletion_in_progress';
                    /**
                     * ID of the repository's integration. Null for repositories added without an integration
                     */
                    integrationId?: string | null;
                    /**
                     * Identifier of the repository in the provider, such as owner/name
                     */
                    externalSlug?: string | null;
                    /**
                     * ID of the repository in the provider
                     */
                    externalId?: string | null;
                    /**
                     * Settings of the repository. Only set when expand includes settings. Null when it has none
                     */
                    settings?: {
                        /**
                         * Whether AI code review is on for the repository
                         */
                        enabledCodeReview: boolean;
                        /**
                         * Pull request events that start a code review: on_new_commit or on_ready_for_review
                         */
                        codeReviewTriggers: Array<string>;
                    } | null;
                    /**
                     * Projects linked to the repository that the caller can access, strongest link first. Only set when expand includes projects
                     */
                    projects?: Array<{
                        /**
                         * ID of the project
                         */
                        id: string;
                        /**
                         * Slug of the project
                         */
                        slug: string;
                        /**
                         * How the link was made: manual, scm_onboarding, auto_event, auto_name_match or seer_preference
                         */
                        source: string;
                        /**
                         * Source roots of the project's code mappings for the repository, such as packages/web/. An empty string is the repository root. Empty when the project has no code mapping
                         */
                        sourceRoots: Array<string>;
                    }>;
                    /**
                     * ID of the repository
                     */
                    id: string;
                    /**
                     * Name of the repository, such as owner/name
                     */
                    name: string;
                    /**
                     * When the repository was added to Sentry (ISO 8601)
                     */
                    dateCreated: string;
                };
                /**
                 * Author of the commit: a Sentry user when the email matches one, otherwise the name and email from the commit
                 */
                author?: {
                    /**
                     * SSO identities of the user. Only included for the requesting user, unless the request has active superuser or staff access
                     */
                    identities?: Array<{
                        /**
                         * SSO identity ID
                         */
                        id: string;
                        /**
                         * User's identifier at the auth provider
                         */
                        name: string;
                        /**
                         * Organization the auth provider belongs to
                         */
                        organization: {
                            /**
                             * Organization slug
                             */
                            slug: string;
                            /**
                             * Organization name
                             */
                            name: string;
                        };
                        /**
                         * Auth provider of the identity
                         */
                        provider: {
                            /**
                             * Auth provider key, such as google or saml2
                             */
                            id: string;
                            /**
                             * Display name of the auth provider
                             */
                            name: string;
                        };
                        /**
                         * When the identity was last verified by signing in through the auth provider
                         */
                        dateVerified: string;
                        /**
                         * When the identity was last synced from the auth provider
                         */
                        dateSynced: string;
                    }>;
                    /**
                     * User avatar
                     */
                    avatar?: {
                        /**
                         * Avatar type
                         */
                        avatarType?: 'letter_avatar' | 'upload' | 'gravatar';
                        /**
                         * ID of the uploaded avatar image, or null
                         */
                        avatarUuid?: string | null;
                        /**
                         * URL of the avatar image, or null if none is set
                         */
                        avatarUrl?: string | null;
                    };
                    /**
                     * Two-factor authenticators of the user, without backup methods such as recovery codes
                     */
                    authenticators?: Array<{
                        /**
                         * Authenticator ID
                         */
                        id: string;
                        /**
                         * Authenticator type, such as totp, sms, u2f or recovery
                         */
                        type: string;
                        /**
                         * Display name of the authenticator type
                         */
                        name: string;
                        /**
                         * When the authenticator was added
                         */
                        dateCreated: string;
                        /**
                         * When the authenticator was last used, or null
                         */
                        dateUsed: string | null;
                    }>;
                    /**
                     * Whether the organization can reset the user's two-factor authentication. True only if the user is a member of exactly one active organization
                     */
                    canReset2fa?: boolean;
                    /**
                     * User ID
                     */
                    id: string;
                    /**
                     * Display name: the user's name, or their email or username if no name is set
                     */
                    name: string;
                    /**
                     * Username
                     */
                    username: string;
                    /**
                     * Primary email address
                     */
                    email: string;
                    /**
                     * Gravatar URL for the primary email address
                     */
                    avatarUrl: string;
                    /**
                     * Whether the account is active
                     */
                    isActive: boolean;
                    /**
                     * Whether the account is suspended. Suspended users can't sign in
                     */
                    isSuspended: boolean;
                    /**
                     * Whether the user has a password set
                     */
                    hasPasswordAuth: boolean;
                    /**
                     * Whether the account is managed, which stops the user from changing their username, password and similar details
                     */
                    isManaged: boolean;
                    /**
                     * When the account was created
                     */
                    dateJoined: string;
                    /**
                     * When the user last signed in, or null
                     */
                    lastLogin: string | null;
                    /**
                     * Whether the user has two-factor authentication enabled
                     */
                    has2fa: boolean;
                    /**
                     * When the user was last active, or null
                     */
                    lastActive: string | null;
                    /**
                     * Whether the user is a superuser
                     */
                    isSuperuser: boolean;
                    /**
                     * Whether the user has staff status
                     */
                    isStaff: boolean;
                    /**
                     * Deprecated. Always an empty object
                     */
                    experiments: {
                        [key: string]: string;
                    };
                    /**
                     * Email addresses of the user. Only included for the requesting user or superusers; empty otherwise
                     */
                    emails: Array<{
                        /**
                         * Email ID
                         */
                        id: string;
                        /**
                         * Email address
                         */
                        email: string;
                        /**
                         * Whether the email address is verified
                         */
                        is_verified: boolean;
                    }>;
                } | {
                    /**
                     * Commit author name
                     */
                    name: string | null;
                    /**
                     * Commit author email
                     */
                    email: string;
                } | {
                    [key: string]: unknown;
                };
                /**
                 * Releases that contain the commit
                 */
                releases: Array<{
                    /**
                     * Version of the release
                     */
                    version: string;
                    /**
                     * Short version of the release
                     */
                    shortVersion: string;
                    /**
                     * Commit ref of the release
                     */
                    ref: string | null;
                    /**
                     * URL of the release
                     */
                    url: string | null;
                    /**
                     * When the release was released (ISO 8601)
                     */
                    dateReleased: string | null;
                    /**
                     * When the release was created (ISO 8601)
                     */
                    dateCreated: string;
                }>;
            };
            /**
             * Number of events still waiting to be reprocessed
             */
            pendingEvents?: number;
            /**
             * Reprocessing progress details
             */
            info?: {
                /**
                 * When reprocessing started (ISO 8601)
                 */
                dateCreated: string;
                /**
                 * Number of events in the issue when reprocessing started
                 */
                syncCount: number;
                /**
                 * Number of events to reprocess, at most the requested maximum
                 */
                totalEvents: number;
            } | null;
        };
        /**
         * Substatus of the issue, such as ongoing, regressed or escalating
         */
        substatus: 'archived_until_escalating' | 'archived_until_condition_met' | 'archived_forever' | 'escalating' | 'ongoing' | 'regressed' | 'new' | null;
        /**
         * Whether the issue is shared publicly
         */
        isPublic: boolean;
        /**
         * Platform of the issue's events
         */
        platform: string | null;
        /**
         * Priority of the issue: high, medium or low
         */
        priority: 'low' | 'medium' | 'high' | null;
        /**
         * When the priority was last set manually, which stops automatic priority updates (ISO 8601)
         */
        priorityLockedAt: string | null;
        /**
         * Seer's score for how likely the issue is to be fixable
         */
        seerFixabilityScore: number | null;
        /**
         * When Seer Autofix was last triggered for the issue (ISO 8601)
         */
        seerAutofixLastTriggered: string | null;
        /**
         * When the Seer explorer agent last completed an Autofix step for the issue (ISO 8601)
         */
        seerExplorerAutofixLastTriggered: string | null;
        /**
         * Project the issue belongs to
         */
        project: {
            /**
             * ID of the project
             */
            id: string;
            /**
             * Name of the project
             */
            name: string;
            /**
             * Slug of the project
             */
            slug: string;
            /**
             * Platform of the project
             */
            platform: string | null;
        };
        /**
         * Event type of the issue, such as error or default
         */
        type: 'default' | 'error' | 'csp' | 'nel' | 'hpkp' | 'expectct' | 'expectstaple' | 'transaction' | 'generic' | 'feedback';
        /**
         * Issue type, such as error or performance_n_plus_one_db_queries
         */
        issueType: string;
        /**
         * Issue category, such as error or performance
         */
        issueCategory: string;
        /**
         * Issue metadata
         */
        metadata: {
            /**
             * Title of default and issue platform events
             */
            title?: string;
            /**
             * Exception value, or the subtitle of an issue
             */
            value?: string;
            /**
             * Exception type of error events
             */
            type?: string;
            /**
             * Whether the SDK fabricated the exception to carry a stacktrace, so its type is a platform label rather than what went wrong
             */
            synthetic?: boolean;
            /**
             * File of the frame where the error happened
             */
            filename?: string;
            /**
             * Function of the frame where the error happened
             */
            function?: string;
            /**
             * Message of default, security and feedback events
             */
            message?: string;
            /**
             * URI that a CSP report blocked
             */
            uri?: string;
            /**
             * CSP directive that was violated
             */
            directive?: string;
            /**
             * Host name of HPKP, Expect-CT and Expect-Staple reports
             */
            origin?: string;
            /**
             * Name of the person who sent user feedback
             */
            name?: string;
            /**
             * Email of the person who sent user feedback
             */
            contact_email?: string;
            /**
             * Where user feedback came from, such as a widget
             */
            source?: string;
            /**
             * Whether the stacktrace has in-app frames, system frames or both
             */
            in_app_frame_mix?: string;
            /**
             * Whether a crash report was dropped because the issue already stores the most allowed
             */
            stripped_crash?: boolean;
            /**
             * SDK of the issue's first event
             */
            sdk?: {
                /**
                 * Name of the SDK, or unknown
                 */
                name: string;
                /**
                 * Name of the SDK, normalized for grouping
                 */
                name_normalized: string;
            };
            /**
             * Severity score of the issue's first event
             */
            severity?: number;
            /**
             * Why the severity score is what it is
             */
            severity_reason?: string;
            /**
             * Priority the issue was created with
             */
            initial_priority?: number;
        };
        /**
         * Number of comments on the issue
         */
        numComments: number;
        /**
         * User or team the issue is assigned to
         */
        assignedTo: {
            /**
             * Whether the actor is a user or a team
             */
            type: 'user' | 'team';
            /**
             * ID of the user or team
             */
            id: string;
            /**
             * Display name of the user, or slug of the team
             */
            name: string;
            /**
             * Email address of the user. Only set for users
             */
            email?: string;
        } | null;
        /**
         * Whether the requesting user bookmarked the issue
         */
        isBookmarked: boolean;
        /**
         * Whether the requesting user is subscribed to the issue
         */
        isSubscribed: boolean;
        /**
         * Why the requesting user is subscribed to the issue
         */
        subscriptionDetails: {
            /**
             * Whether the requesting user turned off notifications for the issue
             */
            disabled?: boolean;
            /**
             * Why the requesting user is subscribed: commented, assigned, bookmarked, changed_status, mentioned or unknown
             */
            reason?: string;
        } | null;
        /**
         * Whether the requesting user has seen the issue since it last occurred
         */
        hasSeen: boolean;
        /**
         * External issues linked to the issue
         */
        annotations: Array<{
            /**
             * Display name of the linked external issue
             */
            displayName: string;
            /**
             * URL of the linked external issue
             */
            url: string;
        }>;
    };
    count: number;
    lastTriggered: string;
    detector?: {
        [key: string]: unknown;
    };
};
type WorkflowNotebookContext = {
    widgets: Array<{
        [key: string]: unknown;
    }>;
    notebookId: string | null;
    revision: string | null;
    writerRunUuid: string | null;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type WorkflowPreviewConfigValidator = {
    frequency?: number;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type WorkflowPreviewDataConditionGroupValidator = {
    id?: number;
    /**
     * * `any`
     * * `any-short`
     * * `all`
     * * `none`
     */
    logic_type: 'any' | 'any-short' | 'all' | 'none';
    conditions?: Array<unknown>;
};
/**
 * Allows parameters to be defined in snake case, but passed as camel case.
 *
 * Errors are output in camel case.
 */
type WorkflowPreviewValidator = {
    project_ids: Array<number>;
    config: WorkflowPreviewConfigValidator;
    triggers: WorkflowPreviewDataConditionGroupValidator;
    action_filters: Array<WorkflowPreviewDataConditionGroupValidator>;
};
type WorkflowProjectScopeResponse = {
    projectIds: Array<string>;
    includesAllProjects: boolean;
};
type WorkflowRunCreate = {
    /**
     * * `duplicate_monitors`
     */
    strategy: 'duplicate_monitors';
};
type WorkflowStats = {
    /**
     * Metadata about the query
     */
    meta?: {
        /**
         * Dataset that was queried
         */
        dataset: string;
        /**
         * Start of the queried time range, in milliseconds since the Unix epoch
         */
        start: number;
        /**
         * End of the queried time range, in milliseconds since the Unix epoch
         */
        end: number;
        /**
         * Ingestion status for the data behind a response.
         */
        ingestion?: {
            /**
             * Ingestion status of the data: healthy, stalled, idle or unknown
             */
            status: string;
            /**
             * Measured ingestion delay in seconds
             */
            delaySeconds?: number;
            /**
             * Time through which the data is complete, as a Unix timestamp in milliseconds
             */
            completeThrough?: number;
        };
        /**
         * Whether this response reused rows from the incremental timeseries cache
         */
        isCached?: boolean;
    };
    /**
     * Series returned by the query, one per y-axis and group
     */
    timeSeries: Array<{
        /**
         * Buckets in the series, in time order
         */
        values: Array<{
            /**
             * Start of the bucket, in milliseconds since the Unix epoch
             */
            timestamp: number;
            /**
             * Value of the aggregate for this bucket, or null if there is no data
             */
            value: number | null;
            /**
             * Whether this bucket may hold incomplete data
             */
            incomplete: boolean;
            /**
             * Value of the aggregate for the same bucket in the comparison period
             */
            comparisonValue?: number | null;
            /**
             * Whether this value was filled in by a fill transformation
             */
            filled?: boolean;
            /**
             * Whether this value was produced by a smoothing transformation
             */
            smoothed?: boolean;
            /**
             * Whether the comparison value was filled in by a fill transformation
             */
            comparisonFilled?: boolean;
            /**
             * Whether the comparison value was produced by a smoothing transformation
             */
            comparisonSmoothed?: boolean;
            /**
             * Number of sampled rows that make up this bucket
             */
            sampleCount?: number;
            /**
             * Sampling rate of the data in this bucket, or null if the bucket has no data
             */
            sampleRate?: number | null;
            /**
             * Confidence in the extrapolated value: `low` or `high`
             */
            confidence?: 'low' | 'high' | null;
            /**
             * Why the bucket is incomplete: `NOT_ELAPSED`, `INGESTION_PENDING`, `OUTSIDE_RETENTION` or `EXCEEDS_QUERY_RANGE`
             */
            incompleteReason?: string;
        }>;
        /**
         * Aggregate this series plots, such as `count()`
         */
        yAxis: string;
        /**
         * Fields and values that identify this series when results are grouped
         */
        groupBy?: Array<{
            /**
             * Name of the field this series is grouped by
             */
            key: string;
            /**
             * Value of the grouped field for this series
             */
            value: string | number | null;
        }>;
        /**
         * Metadata about the series
         */
        meta: {
            /**
             * Position of this series among the top events series
             */
            order?: number;
            /**
             * Whether this series aggregates all events outside the top events
             */
            isOther?: boolean;
            /**
             * Unit of the values, such as `millisecond` or `byte`, or null if they have no unit
             */
            valueUnit: string | null;
            /**
             * Whether the query scanned the `full` data set or only a `partial` sample
             */
            dataScanned?: 'partial' | 'full';
            /**
             * Type of the values, such as `integer`, `duration` or `size`
             */
            valueType: string;
            /**
             * Width of each bucket, in milliseconds
             */
            interval: number;
        };
    }>;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type WriterRunWrite = {
    /**
     * The Explorer run state ID of the notebook writer.
     */
    seerRunStateId: number;
    /**
     * The Sentry user who started the writer, or null for a service account.
     */
    userId: number | null;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type CommentCreateValidatorWritable = {
    /**
     * Comment text, up to 10,000 characters.
     */
    body: string;
    /**
     * Mentioned actors, e.g. user:123 or team:456. Only recorded on creation.
     */
    mentions?: Array<string>;
    /**
     * Attach the comment to an active block in this investigation. Omit for an investigation-level comment.
     */
    blockId?: number;
};
/**
 * Camel-case API fields while preserving keys inside JSON objects.
 *
 * Unknown fields are rejected rather than silently dropped, so a typo'd field
 * name fails loudly instead of being ignored.
 */
type CommentUpdateValidatorWritable = {
    /**
     * Comment text, up to 10,000 characters.
     */
    body: string;
    /**
     * Mentioned actors, e.g. user:123 or team:456. Only recorded on creation.
     */
    mentions?: Array<string>;
};
type OrganizationMemberRequestWritable = {
    /**
     * The email address to send the invitation to.
     */
    email: string;
    /**
     * Deprecated, use `orgRole`. The organization-level role to assign.
     *
     * * `member` - Member
     * * `admin` - Admin
     * * `manager` - Manager
     * * `owner` - Owner
     *
     * @deprecated
     */
    role?: 'member' | 'admin' | 'manager' | 'owner';
    /**
     * The organization-level role of the new member. Roles include:
     *
     * * `billing` - Can manage payment and compliance details.
     * * `member` - Can view and act on events, as well as view most other data within the organization.
     * * `manager` - Has full management access to all teams and projects. Can also manage
     * the organization's membership.
     * * `owner` - Has unrestricted access to the organization, its data, and its
     * settings. Can add, modify, and delete projects and members, as well as
     * make billing and plan changes.
     * * `admin` - Can edit global integrations, manage projects, and add/remove teams.
     * They automatically assume the Team Admin role for teams they join.
     * Note: This role can no longer be assigned in Business and Enterprise plans. Use `TeamRoles` instead.
     *
     */
    orgRole?: 'billing' | 'member' | 'manager' | 'owner' | 'admin';
    /**
     * Deprecated, use `teamRoles`. Slugs of teams to add the member to.
     *
     * @deprecated
     */
    teams?: Array<string>;
    /**
     * The team and team-roles assigned to the member. Team roles can be either:
     * - `contributor` - Can view and act on issues. Depending on organization settings, they can also add team members.
     * - `admin` - Has full management access to their team's membership and projects.
     */
    teamRoles?: Array<TeamRoleAssignment>;
    /**
     * Whether or not to send an invite notification through email. Defaults to True.
     */
    sendInvite?: boolean;
    /**
     * Where the invitation was initiated.
     */
    referrer?: string | null;
    /**
     * Whether or not to re-invite a user who has already been invited to the organization. Defaults to True.
     */
    reinvite?: boolean;
    /**
     * Reissue the invite token, invalidating any previously sent invite link.
     */
    regenerate?: boolean;
};
type ListAuthV2CsrfData = {
    body?: never;
    path?: never;
    query?: never;
    url: '/auth-v2/csrf/';
};
type ListAuthV2CsrfResponses = {
    200: CsrfTokenResponse;
};
type UpdateAuthV2CsrfData = {
    body?: never;
    path?: never;
    query?: never;
    url: '/auth-v2/csrf/';
};
type UpdateAuthV2CsrfResponses = {
    200: CsrfTokenResponse;
};
type DeleteAuth2FaData = {
    body?: never;
    path?: never;
    query?: never;
    url: '/auth/2fa/';
};
type DeleteAuth2FaResponses = {
    /**
     * No response body
     */
    204: void;
};
type ListAuth2FaData = {
    body?: never;
    path?: never;
    query?: never;
    url: '/auth/2fa/';
};
type ListAuth2FaErrors = {
    /**
     * Not Found
     */
    404: unknown;
};
type ListAuth2FaResponses = {
    200: AuthMfaRequired;
};
type CreateAuth2FaData = {
    body: AuthTwoFactorRequest;
    path?: never;
    query?: never;
    url: '/auth/2fa/';
};
type CreateAuth2FaErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    403: AuthDetail;
    /**
     * Too Many Requests
     */
    429: unknown;
};
type CreateAuth2FaResponses = {
    200: AuthSuccess;
};
type CreateAuth2FaChallengeData = {
    body: AuthTwoFactorChallengeRequest;
    path?: never;
    query?: never;
    url: '/auth/2fa/challenge/';
};
type CreateAuth2FaChallengeErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Too Many Requests
     */
    429: unknown;
};
type CreateAuth2FaChallengeResponses = {
    200: AuthMfaChallenge;
};
type CreateAuthLoginData = {
    body: AuthLoginRequest;
    path?: never;
    query?: never;
    url: '/auth/login/';
};
type CreateAuthLoginResponses = {
    200: AuthSuccess;
    202: AuthMfaRequired;
};
type ListAuthOauthAuthorizeData = {
    body?: never;
    path?: never;
    query: {
        client_id: string;
        /**
         * * `code`
         * * `token`
         */
        response_type: 'code' | 'token';
        redirect_uri?: string;
        scope?: string;
        state?: string;
        code_challenge?: string;
        /**
         * Must be S256 when code_challenge is supplied.
         */
        code_challenge_method?: string;
    };
    url: '/auth/oauth/authorize/';
};
type ListAuthOauthAuthorizeResponses = {
    200: OAuthAuthorizeConsent;
};
type CreateAuthOauthAuthorizeData = {
    body: OAuthAuthorizeDecision;
    path?: never;
    query?: never;
    url: '/auth/oauth/authorize/';
};
type CreateAuthOauthAuthorizeResponses = {
    200: OAuthRedirect;
};
type ListAuthOauthAuthorizeContextData = {
    body?: never;
    path?: never;
    query: {
        client_id: string;
        /**
         * * `code`
         * * `token`
         */
        response_type: 'code' | 'token';
        redirect_uri?: string;
        scope?: string;
        state?: string;
        code_challenge?: string;
        /**
         * Must be S256 when code_challenge is supplied.
         */
        code_challenge_method?: string;
    };
    url: '/auth/oauth/authorize/context/';
};
type ListAuthOauthAuthorizeContextResponses = {
    200: OAuthRequestContext;
};
type ListAuthOauthDeviceData = {
    body?: never;
    path?: never;
    query: {
        user_code: string;
    };
    url: '/auth/oauth/device/';
};
type ListAuthOauthDeviceResponses = {
    200: OAuthDeviceConsent;
};
type CreateAuthOauthDeviceData = {
    body: OAuthDeviceDecision;
    path?: never;
    query?: never;
    url: '/auth/oauth/device/';
};
type CreateAuthOauthDeviceResponses = {
    200: OAuthDeviceComplete;
};
type ListAuthOauthDeviceContextData = {
    body?: never;
    path?: never;
    query?: {
        user_code?: string;
    };
    url: '/auth/oauth/device/context/';
};
type ListAuthOauthDeviceContextResponses = {
    200: OAuthDeviceContext;
};
type ListAuthOrganizationConfigData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/auth/organizations/{organization_id_or_slug}/config/';
};
type ListAuthOrganizationConfigResponses = {
    200: AuthOrganizationConfig;
};
type CreateAuthOrganizationDemoData = {
    body?: AuthDemoLoginRequest;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/auth/organizations/{organization_id_or_slug}/demo/';
};
type CreateAuthOrganizationDemoResponses = {
    200: AuthSuccess;
    202: AuthMfaRequired;
};
type CreateAuthRecoveryData = {
    body: AuthRecoveryRequest;
    path?: never;
    query?: never;
    url: '/auth/recovery/';
};
type CreateAuthRecoveryErrors = {
    /**
     * Too Many Requests
     */
    429: unknown;
};
type CreateAuthRecoveryResponses = {
    202: AuthRecoveryAccepted;
};
type ListAuthRecoveryConfirmData = {
    body?: never;
    path?: never;
    query: {
        user_id: number;
        token: string;
    };
    url: '/auth/recovery/confirm/';
};
type ListAuthRecoveryConfirmErrors = {
    /**
     * Too Many Requests
     */
    429: unknown;
};
type ListAuthRecoveryConfirmResponses = {
    200: AuthRecoveryTokenResponse;
};
type CreateAuthRecoveryConfirmData = {
    body: AuthRecoveryConfirmRequest;
    path?: never;
    query?: never;
    url: '/auth/recovery/confirm/';
};
type CreateAuthRecoveryConfirmErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Too Many Requests
     */
    429: unknown;
};
type CreateAuthRecoveryConfirmResponses = {
    /**
     * No response body
     */
    204: void;
};
type CreateAuthRegisterData = {
    body: RegistrationValidator;
    path?: never;
    query?: never;
    url: '/auth/register/';
};
type CreateAuthRegisterErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type CreateAuthRegisterResponses = {
    200: AuthSuccess;
};
type CreateInternalSeerMetricBreachData = {
    body: SyntheticMetricBreachRequest;
    path?: never;
    query?: never;
    url: '/internal/seer/metric-breaches/';
};
type CreateInternalSeerMetricBreachErrors = {
    400: SyntheticMetricBreachValidation;
    401: SyntheticMetricBreachUnauthorized;
    403: SyntheticMetricBreachForbidden;
    404: SyntheticMetricBreachNotFound;
    409: SyntheticMetricBreachConflict;
    429: SyntheticMetricBreachRateLimited;
    503: SyntheticMetricBreachFailure;
};
type CreateInternalSeerMetricBreachResponses = {
    201: SyntheticMetricBreach;
};
type DeleteOrganizationData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/';
};
type DeleteOrganizationResponses = {
    /**
     * No response body
     */
    204: void;
};
type CreateOrganizationAgentHandoffPromptData = {
    body?: AgentHandoffRequest;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/agent-handoff/prompts/';
};
type CreateOrganizationAgentHandoffPromptErrors = {
    /**
     * Forbidden
     */
    403: unknown;
};
type CreateOrganizationAgentHandoffPromptResponses = {
    201: AgentHandoff;
};
type CreateOrganizationAgentApproveData = {
    body: AgentApprovalRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/agent/approve/';
};
type CreateOrganizationAgentApproveErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationAgentApproveResponses = {
    200: AgentApprovalResponse;
};
type CreateOrganizationAgentTokenData = {
    body: AgentTokenRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/agent/token/';
};
type CreateOrganizationAgentTokenErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationAgentTokenResponses = {
    200: AgentTokenResponse;
};
type ListOrganizationAlertRuleDetectorData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/alert-rule-detector/';
};
type ListOrganizationAlertRuleDetectorErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationAlertRuleDetectorResponses = {
    200: AlertRuleDetector;
};
type ListOrganizationAlertRuleWorkflowData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/alert-rule-workflow/';
};
type ListOrganizationAlertRuleWorkflowErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationAlertRuleWorkflowResponses = {
    200: AlertRuleWorkflow;
};
type ListOrganizationClassifiersData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * Filter classifiers with search syntax. Supported keys are `name`, `attribute`, `status` and `dataset`. Free text matches the name or result attribute. For example, `status:enabled frustration`.
         */
        query?: string;
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
    };
    url: '/organizations/{organization_id_or_slug}/classifiers/';
};
type ListOrganizationClassifiersErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationClassifiersResponses = {
    200: ListTelemetryClassifiersResponse;
};
type CreateOrganizationClassifierData = {
    body: TelemetryClassifierRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/classifiers/';
};
type CreateOrganizationClassifierErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationClassifierResponses = {
    201: CreateTelemetryClassifierResponse;
};
type DeleteOrganizationClassifierData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the telemetry classifier.
         */
        classifier_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/classifiers/{classifier_id}/';
};
type DeleteOrganizationClassifierErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteOrganizationClassifierResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetOrganizationClassifierData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the telemetry classifier.
         */
        classifier_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/classifiers/{classifier_id}/';
};
type GetOrganizationClassifierErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationClassifierResponses = {
    200: TelemetryClassifierDetailsResponse;
};
type UpdateOrganizationClassifierData = {
    body: TelemetryClassifierUpdateRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the telemetry classifier.
         */
        classifier_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/classifiers/{classifier_id}/';
};
type UpdateOrganizationClassifierErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationClassifierResponses = {
    200: UpdateTelemetryClassifierResponse;
};
type ListOrganizationClassifiersPrebuiltData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * Only return prebuilt classifiers for this dataset.
         */
        dataset?: 'conversation' | 'trace_spans';
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
    };
    url: '/organizations/{organization_id_or_slug}/classifiers/prebuilt/';
};
type ListOrganizationClassifiersPrebuiltErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationClassifiersPrebuiltResponses = {
    200: ListPrebuiltTelemetryClassifiersResponse;
};
type ListRepoCodeMappingPrefixesData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
    };
    query: {
        /**
         * The numeric ID of the repository.
         */
        repositoryId: number;
    };
    url: '/organizations/{organization_id_or_slug}/code-mapping-prefixes/repo/';
};
type ListRepoCodeMappingPrefixesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListRepoCodeMappingPrefixesResponses = {
    200: RepoPrefixesResponse;
};
type FavoriteOrganizationDashboardData = {
    body: DashboardFavoriteRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the dashboard you'd like to retrieve.
         */
        dashboard_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/dashboards/{dashboard_id}/favorite/';
};
type FavoriteOrganizationDashboardErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type FavoriteOrganizationDashboardResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetOrganizationDashboardRevisionData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the dashboard you'd like to retrieve.
         */
        dashboard_id: number;
        /**
         * The ID of the dashboard revision, from the dashboard's revision list.
         */
        revision_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/dashboards/{dashboard_id}/revisions/{revision_id}/';
};
type GetOrganizationDashboardRevisionErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Unprocessable Entity
     */
    422: unknown;
};
type GetOrganizationDashboardRevisionResponses = {
    200: DashboardDetailsModel;
};
type VisitOrganizationDashboardData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the dashboard you'd like to retrieve.
         */
        dashboard_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/dashboards/{dashboard_id}/visit/';
};
type VisitOrganizationDashboardErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type VisitOrganizationDashboardResponses = {
    /**
     * No Content
     */
    204: void;
};
type ReorderOrganizationStarredDashboardsData = {
    body: DashboardStarredOrder;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/dashboards/starred/order/';
};
type ReorderOrganizationStarredDashboardsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ReorderOrganizationStarredDashboardsResponses = {
    /**
     * No Content
     */
    204: void;
};
type ValidateOrganizationDashboardWidgetData = {
    body?: DashboardWidget;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
    };
    url: '/organizations/{organization_id_or_slug}/dashboards/widgets/';
};
type ValidateOrganizationDashboardWidgetErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ValidateOrganizationDashboardWidgetResponses = {
    200: DashboardWidgetValidationResponse;
};
type ListOrganizationDataConditionsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query: {
        /**
         * The condition group to return: detector triggers, workflow triggers, or action filters.
         */
        group: 'action_filter' | 'detector_trigger' | 'workflow_trigger';
    };
    url: '/organizations/{organization_id_or_slug}/data-conditions/';
};
type ListOrganizationDataConditionsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationDataConditionsResponses = {
    200: ListDataConditionHandlerResponse;
};
type GetOrganizationDataExportData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the data export.
         */
        data_export_id: number;
    };
    query?: {
        /**
         * If present and the export file is ready, the response is the exported file instead of JSON metadata. Any value (including empty) triggers the download.
         */
        download?: string;
    };
    url: '/organizations/{organization_id_or_slug}/data-export/{data_export_id}/';
};
type GetOrganizationDataExportErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationDataExportResponses = {
    200: ExportedDataResponse;
};
type ListOrganizationDetectorTypesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/detector-types/';
};
type ListOrganizationDetectorTypesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationDetectorTypesResponses = {
    201: ListDetectorTypes;
};
type ListOrganizationDetectorAnomalyDataData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the monitor you'd like to query.
         */
        detector_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/detectors/{detector_id}/anomaly-data/';
};
type ListOrganizationDetectorAnomalyDataErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationDetectorAnomalyDataResponses = {
    200: AnomalyThresholdDataResponse;
};
type ListOrganizationDetectorsCountData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * Filter by monitor type(s). Can be specified multiple times.
         */
        type?: Array<string>;
    };
    url: '/organizations/{organization_id_or_slug}/detectors/count/';
};
type ListOrganizationDetectorsCountErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
};
type ListOrganizationDetectorsCountResponses = {
    200: DetectorCountResponse;
};
type DeleteOrganizationDiscoverHomepageQueryData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/discover/homepage/';
};
type DeleteOrganizationDiscoverHomepageQueryErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteOrganizationDiscoverHomepageQueryResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetOrganizationDiscoverHomepageQueryData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/discover/homepage/';
};
type GetOrganizationDiscoverHomepageQueryErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationDiscoverHomepageQueryResponses = {
    200: DiscoverSavedQueryModel;
    /**
     * No Content
     */
    204: void;
};
type UpdateOrganizationDiscoverHomepageQueryData = {
    body?: DiscoverHomepageQuery;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/discover/homepage/';
};
type UpdateOrganizationDiscoverHomepageQueryErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationDiscoverHomepageQueryResponses = {
    200: DiscoverSavedQueryModel;
    201: DiscoverSavedQueryModel;
};
type VisitOrganizationDiscoverSavedQueryData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the Discover query you'd like to retrieve.
         */
        query_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/discover/saved/{query_id}/visit/';
};
type VisitOrganizationDiscoverSavedQueryErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type VisitOrganizationDiscoverSavedQueryResponses = {
    /**
     * No Content
     */
    204: void;
};
type OrganizationsEventsFacetsRetrieveData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The dataset to read facets from. Defaults to discover.
         */
        dataset?: string;
        /**
         * A search query that filters the events the facets are counted from.
         */
        query?: string;
        /**
         * Any non-empty value returns every facet in one response instead of a page.
         */
        includeAll?: string;
    };
    url: '/organizations/{organization_id_or_slug}/events-facets/';
};
type OrganizationsEventsFacetsRetrieveErrors = {
    /**
     * Not Found
     */
    404: unknown;
};
type OrganizationsEventsFacetsRetrieveResponses = {
    200: OrganizationEventsFacetsResponse;
};
type OrganizationsEventsMetaRetrieveData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/events-meta/';
};
type OrganizationsEventsMetaRetrieveResponses = {
    200: OrganizationEventsMetaResponse;
};
type OrganizationsEventsStatsRetrieveData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/events-stats/';
};
type OrganizationsEventsStatsRetrieveErrors = {
    /**
     * Bad Request
     */
    400: unknown;
};
type OrganizationsEventsStatsRetrieveResponses = {
    200: OrganizationEventsStatsResponse;
};
type GetOrganizationEventData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the event. It is a 32-character hexadecimal string as reported by the client.
         */
        event_id: string;
    };
    query?: {
        /**
         * Annotate each span with its average value of these columns over the last 24 hours, under `span.averageResults`.
         */
        averageColumn?: Array<'span.duration' | 'span.self_time'>;
        /**
         * Internal referrer identifier used for query tracing. Most clients can omit this.
         */
        referrer?: string;
    };
    url: '/organizations/{organization_id_or_slug}/events/{project_id_or_slug}:{event_id}/';
};
type GetOrganizationEventErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationEventResponses = {
    200: OrganizationEventDetailsResponse;
};
type ListOrganizationExploreAllQueriesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * Limit the number of rows to return in the result. Default and maximum allowed is 100.
         */
        per_page?: number;
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
        /**
         * The name of the Explore query you'd like to filter by.
         */
        query?: string;
        /**
         * The property to sort results by. Repeat the parameter to sort by more than one. If not specified, the results are sorted by query name.
         *
         * Available fields are:
         * - `name`
         * - `dateAdded`
         * - `dateUpdated`
         * - `mostPopular`
         * - `recentlyViewed`
         * - `myqueries`
         * - `mostStarred`
         * - `starred`
         *
         * Prefix `name`, `dateAdded`, `dateUpdated`, `mostPopular` or `recentlyViewed` with `-` to reverse the order.
         *
         */
        sortBy?: Array<string>;
    };
    url: '/organizations/{organization_id_or_slug}/explore/all-queries/';
};
type ListOrganizationExploreAllQueriesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationExploreAllQueriesResponses = {
    200: SavedQueryListResponse;
};
type UpdateOrganizationExploreAllQueriesStarredOrderData = {
    body: SavedQueryStarredOrder;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/explore/all-queries/starred/order/';
};
type UpdateOrganizationExploreAllQueriesStarredOrderErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationExploreAllQueriesStarredOrderResponses = {
    /**
     * No Content
     */
    204: void;
};
type OrganizationsExploreFormulasDestroyData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
        id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/explore/formulas/{id}/';
};
type OrganizationsExploreFormulasDestroyResponses = {
    /**
     * No response body
     */
    204: void;
};
type DeleteOrganizationExploreSavedData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the Explore query you'd like to retrieve.
         */
        id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/explore/saved/{id}/';
};
type DeleteOrganizationExploreSavedErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteOrganizationExploreSavedResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetOrganizationExploreSavedData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the Explore query you'd like to retrieve.
         */
        id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/explore/saved/{id}/';
};
type GetOrganizationExploreSavedErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationExploreSavedResponses = {
    200: ExploreSavedQueryModel;
};
type UpdateOrganizationExploreSavedData = {
    body: ExploreSavedQuery;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the Explore query you'd like to retrieve.
         */
        id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/explore/saved/{id}/';
};
type UpdateOrganizationExploreSavedErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationExploreSavedResponses = {
    200: ExploreSavedQueryModel;
};
type CreateOrganizationExploreSavedVisitData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the Explore query you'd like to retrieve.
         */
        id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/explore/saved/{id}/visit/';
};
type CreateOrganizationExploreSavedVisitErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationExploreSavedVisitResponses = {
    /**
     * No Content
     */
    204: void;
};
type ListOrganizationIncidentGroupopenperiodData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/incident-groupopenperiod/';
};
type ListOrganizationIncidentGroupopenperiodErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationIncidentGroupopenperiodResponses = {
    200: IncidentGroupOpenPeriod;
};
type ListOrganizationIntegrationServerlessFunctionsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the organization's integration.
         */
        integration_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/integrations/{integration_id}/serverless-functions/';
};
type ListOrganizationIntegrationServerlessFunctionsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationIntegrationServerlessFunctionsResponses = {
    200: ListServerlessFunctions;
};
type CreateOrganizationIntegrationServerlessFunctionData = {
    body: ServerlessAction;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the organization's integration.
         */
        integration_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/integrations/{integration_id}/serverless-functions/';
};
type CreateOrganizationIntegrationServerlessFunctionErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationIntegrationServerlessFunctionResponses = {
    200: ServerlessFunction;
};
type OrganizationsInvestigationWorkflowsRunsCreateData = {
    body: StartWorkflowRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/investigation-workflows/runs/';
};
type OrganizationsInvestigationWorkflowsRunsCreateErrors = {
    /**
     * Bad Request
     */
    400: unknown;
};
type OrganizationsInvestigationWorkflowsRunsCreateResponses = {
    200: {
        [key: string]: unknown;
    };
};
type OrganizationsInvestigationWorkflowsRunsRetrieveData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The UUID returned when the workflow started.
         */
        run_id: string;
    };
    query?: {
        /**
         * Set to 1 to include public node activity.
         */
        activity?: string;
    };
    url: '/organizations/{organization_id_or_slug}/investigation-workflows/runs/{run_id}/';
};
type OrganizationsInvestigationWorkflowsRunsRetrieveResponses = {
    200: {
        [key: string]: unknown;
    };
};
type OrganizationsInvestigationWorkflowsRunsCommandsCreateData = {
    body: WorkflowCommandRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The UUID returned when the workflow started.
         */
        run_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/investigation-workflows/runs/{run_id}/commands/';
};
type OrganizationsInvestigationWorkflowsRunsCommandsCreateErrors = {
    /**
     * Conflict
     */
    409: unknown;
};
type OrganizationsInvestigationWorkflowsRunsCommandsCreateResponses = {
    200: {
        [key: string]: unknown;
    };
};
type CreateOrganizationInvestigationData = {
    body: InvestigationStartValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * Use the durable workflow. A manual source requires a non-blank prompt.
         */
        version?: '2';
    };
    url: '/organizations/{organization_id_or_slug}/investigations/';
};
type CreateOrganizationInvestigationErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationInvestigationResponses = {
    200: InvestigationDetailsResponse;
    201: InvestigationDetailsResponse;
};
type ListOrganizationInvestigationOrchestrationData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/investigations/{notebook_id}/orchestration/';
};
type ListOrganizationInvestigationOrchestrationErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationInvestigationOrchestrationResponses = {
    200: RetrieveInvestigationOrchestrationResponse;
};
type CreateOrganizationInvestigationOrchestrationCommandData = {
    body: InvestigationOrchestrationCommandValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/investigations/{notebook_id}/orchestration/commands/';
};
type CreateOrganizationInvestigationOrchestrationCommandErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type CreateOrganizationInvestigationOrchestrationCommandResponses = {
    200: InvestigationCommandResponse;
};
type CreateOrganizationInvestigationsCandidateData = {
    body: InvestigationCandidatesValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/investigations/candidates/';
};
type CreateOrganizationInvestigationsCandidateErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationInvestigationsCandidateResponses = {
    200: InvestigationCandidatesResponse;
};
type ListOrganizationInviteRequestsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
    };
    url: '/organizations/{organization_id_or_slug}/invite-requests/';
};
type ListOrganizationInviteRequestsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationInviteRequestsResponses = {
    200: ListInviteRequests;
};
type CreateOrganizationInviteRequestData = {
    body: OrganizationMemberRequestWritable;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/invite-requests/';
};
type CreateOrganizationInviteRequestErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationInviteRequestResponses = {
    201: InviteRequest;
};
type ListOrganizationIssuesMetricsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * The category of issues to count. `issue` counts every issue except user feedback, `feedback` counts only user feedback.
         */
        category?: 'feedback' | 'issue';
        /**
         * The size of each time bucket in milliseconds. Must be at least `1000`, and the queried period may contain at most 200 buckets. Defaults to one hour.
         */
        interval?: number;
    };
    url: '/organizations/{organization_id_or_slug}/issues-metrics/';
};
type ListOrganizationIssuesMetricsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationIssuesMetricsResponses = {
    200: OrganizationIssueMetricsResponse;
};
type ListOrganizationIssuesTimeseriesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * The category of issues to count. `issue` counts every issue except user feedback, `feedback` counts only user feedback.
         */
        category?: 'feedback' | 'issue';
        /**
         * The size of each time bucket, given in the same format as `statsPeriod` (for example, `1h`). The queried period may contain at most 10,000 buckets. Defaults to `1h`.
         */
        interval?: string;
        /**
         * The series to return. Defaults to `count(new_issues)`.
         * - `count(new_issues)` - Number of issues first seen in each bucket.
         * - `count(resolved_issues)` - Number of currently resolved issues, by the time they were resolved.
         *
         */
        yAxis?: Array<'count(new_issues)' | 'count(resolved_issues)'>;
        /**
         * Split each series by this field. Only `release` (the issue's first release) is supported. When set, every axis is bucketed by the issue's first seen time.
         */
        groupBy?: Array<'release'>;
    };
    url: '/organizations/{organization_id_or_slug}/issues-timeseries/';
};
type ListOrganizationIssuesTimeseriesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationIssuesTimeseriesResponses = {
    200: OrganizationIssueTimeSeries;
};
type DeleteOrganizationKeyTransactionData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query: {
        /**
         * The ID or slug of the project the transaction belongs to. Exactly one project is required.
         */
        project: string;
    };
    url: '/organizations/{organization_id_or_slug}/key-transactions/';
};
type DeleteOrganizationKeyTransactionErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteOrganizationKeyTransactionResponses = {
    /**
     * No Content
     */
    204: void;
};
type ListOrganizationKeyTransactionTeamsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query: {
        /**
         * The ID or slug of the project the transaction belongs to. Exactly one project is required.
         */
        project: string;
        /**
         * The name of the transaction.
         */
        transaction: string;
    };
    url: '/organizations/{organization_id_or_slug}/key-transactions/';
};
type ListOrganizationKeyTransactionTeamsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationKeyTransactionTeamsResponses = {
    200: KeyTransactionTeamsResponse;
};
type CreateOrganizationKeyTransactionData = {
    body: TeamKeyTransaction;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query: {
        /**
         * The ID or slug of the project the transaction belongs to. Exactly one project is required.
         */
        project: string;
    };
    url: '/organizations/{organization_id_or_slug}/key-transactions/';
};
type CreateOrganizationKeyTransactionErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type CreateOrganizationKeyTransactionResponses = {
    /**
     * Created
     */
    201: unknown;
    /**
     * No Content
     */
    204: void;
};
type ListOrganizationTeamKeyTransactionsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query: {
        /**
         * The IDs of the teams to return key transactions for. Pass `myteams` to include every team the requesting user is a member of.
         */
        team: Array<string>;
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
    };
    url: '/organizations/{organization_id_or_slug}/key-transactions-list/';
};
type ListOrganizationTeamKeyTransactionsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationTeamKeyTransactionsResponses = {
    200: TeamKeyTransactionsResponse;
};
type GetOrganizationMetricsCompatibilityData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * The maximum number of project IDs to return. Defaults to 50.
         */
        per_page?: number;
    };
    url: '/organizations/{organization_id_or_slug}/metrics-compatibility/';
};
type GetOrganizationMetricsCompatibilityErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationMetricsCompatibilityResponses = {
    200: OrganizationMetricsCompatibilityResponse;
};
type GetOrganizationMetricsCompatibilitySumsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
    };
    url: '/organizations/{organization_id_or_slug}/metrics-compatibility-sums/';
};
type GetOrganizationMetricsCompatibilitySumsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationMetricsCompatibilitySumsResponses = {
    200: OrganizationMetricsCompatibilitySumsResponse;
};
type UpdateOrganizationMonitorsData = {
    body: MonitorBulkEditValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/monitors/';
};
type UpdateOrganizationMonitorsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationMonitorsResponses = {
    200: MonitorBulkEditResponse;
};
type GetOrganizationMonitorCountData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
    };
    url: '/organizations/{organization_id_or_slug}/monitors-count/';
};
type GetOrganizationMonitorCountErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationMonitorCountResponses = {
    200: OrganizationMonitorCountResponse;
};
type DeleteOrganizationMonitorEnvironmentData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the monitor.
         */
        monitor_id_or_slug: string;
        /**
         * The name of environment for the monitor environment.
         */
        environment: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/monitors/{monitor_id_or_slug}/environments/{environment}/';
};
type DeleteOrganizationMonitorEnvironmentErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteOrganizationMonitorEnvironmentResponses = {
    /**
     * Accepted
     */
    202: unknown;
};
type UpdateOrganizationMonitorEnvironmentData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the monitor.
         */
        monitor_id_or_slug: string;
        /**
         * The name of environment for the monitor environment.
         */
        environment: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/monitors/{monitor_id_or_slug}/environments/{environment}/';
};
type UpdateOrganizationMonitorEnvironmentErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationMonitorEnvironmentResponses = {
    200: Monitor;
};
type ListOrganizationNotebooksData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * Return investigations with this status. Defaults to active.
         */
        status?: 'active' | 'archived';
        /**
         * Case-insensitive substring to match against investigation titles.
         */
        query?: string;
        /**
         * Return investigations started this way: me (created by the requesting user), user (created by any user), or automation (started by a Seer automation run).
         */
        trigger?: 'automation' | 'me' | 'user';
        /**
         * Return investigations started by an automation with this strategy, for example breached_metric_investigation. Can't be combined with trigger=me or trigger=user.
         */
        strategy?: string;
        /**
         * Return investigations whose agentic run has one of these statuses. Repeat to match several. Investigations without a run never match.
         */
        runStatus?: Array<'awaiting_input' | 'cancelled' | 'completed' | 'failed' | 'pending' | 'processing'>;
        /**
         * Newest first by last update or by creation. Defaults to dateUpdated.
         */
        sort?: 'dateCreated' | 'dateUpdated';
        /**
         * Pagination cursor from the previous response's Link header.
         */
        cursor?: string;
        /**
         * Maximum results per page, up to 100. Defaults to 100.
         */
        per_page?: number;
    };
    url: '/organizations/{organization_id_or_slug}/notebooks/';
};
type ListOrganizationNotebooksErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationNotebooksResponses = {
    200: ListanOrganizationsInvestigationsResponse;
};
type DeleteOrganizationNotebookData = {
    body: NotebookDeleteValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/';
};
type DeleteOrganizationNotebookErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type DeleteOrganizationNotebookResponses = {
    /**
     * No Content
     */
    204: void;
};
type UpdateOrganizationNotebookData = {
    body: NotebookUpdateValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/';
};
type UpdateOrganizationNotebookErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type UpdateOrganizationNotebookResponses = {
    200: InvestigationDetailsResponse;
};
type CreateOrganizationNotebookActionRequestApplyData = {
    body?: ActionRequestApplyValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of an action request in this investigation.
         */
        action_request_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/action-requests/{action_request_id}/apply/';
};
type CreateOrganizationNotebookActionRequestApplyErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type CreateOrganizationNotebookActionRequestApplyResponses = {
    200: InvestigationActionRequestApplyResponse;
};
type CreateOrganizationNotebookActionRequestRecheckData = {
    body?: ActionRequestRecheckValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of an action request in this investigation.
         */
        action_request_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/action-requests/{action_request_id}/recheck/';
};
type CreateOrganizationNotebookActionRequestRecheckErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type CreateOrganizationNotebookActionRequestRecheckResponses = {
    200: InvestigationActionRequestRecheckResponse;
};
type CreateOrganizationNotebookActionRequestRetryFollowUpData = {
    body?: ActionRequestRetryFollowUpValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of an action request in this investigation.
         */
        action_request_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/action-requests/{action_request_id}/retry-follow-up/';
};
type CreateOrganizationNotebookActionRequestRetryFollowUpErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type CreateOrganizationNotebookActionRequestRetryFollowUpResponses = {
    200: InvestigationActionRequestRetryFollowUpResponse;
};
type CreateOrganizationNotebookBlockExecutionData = {
    body: BlockExecutionStartValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of an active block in this investigation.
         */
        block_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/blocks/{block_id}/executions/';
};
type CreateOrganizationNotebookBlockExecutionErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type CreateOrganizationNotebookBlockExecutionResponses = {
    202: InvestigationExecutionResponse;
};
type DeleteOrganizationNotebookBlockExecutionData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of an active block in this investigation.
         */
        block_id: string;
        /**
         * The ID of an execution belonging to this block.
         */
        execution_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/blocks/{block_id}/executions/{execution_id}/';
};
type DeleteOrganizationNotebookBlockExecutionErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type DeleteOrganizationNotebookBlockExecutionResponses = {
    /**
     * Accepted
     */
    202: unknown;
    /**
     * No Content
     */
    204: void;
};
type GetOrganizationNotebookBlockExecutionData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of an active block in this investigation.
         */
        block_id: string;
        /**
         * The ID of an execution belonging to this block.
         */
        execution_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/blocks/{block_id}/executions/{execution_id}/';
};
type GetOrganizationNotebookBlockExecutionErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationNotebookBlockExecutionResponses = {
    200: RetrieveanInvestigationBlockExecutionResponse;
};
type UpdateOrganizationNotebookBlockExecutionData = {
    body: BlockExecutionResumeValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of an active block in this investigation.
         */
        block_id: string;
        /**
         * The ID of an execution belonging to this block.
         */
        execution_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/blocks/{block_id}/executions/{execution_id}/';
};
type UpdateOrganizationNotebookBlockExecutionErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
    /**
     * Unable to resume the agent run.
     */
    502: unknown;
};
type UpdateOrganizationNotebookBlockExecutionResponses = {
    /**
     * Accepted
     */
    202: unknown;
};
type ListOrganizationNotebookCommentCountsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/comment-counts/';
};
type ListOrganizationNotebookCommentCountsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationNotebookCommentCountsResponses = {
    200: InvestigationCommentCountsResponse;
};
type ListOrganizationNotebookCommentsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: {
        /**
         * Only return comments attached to this block. Omit to return all investigation comments.
         */
        blockId?: number;
        /**
         * Pagination cursor from the previous response's Link header.
         */
        cursor?: string;
        /**
         * Maximum results per page, up to 100. Defaults to 100.
         */
        per_page?: number;
    };
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/comments/';
};
type ListOrganizationNotebookCommentsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationNotebookCommentsResponses = {
    200: ListInvestigationCommentsResponse;
};
type CreateOrganizationNotebookCommentData = {
    body: CommentCreateValidatorWritable;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/comments/';
};
type CreateOrganizationNotebookCommentErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationNotebookCommentResponses = {
    201: InvestigationCommentResponse;
};
type DeleteOrganizationNotebookCommentData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of a comment in this investigation.
         */
        comment_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/comments/{comment_id}/';
};
type DeleteOrganizationNotebookCommentErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteOrganizationNotebookCommentResponses = {
    /**
     * No Content
     */
    204: void;
};
type UpdateOrganizationNotebookCommentData = {
    body: CommentUpdateValidatorWritable;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
        /**
         * The ID of a comment in this investigation.
         */
        comment_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/comments/{comment_id}/';
};
type UpdateOrganizationNotebookCommentErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationNotebookCommentResponses = {
    200: InvestigationCommentResponse;
};
type CreateOrganizationNotebookDuplicateData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/duplicate/';
};
type CreateOrganizationNotebookDuplicateErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationNotebookDuplicateResponses = {
    201: InvestigationDetailsResponse;
};
type UpdateOrganizationNotebookFavoriteData = {
    body: FavoriteUpdateValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/favorite/';
};
type UpdateOrganizationNotebookFavoriteErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationNotebookFavoriteResponses = {
    /**
     * No Content
     */
    204: void;
};
type UpdateOrganizationNotebookPresenceData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of an investigation in this organization.
         */
        notebook_id: string;
    };
    query?: {
        /**
         * Maximum other viewers to return, from 1 to 50. Defaults to 20.
         */
        limit?: number;
    };
    url: '/organizations/{organization_id_or_slug}/notebooks/{notebook_id}/presence/';
};
type UpdateOrganizationNotebookPresenceErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationNotebookPresenceResponses = {
    200: InvestigationPresenceResponse;
};
type GetWorkflowNotebookContextData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * UUID of the parent workflow execution in Seer.
         */
        workflow_run_id: string;
    };
    query?: {
        /**
         * Set to 1 to check the proposed destination without creating a binding.
         */
        preflight?: number;
        /**
         * Existing destination for a preflight.
         */
        notebookId?: number;
        /**
         * Evidence project for a preflight. Repeat for multiple projects.
         */
        projectId?: Array<number>;
    };
    url: '/organizations/{organization_id_or_slug}/notebooks/workflow-runs/{workflow_run_id}/';
};
type GetWorkflowNotebookContextResponses = {
    200: WorkflowNotebookContext;
};
type SummarizeWorkflowNotebookBlockData = {
    body: SummaryWrite;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * UUID of the parent workflow execution in Seer.
         */
        workflow_run_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/workflow-runs/{workflow_run_id}/';
};
type SummarizeWorkflowNotebookBlockResponses = {
    200: SavedWorkflowNotebookSummary;
};
type OpenWorkflowNotebookData = {
    body: OpenWorkflowNotebook;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * UUID of the parent workflow execution in Seer.
         */
        workflow_run_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/workflow-runs/{workflow_run_id}/';
};
type OpenWorkflowNotebookResponses = {
    200: OpenedWorkflowNotebook;
};
type FinalizeWorkflowNotebookData = {
    body: FinalizerWrite;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * UUID of the parent workflow execution in Seer.
         */
        workflow_run_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/workflow-runs/{workflow_run_id}/';
};
type FinalizeWorkflowNotebookResponses = {
    /**
     * No response body
     */
    204: void;
};
type RegisterWorkflowNotebookWriterData = {
    body: WriterRunWrite;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * UUID of the parent workflow execution in Seer.
         */
        workflow_run_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/notebooks/workflow-runs/{workflow_run_id}/writer/';
};
type RegisterWorkflowNotebookWriterResponses = {
    200: RegisteredNotebookWriter;
};
type OrganizationsOnboardingAgentRunsCreateData = {
    body: AgenticOnboardingRunRequest;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/onboarding/agent/runs/';
};
type OrganizationsOnboardingAgentRunsCreateErrors = {
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type OrganizationsOnboardingAgentRunsCreateResponses = {
    201: AgenticOnboardingRun;
};
type OrganizationsOnboardingAgentRunsDestroyData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
        run_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/onboarding/agent/runs/{run_id}/';
};
type OrganizationsOnboardingAgentRunsDestroyErrors = {
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
};
type OrganizationsOnboardingAgentRunsDestroyResponses = {
    200: AgenticOnboardingRun;
};
type OrganizationsOnboardingAgentRunsRetrieveData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
        run_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/onboarding/agent/runs/{run_id}/';
};
type OrganizationsOnboardingAgentRunsRetrieveErrors = {
    /**
     * Not Found
     */
    404: unknown;
};
type OrganizationsOnboardingAgentRunsRetrieveResponses = {
    200: AgenticOnboardingRun;
};
type OrganizationsOnboardingAgentStatusCreateData = {
    body: AgenticOnboardingStatusRequest;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/onboarding/agent/status/';
};
type OrganizationsOnboardingAgentStatusCreateErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Conflict
     */
    409: unknown;
    /**
     * Gone
     */
    410: unknown;
};
type OrganizationsOnboardingAgentStatusCreateResponses = {
    200: AgenticOnboardingRun;
};
type ListOrganizationProcessingErrorsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/processing-errors/';
};
type ListOrganizationProcessingErrorsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationProcessingErrorsResponses = {
    200: CheckinProcessingError;
};
type ListOrganizationProfilingChunkAttachmentsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query: {
        /**
         * The ID or slug of the project to fetch chunks for. Exactly one project must be specified.
         */
        project: string;
        /**
         * The continuous-profiler ID to fetch chunks for.
         */
        profiler_id: string;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * A specific chunk ID to fetch attachments for. When omitted, attachments for every chunk in the given time range are returned.
         */
        chunk_id?: string;
    };
    url: '/organizations/{organization_id_or_slug}/profiling/chunk-attachments/';
};
type ListOrganizationProfilingChunkAttachmentsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationProfilingChunkAttachmentsResponses = {
    200: OrganizationProfilingChunkAttachmentsResponse;
};
type ListOrganizationPromptsActivityData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query: {
        /**
         * One or more feature prompt names to look up.
         */
        feature: Array<string>;
        /**
         * The project the prompt is scoped to, when the feature requires it.
         */
        project_id?: string;
    };
    url: '/organizations/{organization_id_or_slug}/prompts-activity/';
};
type ListOrganizationPromptsActivityErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationPromptsActivityResponses = {
    200: PromptsActivityResponse;
};
type UpdateOrganizationPromptsActivityData = {
    body: PromptsActivity;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/prompts-activity/';
};
type UpdateOrganizationPromptsActivityErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationPromptsActivityResponses = {
    /**
     * No Content
     */
    201: unknown;
};
type CreateOrganizationReleaseAssembleData = {
    body: OrganizationReleaseAssemble;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The version identifier of the release
         */
        version: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/releases/{version}/assemble/';
};
type CreateOrganizationReleaseAssembleErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationReleaseAssembleResponses = {
    200: ReleaseAssembleResponse;
};
type ListOrganizationReleasesStatsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * Case-insensitive substring match against the release version.
         */
        query?: string;
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
    };
    url: '/organizations/{organization_id_or_slug}/releases/stats/';
};
type ListOrganizationReleasesStatsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationReleasesStatsResponses = {
    200: OrganizationReleaseTimeseriesResponse;
};
type ListOrganizationReplayEventsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * Filters results by using [query syntax](/product/sentry-basics/search/).
         *
         * Example: `query=(transaction:foo AND release:abc) OR (transaction:[bar,baz] AND release:def)`
         *
         */
        query?: string;
        /**
         * What to order the results of the query by. Must be something in the `field` list, excluding equations.
         */
        sort?: string;
        /**
         * Limit the number of rows to return in the result. Default and maximum allowed is 100.
         */
        per_page?: number;
        /**
         * The dataset to query. Defaults to `discover`. Use `errors` for errors only, or `issuePlatform` for other issue types, such as rage clicks.
         */
        dataset?: string;
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
    };
    url: '/organizations/{organization_id_or_slug}/replays-events-meta/';
};
type ListOrganizationReplayEventsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationReplayEventsResponses = {
    200: ReplayEventsMetaResponse;
};
type ListOrganizationSamplingEffectiveSampleRateData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/sampling/effective-sample-rate/';
};
type ListOrganizationSamplingEffectiveSampleRateErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationSamplingEffectiveSampleRateResponses = {
    200: OrganizationSamplingEffectiveSampleRateResponse;
};
type ReplaceOrganizationScimV2UserData = {
    body: ScimMemberReplace;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the member to update.
         */
        member_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/scim/v2/Users/{member_id}';
};
type ReplaceOrganizationScimV2UserErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ReplaceOrganizationScimV2UserResponses = {
    201: OrganizationMemberScim;
};
type ListOrganizationNavLinksData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * Only list pages under this top-level section, such as `explore`, `issues` or `settings`. Lists every page when no section matches.
         */
        section?: string;
        /**
         * Include create forms and detail tabs reached from a navigation page. Defaults to true when `section` is set, false otherwise.
         */
        includeSubPages?: boolean;
    };
    url: '/organizations/{organization_id_or_slug}/seer/nav-links/';
};
type ListOrganizationNavLinksErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationNavLinksResponses = {
    200: OrganizationNavLinksResponse;
};
type ListOrganizationSeerWorkflowsConfigsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
        /**
         * Filter by config IDs. Repeat the parameter for multiple IDs.
         */
        id?: Array<number>;
    };
    url: '/organizations/{organization_id_or_slug}/seer/workflows/configs/';
};
type ListOrganizationSeerWorkflowsConfigsErrors = {
    400: SeerWorkflowConfigListError;
};
type ListOrganizationSeerWorkflowsConfigsResponses = {
    200: SeerWorkflowConfigs;
};
type CreateOrganizationSeerWorkflowsConfigData = {
    body: WorkflowConfigCreate;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/seer/workflows/configs/';
};
type CreateOrganizationSeerWorkflowsConfigErrors = {
    /**
     * Bad Request
     */
    400: unknown;
};
type CreateOrganizationSeerWorkflowsConfigResponses = {
    201: SeerWorkflowConfig;
};
type DeleteOrganizationSeerWorkflowsConfigData = {
    body?: never;
    path: {
        config_id: string;
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/seer/workflows/configs/{config_id}/';
};
type DeleteOrganizationSeerWorkflowsConfigResponses = {
    /**
     * No response body
     */
    204: void;
};
type GetOrganizationSeerWorkflowsConfigData = {
    body?: never;
    path: {
        config_id: string;
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/seer/workflows/configs/{config_id}/';
};
type GetOrganizationSeerWorkflowsConfigResponses = {
    200: SeerWorkflowConfig;
};
type UpdateOrganizationSeerWorkflowsConfigData = {
    body?: WorkflowConfigUpdate;
    path: {
        config_id: string;
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/seer/workflows/configs/{config_id}/';
};
type UpdateOrganizationSeerWorkflowsConfigErrors = {
    /**
     * Bad Request
     */
    400: unknown;
};
type UpdateOrganizationSeerWorkflowsConfigResponses = {
    200: SeerWorkflowConfig;
};
type CreateOrganizationSeerWorkflowsManualRunData = {
    body: ManualRun;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/seer/workflows/manual-run/';
};
type CreateOrganizationSeerWorkflowsManualRunErrors = {
    /**
     * Bad Request
     */
    400: unknown;
};
type CreateOrganizationSeerWorkflowsManualRunResponses = {
    201: SeerWorkflowManualRun;
};
type ListOrganizationSeerWorkflowsRunsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * How long ago the query period starts, in the same format as `statsPeriod`. Must be sent with `statsPeriodEnd`, and is ignored when `statsPeriod` is sent.
         */
        statsPeriodStart?: string;
        /**
         * How long ago the query period ends, in the same format as `statsPeriod`. Must be sent with `statsPeriodStart`, and is ignored when `statsPeriod` is sent.
         */
        statsPeriodEnd?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * The workflow config ID to filter runs by. Omit to list runs across configs.
         */
        config?: number;
        /**
         * Filter by the run's saved lifecycle status.
         *
         * * `queued` - Queued
         * * `running` - Running
         * * `complete` - Complete
         * * `failed` - Failed
         * * `rejected` - Rejected
         */
        status?: 'queued' | 'running' | 'complete' | 'failed' | 'rejected';
    };
    url: '/organizations/{organization_id_or_slug}/seer/workflows/runs/';
};
type ListOrganizationSeerWorkflowsRunsErrors = {
    400: SeerWorkflowRunListError;
};
type ListOrganizationSeerWorkflowsRunsResponses = {
    200: SeerWorkflowRuns;
};
type CreateOrganizationSeerWorkflowsRunData = {
    body: WorkflowRunCreate;
    path: {
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/seer/workflows/runs/';
};
type CreateOrganizationSeerWorkflowsRunErrors = {
    /**
     * Bad Request
     */
    400: unknown;
};
type CreateOrganizationSeerWorkflowsRunResponses = {
    202: SeerWorkflowRunCreate;
};
type ListOrganizationServiceAccountsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/';
};
type ListOrganizationServiceAccountsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationServiceAccountsResponses = {
    200: ListServiceAccountsResponse;
};
type CreateOrganizationServiceAccountData = {
    body: ServiceAccountCreate;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/';
};
type CreateOrganizationServiceAccountErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationServiceAccountResponses = {
    201: CreateServiceAccountResponse;
};
type DeleteOrganizationServiceAccountData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the service account.
         */
        service_account_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/';
};
type DeleteOrganizationServiceAccountErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteOrganizationServiceAccountResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetOrganizationServiceAccountData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the service account.
         */
        service_account_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/';
};
type GetOrganizationServiceAccountErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationServiceAccountResponses = {
    200: RetrieveServiceAccountResponse;
};
type UpdateOrganizationServiceAccountData = {
    body?: ServiceAccountUpdate;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the service account.
         */
        service_account_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/';
};
type UpdateOrganizationServiceAccountErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationServiceAccountResponses = {
    200: UpdateServiceAccountResponse;
};
type ListOrganizationServiceAccountTokensData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the service account.
         */
        service_account_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/tokens/';
};
type ListOrganizationServiceAccountTokensErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationServiceAccountTokensResponses = {
    200: ListServiceAccountTokensResponse;
};
type CreateOrganizationServiceAccountTokenData = {
    body: ServiceAccountTokenCreate;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the service account.
         */
        service_account_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/tokens/';
};
type CreateOrganizationServiceAccountTokenErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationServiceAccountTokenResponses = {
    201: CreateServiceAccountTokenResponse;
};
type DeleteOrganizationServiceAccountTokenData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the service account.
         */
        service_account_id: string;
        /**
         * The ID of the service account token.
         */
        token_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/tokens/{token_id}/';
};
type DeleteOrganizationServiceAccountTokenErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteOrganizationServiceAccountTokenResponses = {
    /**
     * No Content
     */
    204: void;
};
type CreateOrganizationServiceAccountViewerContextData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the service account.
         */
        service_account_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/service-accounts/{service_account_id}/viewer-context/';
};
type CreateOrganizationServiceAccountViewerContextErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationServiceAccountViewerContextResponses = {
    200: ServiceAccountViewerContextResponse;
};
type ListOrganizationTagValuesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The tag key to look up.
         */
        key: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * The dataset to query. Defaults to `events`.
         */
        dataset?: 'discover' | 'events' | 'replays' | 'search_issues';
        /**
         * Perform a "contains" match on the tag values.
         */
        query?: string;
        /**
         * The sort order of the values. Defaults to `-last_seen`. Use `-count` to rank by how often each value occurs.
         */
        sort?: '-count' | '-last_seen';
        /**
         * Set to `"1"` when `key` names a feature flag rather than a tag. Flags are stored alongside tags but in a separate column, so a flag key looked up as a tag returns no values.
         */
        useFlagsBackend?: '0' | '1';
    };
    url: '/organizations/{organization_id_or_slug}/tags/{key}/values/';
};
type ListOrganizationTagValuesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationTagValuesResponses = {
    200: ListOrganizationTagValuesResponse;
};
type ListOrganizationTraceItemAttributeValuesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The attribute key to list values for.
         */
        key: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * The trace item dataset to list attributes for. One of `itemType` or `dataset` is required.
         */
        dataset?: 'logs' | 'preprod' | 'processing_errors' | 'spans' | 'tracemetrics';
        /**
         * Deprecated alias of `dataset`. Use `dataset` instead.
         *
         * @deprecated
         */
        itemType?: 'logs' | 'preprod' | 'processing_errors' | 'spans' | 'tracemetrics';
        /**
         * Restrict results to attribute values containing this substring.
         */
        substringMatch?: string;
    };
    url: '/organizations/{organization_id_or_slug}/trace-items/attributes/{key}/values/';
};
type ListOrganizationTraceItemAttributeValuesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationTraceItemAttributeValuesResponses = {
    200: ListTraceItemAttributeValuesResponse;
};
type ListOrganizationTraceItemRankedAttributesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * [Search query](https://docs.sentry.io/concepts/search/) selecting the suspect cohort of spans.
         */
        query_1?: string;
        /**
         * [Search query](https://docs.sentry.io/concepts/search/) selecting all spans to compare against. The baseline cohort is these spans minus the suspect cohort. Returns no attributes when equal to `query_1`.
         */
        query_2?: string;
        /**
         * The aggregate the comparison is focused on. Percentile and `avg` functions narrow the suspect cohort to spans above or below the function's value. `failure_rate` and `failure_count` narrow it to failed spans. Defaults to `count(span.duration)`.
         */
        function?: string;
        /**
         * Pass `1` to keep suspect spans at or above the function's value, otherwise spans at or below it are kept. Only used with percentile and `avg` functions.
         */
        above?: '0' | '1';
    };
    url: '/organizations/{organization_id_or_slug}/trace-items/attributes/ranked/';
};
type ListOrganizationTraceItemRankedAttributesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationTraceItemRankedAttributesResponses = {
    200: RankedAttributesResponse;
};
type ValidateOrganizationTraceItemAttributesData = {
    body: OrganizationTraceItemAttributeValidateBody;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query: {
        /**
         * The trace item dataset to validate the attributes against.
         */
        itemType: 'logs' | 'preprod' | 'processing_errors' | 'spans' | 'tracemetrics';
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
    };
    url: '/organizations/{organization_id_or_slug}/trace-items/attributes/validate/';
};
type ValidateOrganizationTraceItemAttributesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ValidateOrganizationTraceItemAttributesResponses = {
    200: TraceItemAttributeValidateResponse;
};
type UpdateOrganizationTraceItemMetricContextData = {
    body: OrganizationTraceItemMetricContextPut;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The name of the trace metric to set context for.
         */
        metric: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
    };
    url: '/organizations/{organization_id_or_slug}/trace-items/metrics/{metric}/context/';
};
type UpdateOrganizationTraceItemMetricContextErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateOrganizationTraceItemMetricContextResponses = {
    200: TraceItemMetricContextResponse;
    201: TraceItemMetricContextResponse;
};
type ListOrganizationTracesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * The dataset to query. Defaults to `spans`.
         */
        dataset?: 'spans';
        /**
         * Sentry [search syntax](https://docs.sentry.io/concepts/search/) matched against spans. A trace is returned when any of its spans match. Only one query is supported.
         */
        query?: string;
        /**
         * Sort order for the returned traces.
         */
        sort?: '-timestamp' | 'timestamp';
        /**
         * Number of time slices used to compute each trace's per-project breakdown. Defaults to 40; must be between 1 and 100.
         */
        breakdownSlices?: number;
        /**
         * Limit the number of rows to return in the result. Default and maximum allowed is 100.
         */
        per_page?: number;
    };
    url: '/organizations/{organization_id_or_slug}/traces/';
};
type ListOrganizationTracesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationTracesResponses = {
    200: ListTracesResponse;
};
type ListOrganizationUptimeData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: {
        /**
         * The IDs or slugs of projects to filter by. Project slugs are unique within each organization. Omit this parameter to include all accessible projects. `-1` is also accepted to include all accessible projects.
         * For example, the following are valid parameters:
         * - `/?project=1234&project=56789`
         * - `/?project=android&project=javascript-react`
         * - `/?project=-1`
         *
         */
        project?: Array<number | string>;
        /**
         * The name of environments to filter by.
         */
        environment?: Array<string>;
        /**
         * The owner of the uptime alert, in the format `user:id` or `team:id`. May be specified multiple times.
         */
        owner?: string;
    };
    url: '/organizations/{organization_id_or_slug}/uptime/';
};
type ListOrganizationUptimeErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationUptimeResponses = {
    200: UptimeAlertList;
};
type ListOrganizationWorkflowGroupHistoryData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the alert you'd like to query.
         */
        workflow_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/workflows/{workflow_id}/group-history/';
};
type ListOrganizationWorkflowGroupHistoryErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationWorkflowGroupHistoryResponses = {
    200: WorkflowGroupHistory;
};
type GetOrganizationWorkflowProjectScopeData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the alert you'd like to query.
         */
        workflow_id: number;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/workflows/{workflow_id}/project-scope/';
};
type GetOrganizationWorkflowProjectScopeErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetOrganizationWorkflowProjectScopeResponses = {
    200: WorkflowProjectScopeResponse;
};
type ListOrganizationWorkflowStatsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the alert you'd like to query.
         */
        workflow_id: number;
    };
    query?: {
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
    };
    url: '/organizations/{organization_id_or_slug}/workflows/{workflow_id}/stats/';
};
type ListOrganizationWorkflowStatsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListOrganizationWorkflowStatsResponses = {
    200: WorkflowStats;
};
type CreateOrganizationWorkflowsPreviewData = {
    body: WorkflowPreviewValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/workflows/preview/';
};
type CreateOrganizationWorkflowsPreviewErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationWorkflowsPreviewResponses = {
    200: AlertPreviewResponse;
};
type ExplainProjectAiCodeData = {
    body: CodeExplanationRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/ai/code-explanation/';
};
type ExplainProjectAiCodeErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Too Many Requests
     */
    429: unknown;
    /**
     * Seer could not generate an explanation.
     */
    502: unknown;
};
type ExplainProjectAiCodeResponses = {
    200: CodeExplanationResponse;
};
type DeleteProjectEventAttachmentData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
        project_id_or_slug: string;
        event_id: string;
        attachment_id: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/events/{event_id}/attachments/{attachment_id}/';
};
type DeleteProjectEventAttachmentResponses = {
    /**
     * No response body
     */
    204: void;
};
type DeleteProjectFilesDsymsData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/files/dsyms/';
};
type DeleteProjectFilesDsymsResponses = {
    /**
     * No response body
     */
    204: void;
};
type DeleteProjectMonitorEnvironmentData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID or slug of the monitor.
         */
        monitor_id_or_slug: string;
        /**
         * The name of environment for the monitor environment.
         */
        environment: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/monitors/{monitor_id_or_slug}/environments/{environment}/';
};
type DeleteProjectMonitorEnvironmentErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectMonitorEnvironmentResponses = {
    /**
     * Accepted
     */
    202: unknown;
};
type UpdateProjectMonitorEnvironmentData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID or slug of the monitor.
         */
        monitor_id_or_slug: string;
        /**
         * The name of environment for the monitor environment.
         */
        environment: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/monitors/{monitor_id_or_slug}/environments/{environment}/';
};
type UpdateProjectMonitorEnvironmentErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateProjectMonitorEnvironmentResponses = {
    200: Monitor;
};
type DeleteProjectMonitorProcessingErrorsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID or slug of the monitor.
         */
        monitor_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/monitors/{monitor_id_or_slug}/processing-errors/';
};
type DeleteProjectMonitorProcessingErrorsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectMonitorProcessingErrorsResponses = {
    /**
     * No Content
     */
    204: void;
};
type ListProjectMonitorProcessingErrorsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID or slug of the monitor.
         */
        monitor_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/monitors/{monitor_id_or_slug}/processing-errors/';
};
type ListProjectMonitorProcessingErrorsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListProjectMonitorProcessingErrorsResponses = {
    200: CheckinProcessingError;
};
type ListProjectOverviewData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/overview/';
};
type ListProjectOverviewErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListProjectOverviewResponses = {
    200: Project;
};
type ListProjectPerformanceConfigureData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/performance/configure/';
};
type ListProjectPerformanceConfigureErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListProjectPerformanceConfigureResponses = {
    200: ProjectPerformanceGeneralSettingsResponse;
};
type CreateProjectPerformanceConfigureData = {
    body?: ProjectPerformanceGeneralSettings;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/performance/configure/';
};
type CreateProjectPerformanceConfigureErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateProjectPerformanceConfigureResponses = {
    /**
     * No Content
     */
    204: void;
};
type DeleteProjectProcessingErrorsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/processing-errors/';
};
type DeleteProjectProcessingErrorsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectProcessingErrorsResponses = {
    /**
     * No Content
     */
    204: void;
};
type DeleteProjectProcessingErrorData = {
    body?: never;
    path: {
        uuid: string;
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the processing error. It is a 32-character hexadecimal string.
         */
        processing_error_id: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/processing-errors/{uuid}/';
};
type DeleteProjectProcessingErrorErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectProcessingErrorResponses = {
    /**
     * No Content
     */
    204: void;
};
type CreateProjectReleaseData = {
    body: ReleaseWithVersion;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/';
};
type CreateProjectReleaseErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
};
type CreateProjectReleaseResponses = {
    201: CreateProjectReleaseResponse;
    /**
     * Already Reported
     */
    208: unknown;
};
type DeleteProjectReleaseData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The version identifier of the release
         */
        version: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/{version}/';
};
type DeleteProjectReleaseErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectReleaseResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetProjectReleaseData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The version identifier of the release
         */
        version: string;
    };
    query?: {
        /**
         * The period of time used to query summary stats for the release. By default, this is 14d.
         */
        summaryStatsPeriod?: '14d' | '1d' | '1h' | '24h' | '2d' | '30d' | '48h' | '7d' | '90d';
        /**
         * The period of time used to query health stats for the release. By default, this is 24h if health is enabled.
         */
        healthStatsPeriod?: '14d' | '1d' | '1h' | '24h' | '2d' | '30d' | '48h' | '7d' | '90d';
    };
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/{version}/';
};
type GetProjectReleaseErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetProjectReleaseResponses = {
    200: ProjectReleaseResponse;
};
type UpdateProjectReleaseData = {
    body?: Release;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The version identifier of the release
         */
        version: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/{version}/';
};
type UpdateProjectReleaseErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateProjectReleaseResponses = {
    200: UpdateProjectReleaseResponse;
};
type ListProjectReleaseRepositoriesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The version identifier of the release
         */
        version: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/{version}/repositories/';
};
type ListProjectReleaseRepositoriesErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListProjectReleaseRepositoriesResponses = {
    200: ListProjectReleaseRepositoriesResponse;
};
type ListProjectReleaseStatsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The version identifier of the release
         */
        version: string;
    };
    query?: {
        /**
         * The kind of health stat to return. Defaults to `sessions`.
         */
        type?: 'sessions' | 'users';
    };
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/releases/{version}/stats/';
};
type ListProjectReleaseStatsErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListProjectReleaseStatsResponses = {
    200: ProjectReleaseStats;
};
type GetProjectReplayData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the replay you'd like to retrieve. It is a 32-character hexadecimal string.
         */
        replay_id: string;
    };
    query?: {
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
        /**
         * A field to include in the response. Repeat to include several fields. Omit to return all fields.
         */
        field?: Array<string>;
    };
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/replays/{replay_id}/';
};
type GetProjectReplayErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetProjectReplayResponses = {
    200: GetProjectReplay;
};
type GetProjectReplayVideoData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the replay you'd like to retrieve. It is a 32-character hexadecimal string.
         */
        replay_id: string;
        /**
         * The ID of the segment you'd like to retrieve.
         */
        segment_id: number;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/replays/{replay_id}/videos/{segment_id}/';
};
type GetProjectReplayVideoErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetProjectReplayVideoResponses = {
    200: GetReplayVideo;
};
type CreateProjectReplayViewedByData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the replay you'd like to retrieve. It is a 32-character hexadecimal string.
         */
        replay_id: string;
    };
    query?: {
        /**
         * The period of time for the query, will override the start & end parameters, a number followed by one of:
         * - `d` for days
         * - `h` for hours
         * - `m` for minutes
         * - `s` for seconds
         * - `w` for weeks
         *
         * For example, `24h`, to mean query data starting from 24 hours ago to now.
         */
        statsPeriod?: string;
        /**
         * The start of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        start?: string;
        /**
         * The end of the period of time for the query, expected in ISO-8601 format. For example, `2001-12-14T12:34:56.7890`.
         */
        end?: string;
    };
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/replays/{replay_id}/viewed-by/';
};
type CreateProjectReplayViewedByErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateProjectReplayViewedByResponses = {
    /**
     * No Content
     */
    204: void;
};
type CreateProjectRepoPathParsingData = {
    body: PathMapping;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/repo-path-parsing/';
};
type CreateProjectRepoPathParsingErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateProjectRepoPathParsingResponses = {
    200: RepoPathParsing;
};
type ListProjectTagsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: {
        /**
         * Set to `0` to omit the `uniqueValues` count for each tag key.
         */
        includeValuesSeen?: string;
        /**
         * Set to `1` to query feature flags instead of tags.
         */
        useFlagsBackend?: string;
    };
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/tags/';
};
type ListProjectTagsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListProjectTagsResponses = {
    200: ListProjectTagKeys;
};
type DeleteProjectTagData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The tag key to look up.
         */
        key: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/tags/{key}/';
};
type DeleteProjectTagErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectTagResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetProjectTagData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The tag key to look up.
         */
        key: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/tags/{key}/';
};
type GetProjectTagErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetProjectTagResponses = {
    200: TagKeyResponse;
};
type CreateProjectTransferData = {
    body: ProjectTransfer;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/transfer/';
};
type CreateProjectTransferErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateProjectTransferResponses = {
    /**
     * No Content
     */
    204: void;
};
type CreateProjectUptimeData = {
    body: UptimeMonitorValidator;
    path: {
        project_id_or_slug: string;
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/';
};
type CreateProjectUptimeErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateProjectUptimeResponses = {
    201: UptimeDetector;
};
type DeleteProjectUptimeData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the uptime alert rule you'd like to query.
         */
        uptime_detector_id: number;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/';
};
type DeleteProjectUptimeErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectUptimeResponses = {
    /**
     * Accepted
     */
    202: unknown;
};
type GetProjectUptimeData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the uptime alert rule you'd like to query.
         */
        uptime_detector_id: number;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/';
};
type GetProjectUptimeErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetProjectUptimeResponses = {
    200: UptimeDetector;
};
type UpdateProjectUptimeData = {
    body: UptimeMonitorValidator;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the uptime alert rule you'd like to query.
         */
        uptime_detector_id: number;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/';
};
type UpdateProjectUptimeErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateProjectUptimeResponses = {
    200: UptimeDetector;
};
type DeleteProjectUptimeResponseCapturesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the uptime alert rule you'd like to query.
         */
        uptime_detector_id: number;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/response-captures/';
};
type DeleteProjectUptimeResponseCapturesErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectUptimeResponseCapturesResponses = {
    200: {
        [key: string]: unknown;
    };
};
type DeleteProjectUptimeResponseCaptureData = {
    body?: never;
    path: {
        capture_id: string;
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the uptime alert rule you'd like to query.
         */
        uptime_detector_id: number;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/response-captures/{capture_id}/';
};
type DeleteProjectUptimeResponseCaptureErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteProjectUptimeResponseCaptureResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetProjectUptimeResponseCaptureData = {
    body?: never;
    path: {
        capture_id: string;
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
        /**
         * The ID of the uptime alert rule you'd like to query.
         */
        uptime_detector_id: number;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/uptime/{uptime_detector_id}/response-captures/{capture_id}/';
};
type GetProjectUptimeResponseCaptureErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetProjectUptimeResponseCaptureResponses = {
    200: {
        [key: string]: unknown;
    };
};
type CreateProjectUserIssueData = {
    body: ProjectUserIssueRequest;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID or slug of the project the resource belongs to. Project slugs are unique within each organization.
         */
        project_id_or_slug: string;
    };
    query?: never;
    url: '/projects/{organization_id_or_slug}/{project_id_or_slug}/user-issue/';
};
type CreateProjectUserIssueErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateProjectUserIssueResponses = {
    200: ProjectUserIssueResponse;
};
type DeleteSentryAppInstallationData = {
    body?: never;
    path: {
        /**
         * The UUID of the Sentry App installation.
         */
        uuid: string;
    };
    query?: never;
    url: '/sentry-app-installations/{uuid}/';
};
type DeleteSentryAppInstallationErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type DeleteSentryAppInstallationResponses = {
    /**
     * No Content
     */
    204: void;
};
type GetSentryAppInstallationData = {
    body?: never;
    path: {
        /**
         * The UUID of the Sentry App installation.
         */
        uuid: string;
    };
    query?: never;
    url: '/sentry-app-installations/{uuid}/';
};
type GetSentryAppInstallationErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type GetSentryAppInstallationResponses = {
    200: SentryAppInstallation;
};
type UpdateSentryAppInstallationData = {
    body: SentryAppInstallationParser;
    path: {
        /**
         * The UUID of the Sentry App installation.
         */
        uuid: string;
    };
    query?: never;
    url: '/sentry-app-installations/{uuid}/';
};
type UpdateSentryAppInstallationErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateSentryAppInstallationResponses = {
    200: SentryAppInstallation;
};
type ListSentryAppFeaturesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the custom integration.
         */
        sentry_app_id_or_slug: string;
    };
    query?: never;
    url: '/sentry-apps/{sentry_app_id_or_slug}/features/';
};
type ListSentryAppFeaturesErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListSentryAppFeaturesResponses = {
    200: ListSentryAppFeatures;
};
type ListSentryAppStatsData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the custom integration.
         */
        sentry_app_id_or_slug: string;
    };
    query?: {
        /**
         * A UNIX timestamp that represents the start of the time series range, inclusive.
         */
        since?: number;
        /**
         * A UNIX timestamp that represents the end of the time series range, inclusive.
         */
        until?: number;
        /**
         * The resolution of the time series buckets, e.g. `1h`, `1d`. Defaults to an optimal resolution for the requested range.
         */
        resolution?: string;
    };
    url: '/sentry-apps/{sentry_app_id_or_slug}/stats/';
};
type ListSentryAppStatsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListSentryAppStatsResponses = {
    200: SentryAppStats;
};
type DeleteUserData = {
    body?: never;
    path: {
        user_id: string;
    };
    query?: never;
    url: '/users/{user_id}/';
};
type DeleteUserResponses = {
    /**
     * No response body
     */
    204: void;
};
type RetrieveUserDisplayPreferencesData = {
    body?: never;
    path: {
        user_id: string;
    };
    query?: never;
    url: '/users/{user_id}/display-preferences/';
};
type RetrieveUserDisplayPreferencesErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type RetrieveUserDisplayPreferencesResponses = {
    200: UserDisplayPreferences;
};
type UpdateUserDisplayPreferencesData = {
    body?: UserOptions;
    path: {
        user_id: string;
    };
    query?: never;
    url: '/users/{user_id}/display-preferences/';
};
type UpdateUserDisplayPreferencesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateUserDisplayPreferencesResponses = {
    200: UserDisplayPreferences;
};
type ListUserOrganizationsData = {
    body?: never;
    path: {
        /**
         * The ID of the user, or `me` for the current user.
         */
        user_id: string;
    };
    query?: {
        /**
         * Limit results to organizations whose name or slug contains this value.
         */
        query?: string;
        /**
         * A pointer to the last object fetched and its sort order; used to retrieve the next or previous results.
         */
        cursor?: string;
    };
    url: '/users/{user_id}/organizations/';
};
type ListUserOrganizationsErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type ListUserOrganizationsResponses = {
    200: ListUserOrganizations;
};
type ListWizardSessionData = {
    body?: never;
    path: {
        wizard_hash: string;
    };
    query?: never;
    url: '/wizard/{wizard_hash}/session/';
};
type ListWizardSessionErrors = {
    /**
     * Forbidden
     */
    403: unknown;
};
type ListWizardSessionResponses = {
    /**
     * Unspecified response body
     */
    200: {
        [key: string]: unknown;
    };
};
type CreateWizardSessionData = {
    body?: WizardSessionInitialize;
    path: {
        wizard_hash: string;
    };
    query?: never;
    url: '/wizard/{wizard_hash}/session/';
};
type CreateWizardSessionErrors = {
    /**
     * Forbidden
     */
    403: unknown;
};
type CreateWizardSessionResponses = {
    /**
     * Unspecified response body
     */
    200: {
        [key: string]: unknown;
    };
};
type UpdateWizardSessionData = {
    body: WizardSessionSelect;
    path: {
        wizard_hash: string;
    };
    query?: never;
    url: '/wizard/{wizard_hash}/session/';
};
type UpdateWizardSessionErrors = {
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type UpdateWizardSessionResponses = {
    /**
     * Unspecified response body
     */
    200: {
        [key: string]: unknown;
    };
};
type UnmergeOrganizationIssueHashesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the issue you'd like to query.
         */
        issue_id: string;
    };
    query: {
        /**
         * The hashes to split off, from the `id` field of the issue's hashes. Hashes that aren't on the issue are ignored.
         */
        id: Array<string>;
    };
    url: '/organizations/{organization_id_or_slug}/issues/{issue_id}/hashes/';
};
type UnmergeOrganizationIssueHashesErrors = {
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * None of the given hashes can be unmerged: they aren't on the issue, or are already being unmerged.
     */
    409: unknown;
};
type UnmergeOrganizationIssueHashesResponses = {
    /**
     * The unmerge has started.
     */
    202: unknown;
};
type CreateOrganizationIssueImpactAssessmentData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the issue you'd like to query.
         */
        issue_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/issues/{issue_id}/impact/assess/';
};
type CreateOrganizationIssueImpactAssessmentErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
};
type CreateOrganizationIssueImpactAssessmentResponses = {
    202: GroupImpactAssessmentResponse;
};
type OrganizationsNotesDestroyData = {
    body?: never;
    path: {
        organization_id_or_slug: string;
        issue_id: string;
        note_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/issues/{issue_id}/notes/{note_id}/';
};
type OrganizationsNotesDestroyResponses = {
    /**
     * No Content
     */
    204: void;
};
type OrganizationsNotesUpdateData = {
    body: Note;
    path: {
        organization_id_or_slug: string;
        issue_id: string;
        note_id: string;
    };
    query?: never;
    url: '/organizations/{organization_id_or_slug}/issues/{issue_id}/notes/{note_id}/';
};
type OrganizationsNotesUpdateErrors = {
    /**
     * Bad Request
     */
    400: unknown;
};
type OrganizationsNotesUpdateResponses = {
    200: UpdateGroupNote;
};
type ListOrganizationIssueRelatedIssuesData = {
    body?: never;
    path: {
        /**
         * The ID or slug of the organization the resource belongs to.
         */
        organization_id_or_slug: string;
        /**
         * The ID of the issue you'd like to query.
         */
        issue_id: string;
    };
    query?: {
        /**
         * Which types of related issues or investigations to return. Repeat to ask for several. Defaults to all.
         *
         * * `similar_stacktrace` - Issues in the same project whose stack traces Seer finds similar to this issue's event. Only error issues have them.
         * * `same_trace` - Issues, in any project you can read, with errors in the same trace as this issue's event.
         * * `contributing` - For a metric issue on errors or releases: the error issues in the same project that match the detector's query while the metric issue was open, most events first.
         * * `same_title` - Error issues in the same project with events in the last 14 days that have the same title as this issue's event, most recently seen first.
         * * `same_supergroup` - Issues, in any project you can read, in the same supergroup as this issue: Seer groups error issues whose root causes describe the same failure, wherever it was called from.
         * * `investigations` - Seer investigations that linked this issue. When an investigation finishes, it links the issues its evidence points to. These are returned in investigations, not data.
         */
        type?: Array<'similar_stacktrace' | 'same_trace' | 'contributing' | 'same_title' | 'same_supergroup' | 'investigations'>;
        /**
         * The maximum number of issues or investigations to return for each type.
         */
        limit?: number;
        /**
         * ID of one of the issue's events to find related issues from. Defaults to the issue's latest event. Returns 404 when the event isn't in this issue.
         */
        eventId?: string;
    };
    url: '/organizations/{organization_id_or_slug}/issues/{issue_id}/related/';
};
type ListOrganizationIssueRelatedIssuesErrors = {
    /**
     * Bad Request
     */
    400: unknown;
    /**
     * Unauthorized
     */
    401: unknown;
    /**
     * Forbidden
     */
    403: unknown;
    /**
     * Not Found
     */
    404: unknown;
    /**
     * Every requested type failed
     */
    503: unknown;
};
type ListOrganizationIssueRelatedIssuesResponses = {
    200: RelatedIssuesResponse;
};
