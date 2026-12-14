import {createContext, useContext, useMemo} from 'react';
import * as Sentry from '@sentry/react';
import {createLoader, parseAsString} from 'nuqs';

import type {Frame} from 'sentry/utils/profiling/frame';
import type {ProfileGroup} from 'sentry/utils/profiling/profile/importProfile';
import {importProfile} from 'sentry/utils/profiling/profile/importProfile';

const loadThreadIdParams = createLoader({tid: parseAsString});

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
  const profileGroup = useMemo(() => {
    if (!input) {
      return LOADING_PROFILE_GROUP;
    }

    const {tid} = loadThreadIdParams(window.location.search);

    try {
      return importProfile(input, traceID, tid, type, frameFilter);
    } catch (err) {
      Sentry.captureException(err);
      return LOADING_PROFILE_GROUP;
    }
  }, [input, traceID, type, frameFilter]);

  return <ProfileGroupContext value={profileGroup}>{children}</ProfileGroupContext>;
}
