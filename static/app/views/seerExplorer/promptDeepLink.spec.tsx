import {MAX_PROMPT_PARAM_LENGTH, sanitizePromptParam} from './promptDeepLink';

describe('sanitizePromptParam', () => {
  it('keeps a plain prompt, trimmed', () => {
    expect(sanitizePromptParam('  Why is checkout slow?  ')).toBe(
      'Why is checkout slow?'
    );
  });

  it('keeps line breaks, emoji, and non-Latin text', () => {
    expect(sanitizePromptParam('Line one\nLine two ❤️ 日本語')).toBe(
      'Line one\nLine two ❤️ 日本語'
    );
  });

  it('rejects missing and empty values', () => {
    expect(sanitizePromptParam(null)).toBeNull();
    expect(sanitizePromptParam('')).toBeNull();
    expect(sanitizePromptParam(' \n\u200B\u3164 ')).toBeNull();
  });

  it('rejects a prompt that would not fit in view instead of cutting it', () => {
    expect(sanitizePromptParam('a'.repeat(MAX_PROMPT_PARAM_LENGTH))).toHaveLength(
      MAX_PROMPT_PARAM_LENGTH
    );
    expect(sanitizePromptParam('a'.repeat(MAX_PROMPT_PARAM_LENGTH + 1))).toBeNull();
    expect(sanitizePromptParam('one\ntwo\nthree')).toBe('one\ntwo\nthree');
    expect(sanitizePromptParam('one\ntwo\nthree\nfour')).toBeNull();
    expect(sanitizePromptParam('top\n \n\u2028\u2029\nbottom')).toBeNull();
  });

  it('rejects slash commands', () => {
    expect(sanitizePromptParam('/investigate checkout errors')).toBeNull();
    expect(sanitizePromptParam(' \u200B/investigate checkout errors')).toBeNull();
  });

  it('removes control characters and normalizes line endings', () => {
    expect(sanitizePromptParam('one\r\ntwo\rthree\u0000\u001B[31m\u007F')).toBe(
      'one\ntwo\nthree[31m'
    );
  });

  it('collapses runs of spaces and tabs', () => {
    expect(sanitizePromptParam(`top${' '.repeat(200)}\t\tbottom`)).toBe('top bottom');
  });

  it('removes characters that hide or reorder text', () => {
    // Zero-width space and joiners, bidi override and isolate, BOM, soft hyphen.
    expect(
      sanitizePromptParam('a\u200Bb\u200Cc\u200Dd\u202Ee\u2066f\uFEFFg\u00ADh')
    ).toBe('abcdefgh');
    // Unicode tag characters spelling hidden instructions.
    const hidden = Array.from('ignore this', char =>
      String.fromCodePoint(0xe0000 + char.charCodeAt(0))
    ).join('');
    expect(sanitizePromptParam(`visible${hidden}`)).toBe('visible');
    // Variation selectors used to smuggle data, and fillers that render blank.
    expect(
      sanitizePromptParam('x\uFE00\u{E0100}\u034F\u115F\u1160\u2800\u3164\uFFA0y')
    ).toBe('xy');
    // Other code points Unicode says to render as nothing, including unassigned ones.
    const shifted = Array.from('ignore this', c =>
      String.fromCodePoint(0xe0080 + c.charCodeAt(0))
    ).join('');
    expect(sanitizePromptParam(`visible${shifted}`)).toBe('visible');
    expect(sanitizePromptParam('x\u17B4\u17B5\u180B\u180F\u2065\uFFF0\u{E01F0}y')).toBe(
      'xy'
    );
  });

  it('normalizes the result to NFC', () => {
    expect(sanitizePromptParam('e\u200B\u0301')).toBe('\u00E9');
  });
});
