import {createContext} from 'react';

import type {
  IntegrationProvider,
  IntegrationType,
  OrganizationIntegration,
} from 'sentry/types/integrations';
import type {AddIntegrationParams} from 'sentry/utils/integrations/useAddIntegration';

type IntegrationContextProps = {
  analyticsParams: NonNullable<AddIntegrationParams['analyticsParams']>;
  installStatus: string;
  provider: IntegrationProvider;
  type: IntegrationType;
  /** Loaded workspaces for choosing a single upgrade on a deep link. */
  configurations?: OrganizationIntegration[];
  /** Passed to the install flow, e.g. to open it inside a modal that's already open. */
  modalParams?: AddIntegrationParams['modalParams'];
  onAddIntegration?: () => void;
  /**
   * When true, the "%s added" success toast is not shown on install.
   * Use when the surrounding UI already communicates the connected state.
   */
  suppressSuccessMessage?: boolean;
};

export const IntegrationContext = createContext<IntegrationContextProps | undefined>(
  undefined
);
