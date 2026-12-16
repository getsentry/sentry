import {createContext, useContext} from 'react';

type Log = (
  message: string,
  attributes?: Record<string, boolean | number | string>
) => void;

export interface Diagnostics {
  captureException: (
    error: Error,
    context?: {
      fingerprint?: string[];
      level?: 'fatal' | 'error' | 'warning' | 'log' | 'info' | 'debug';
      tags?: Record<string, string>;
    }
  ) => void;
  logger: {error: Log; warn?: Log};
}

const defaultDiagnostics: Diagnostics = {
  captureException: () => {},
  logger: {error: () => {}},
};

const DiagnosticsContext = createContext(defaultDiagnostics);

export const DiagnosticsContextProvider = DiagnosticsContext.Provider;
export const useDiagnostics = () => useContext(DiagnosticsContext);
