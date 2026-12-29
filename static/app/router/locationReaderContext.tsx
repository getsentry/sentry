import {createContext} from 'react';
import type {Location} from 'react-router';

type LocationReader = () => Pick<Location, 'pathname' | 'search'>;

export const LocationReaderContext = createContext<LocationReader>(() => window.location);
