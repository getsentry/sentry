import {MAX_PROMPT_PARAM_LENGTH, sanitizePromptParam} from './promptDeepLink';

describe('sanitizePromptParam', () => {
  it('keeps a plain prompt, trimmed', () => {
    expect(sanitizePromptParam('  Why is checkout slow?  ')).toBe(
      'Why is checkout slow?'
    );
  });

  it('keeps newlines, tabs, emoji, and non-Latin text', () => {
    expect(sanitizePromptParam('Line one\n\tLine two ❤️ 日本語')).toBe(
      'Line one\n\tLine two ❤️ 日本語'
    );
  });

  it('keeps markup as plain text', () => {
    expect(sanitizePromptParam('<img src=x onerror=alert(1)>')).toBe(
      '<img src=x onerror=alert(1)>'
    );
  });

  it('rejects missing and empty values', () => {
    expect(sanitizePromptParam(null)).toBeNull();
    expect(sanitizePromptParam('')).toBeNull();
    expect(sanitizePromptParam(' \n\u200B ')).toBeNull();
  });

  it('rejects a prompt over the length limit instead of cutting it', () => {
    expect(sanitizePromptParam('a'.repeat(MAX_PROMPT_PARAM_LENGTH))).toHaveLength(
      MAX_PROMPT_PARAM_LENGTH
    );
    expect(sanitizePromptParam('a'.repeat(MAX_PROMPT_PARAM_LENGTH + 1))).toBeNull();
  });

  it('removes control characters and normalizes line endings', () => {
    expect(sanitizePromptParam('one\r\ntwo\rthree\u0000\u001B[31m\u007F')).toBe(
      'one\ntwo\nthree[31m'
    );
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
    // Variation selectors used to smuggle data.
    expect(sanitizePromptParam('x\uFE00\u{E0100}y')).toBe('xy');
  });

  it('collapses runs of blank lines', () => {
    expect(sanitizePromptParam('top\n\n\n\n\n\nbottom')).toBe('top\n\nbottom');
  });
});
