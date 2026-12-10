/**
 * Styles for anomaly detection on charts, shared by alerts, monitors and
 * dashboards so anomalies look the same everywhere
 */

/**
 * Fill for anomalous time ranges
 */
export const ANOMALY_AREA_COLOR = 'rgb(255, 173, 177)';
export const ANOMALY_AREA_OPACITY = 0.4;

/**
 * Fill for an anomalous time range under the cursor. Only dashboards
 * highlight anomalies, so alerts and monitors don't use it
 */
export const ANOMALY_HIGHLIGHTED_AREA_OPACITY = 0.6;

/**
 * Anomalous time ranges are drawn at least this wide, so a single bucket
 * stays visible
 */
export const ANOMALY_AREA_MIN_WIDTH_PX = 4;

/**
 * Fill outside the expected range, beyond the threshold lines
 */
export const ANOMALY_THRESHOLD_AREA_OPACITY = 0.05;
