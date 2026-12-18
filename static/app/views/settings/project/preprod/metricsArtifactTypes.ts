/**
 * Canonical list of metrics artifact types.
 * Keep in sync with PreprodArtifactSizeMetrics.MetricsArtifactType.as_choices() in
 * src/sentry/preprod/models.py
 */
export const METRICS_ARTIFACT_TYPES = [
  'main_artifact',
  'watch_artifact',
  'android_dynamic_feature_artifact',
  'app_clip_artifact',
] as const;
