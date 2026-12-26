/**
 * SDKs that do not yet support logs in replay, mapped to the first SDK
 * version that does support them. A `null` version means no released
 * version supports logs in replay yet.
 */
const REPLAY_LOGS_MIN_SUPPORTED_VERSION: Record<string, string | null> = {
  // sentry-cocoa started attaching `sentry.replay_id` to structured logs
  // in 9.0.0 (getsentry/sentry-cocoa#6515).
  'sentry.cocoa': '9.0.0',
};

function parseVersion(version: string): [number, number, number] | null {
  const match = /^(\d+)\.(\d+)\.(\d+)/.exec(version.trim());
  if (!match) {
    return null;
  }
  return [Number(match[1]), Number(match[2]), Number(match[3])];
}

function isVersionAtLeast(version: string, minimum: string): boolean {
  const parsedVersion = parseVersion(version);
  const parsedMinimum = parseVersion(minimum);
  if (!parsedVersion || !parsedMinimum) {
    return false;
  }
  const [versionMajor, versionMinor, versionPatch] = parsedVersion;
  const [minimumMajor, minimumMinor, minimumPatch] = parsedMinimum;
  if (versionMajor !== minimumMajor) {
    return versionMajor > minimumMajor;
  }
  if (versionMinor !== minimumMinor) {
    return versionMinor > minimumMinor;
  }
  return versionPatch >= minimumPatch;
}

export function isLogsUnsupportedBySDK(
  sdkName: string | null | undefined,
  sdkVersion?: string | null
): boolean {
  if (!sdkName) {
    return true;
  }
  if (!(sdkName in REPLAY_LOGS_MIN_SUPPORTED_VERSION)) {
    return false;
  }
  const minSupportedVersion = REPLAY_LOGS_MIN_SUPPORTED_VERSION[sdkName];
  if (!minSupportedVersion || !sdkVersion) {
    return true;
  }
  return !isVersionAtLeast(sdkVersion, minSupportedVersion);
}
