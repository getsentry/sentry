import {createContext, useContext} from 'react';

import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';

export type TransactionSummaryContext = {
  organization: Organization;
  projectId: string;
  projects: Project[];
  setError: React.Dispatch<React.SetStateAction<string | undefined>>;
  transactionName: string;
};

export const TransactionSummaryContext = createContext<TransactionSummaryContext | null>(
  null
);

export const useTransactionSummaryContext = (): TransactionSummaryContext => {
  const context = useContext(TransactionSummaryContext);
  if (!context) {
    throw new Error(
      'useTransactionSummaryContext must be used within a TransactionSummaryContext.Provider'
    );
  }
  return context;
};
