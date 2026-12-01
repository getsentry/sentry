import {useEffect} from 'react';

import {useDetectorFormContext} from 'sentry/views/detectors/components/forms/context';

export function useSetAutomaticName(
  generatedName: string | null,
  setName: (name: string) => void
) {
  const {getHasSetDetectorName, detector} = useDetectorFormContext();

  useEffect(() => {
    if (generatedName && !detector && !getHasSetDetectorName()) {
      setName(generatedName);
    }
  }, [generatedName, setName, detector, getHasSetDetectorName]);
}
