/* eslint-disable testing-library/prefer-screen-queries -- Playwright, not Testing Library */
import {screenReaderTest} from '@guidepup/playwright';

// Orca also reads out the key that was pressed, a varying number of times.
const KEY_ECHO = /^(?:(?:tab|return|escape|space)(?:\. |$))+/;

// VoiceOver explains how to use a control after a pause, so the explanation can
// land in the next step or not at all.
const VOICEOVER_HINT =
  /\s*(?:\. )?(?:You are currently on an? [^.]+\. To [^.]+\.(?: Press [^.]+\.)?|To exit this group, press [^.]+\.)(?:\. )?/g;

interface Transcript {
  /** Presses a key and records everything the screen reader says in response. */
  press: (key: string, reason: string) => Promise<void>;
  /** The transcript so far, one block per key press. */
  text: () => string;
}

/**
 * Opens the page with a real screen reader running, and records what it says.
 * The words come from the screen reader itself, so nothing is transcribed from audio.
 */
export const test = screenReaderTest.extend<{transcript: Transcript}>({
  transcript: async ({page, screenReader}, provide) => {
    await page.goto(new URL('dist/index.html', import.meta.url).href);
    await page.getByRole('main').waitFor();
    await screenReader.navigateToWebContent();
    // Guidepup clicks the middle of the page to focus it, and Tab continues from
    // wherever that landed. Start from the top instead.
    await page.evaluate(() => {
      document.body.tabIndex = -1;
      document.body.focus();
    });

    const blocks: string[] = [];
    await provide({
      press: async (key, reason) => {
        await screenReader.clearSpokenPhraseLog();
        await screenReader.press(key, {capture: true});
        // Status messages can be spoken after the focused element.
        await screenReader.capture(() => page.waitForTimeout(1500));
        const phrases = await screenReader.spokenPhraseLog();
        const heard = phrases
          .map(phrase => phrase.replace(KEY_ECHO, '').replace(VOICEOVER_HINT, ''))
          .filter(Boolean);
        if (heard.length === 0) {
          heard.push('(silence)');
        }
        blocks.push([`[${key}] ${reason}`, ...heard.map(p => `  ${p}`), ''].join('\n'));
      },
      text: () => blocks.join('\n'),
    });
  },
});

export {expect} from '@playwright/test';
