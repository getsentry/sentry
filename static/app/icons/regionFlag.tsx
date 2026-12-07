import eu from 'sentry-images/circle-flags/eu.svg';
import us from 'sentry-images/circle-flags/us.svg';

// Artwork from https://github.com/HatScripts/circle-flags (MIT).
const flags = {eu, us};

export function RegionFlag({region}: {region: keyof typeof flags}) {
  return <img src={flags[region]} alt="" width={16} height={16} />;
}
