import * as toastModule from '@sentry/scraps/toast';

import {copyToClipboard} from './useCopyToClipboard';

describe('copyToClipboard', () => {
  const writeText = jest.fn();
  const execCommand = jest.fn();

  beforeEach(() => {
    jest.spyOn(toastModule.toast, 'success');
    jest.spyOn(toastModule.toast, 'error');
    writeText.mockResolvedValue(undefined);
    execCommand.mockReturnValue(false);
    Object.assign(navigator, {clipboard: {writeText}});
    Object.defineProperty(document, 'execCommand', {
      configurable: true,
      value: execCommand,
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
    Reflect.deleteProperty(navigator, 'clipboard');
    Reflect.deleteProperty(document, 'execCommand');
  });

  it('copies with the clipboard API', async () => {
    await expect(copyToClipboard('hello')).resolves.toBe('hello');

    expect(writeText).toHaveBeenCalledWith('hello');
    expect(execCommand).not.toHaveBeenCalled();
    expect(toastModule.toast.success).toHaveBeenCalledWith('Copied to clipboard');
  });

  it('falls back to the copy command when the clipboard API is unavailable', async () => {
    Reflect.deleteProperty(navigator, 'clipboard');
    const setData = jest.fn();
    execCommand.mockImplementation(() => {
      const event = Object.assign(new Event('copy', {cancelable: true}), {
        clipboardData: {setData},
      });
      document.dispatchEvent(event);
      return event.defaultPrevented;
    });

    await expect(copyToClipboard('hello')).resolves.toBe('hello');

    expect(execCommand).toHaveBeenCalledWith('copy');
    expect(setData).toHaveBeenCalledWith('text/plain', 'hello');
    expect(toastModule.toast.success).toHaveBeenCalledWith('Copied to clipboard');
  });

  it('reports an error when every way to copy fails', async () => {
    writeText.mockRejectedValue(new DOMException('Denied', 'NotAllowedError'));

    await expect(copyToClipboard('hello')).resolves.toBeUndefined();

    expect(execCommand).toHaveBeenCalledWith('copy');
    expect(toastModule.toast.error).toHaveBeenCalledWith('Error copying to clipboard');
    expect(toastModule.toast.success).not.toHaveBeenCalled();
  });

  it('shows no toasts when options are null', async () => {
    writeText.mockRejectedValue(new DOMException('Denied', 'NotAllowedError'));

    await expect(copyToClipboard('hello', null)).resolves.toBeUndefined();

    expect(toastModule.toast.error).not.toHaveBeenCalled();
  });
});
