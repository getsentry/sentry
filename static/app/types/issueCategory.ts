export enum IssueCategory {
  ERROR = 'error',
  FEEDBACK = 'feedback',

  /**
   * @deprecated
   * Regression issues will move to the "metric" category
   * Other issues will move to "db_query"/"http_client"/"mobile"/"frontend"
   */
  PERFORMANCE = 'performance',
  /**
   * @deprecated
   * Cron issues will move to the "outage" category
   */
  CRON = 'cron',
  /**
   * @deprecated
   * Rage click and hydration issues will move to the "frontend" category
   */
  REPLAY = 'replay',
  /**
   * @deprecated
   * Uptime issues will move to the "outage" category
   */
  UPTIME = 'uptime',
  /**
   * @deprecated
   * Metric alert issues will move to the "metric" category
   */
  METRIC_ALERT = 'metric_alert',

  OUTAGE = 'outage',
  METRIC = 'metric',
  FRONTEND = 'frontend',
  HTTP_CLIENT = 'http_client',
  DB_QUERY = 'db_query',
  MOBILE = 'mobile',

  AI_DETECTED = 'ai_detected',

  PREPROD = 'preprod',

  CONFIGURATION = 'configuration',
}
