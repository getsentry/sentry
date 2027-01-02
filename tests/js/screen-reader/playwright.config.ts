import {withGuidepup} from '@guidepup/playwright';

// The operating system decides which screen reader runs, so its name keys the transcripts.
const SCREEN_READERS: Partial<Record<NodeJS.Platform, string>> = {
  darwin: 'voiceover',
  linux: 'orca',
  win32: 'nvda',
};

export default withGuidepup({
  testDir: import.meta.dirname,
  testMatch: '*.flow.ts',
  snapshotPathTemplate: `{testDir}/transcripts/{testFileName}/{arg}.${SCREEN_READERS[process.platform]}{ext}`,
  outputDir: 'test-results',
  // The screen reader sometimes fails to start on a busy machine.
  retries: 2,
  timeout: 120_000,
  use: {browserName: process.platform === 'darwin' ? 'webkit' : 'firefox'},
});
