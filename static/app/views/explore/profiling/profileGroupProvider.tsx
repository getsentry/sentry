import {createContext, useContext, useMemo, useState} from 'react';
import * as Sentry from '@sentry/react';
import {parseAsString, useQueryState} from 'nuqs';

import type {Frame} from 'sentry/utils/profiling/frame';
import type {ProfileGroup} from 'sentry/utils/profiling/profile/importProfile';
import {importProfile} from 'sentry/utils/profiling/profile/importProfile';

type ProfileGroupContextValue = ProfileGroup;
const ProfileGroupContext = createContext<ProfileGroupContextValue | null>(null);

export function useProfileGroup(): ProfileGroup {
  const context = useContext(ProfileGroupContext);
  if (!context) {
    throw new Error('useProfileGroup was called outside of ProfileGroupProvider');
  }
  return context;
}

export const LOADING_PROFILE_GROUP: Readonly<ProfileGroup> = {
  name: 'Loading',
  activeProfileIndex: 0,
  transactionID: null,
  metadata: {},
  measurements: {},
  traceID: '',
  profiles: [],
  type: 'loading',
};

interface ProfileGroupProviderProps {
  children: React.ReactNode;
  input: Readonly<Profiling.ProfileInput> | null;
  traceID: string;
  type: 'flamegraph' | 'flamechart';
  frameFilter?: (frame: Frame) => boolean;
}

export function ProfileGroupProvider({
  children,
  frameFilter,
  input,
  traceID,
  type,
}: ProfileGroupProviderProps) {
  const [tid] = useQueryState('tid', parseAsString);
  const [importArgs, setImportArgs] = useState({
    frameFilter,
    input,
    threadId: tid,
    traceID,
    type,
  });

  if (
    importArgs.frameFilter !== frameFilter ||
    importArgs.input !== input ||
    importArgs.traceID !== traceID ||
    importArgs.type !== type
  ) {
    setImportArgs({frameFilter, input, threadId: tid, traceID, type});
  }

  const profileGroup = useMemo(() => {
    if (!importArgs.input) {
      return LOADING_PROFILE_GROUP;
    }

    try {
      return importProfile(
        importArgs.input,
        importArgs.traceID,
        importArgs.threadId,
        importArgs.type,
        importArgs.frameFilter
      );
    } catch (err) {
      Sentry.captureException(err);
      return LOADING_PROFILE_GROUP;
    }
  }, [importArgs]);

  return <ProfileGroupContext value={profileGroup}>{children}</ProfileGroupContext>;
}
