import {Navigate, useLocation} from 'react-router';

export default function LegacyStoriesRedirect() {
  const location = useLocation();

  return (
    <Navigate
      replace
      to={{
        pathname: location.pathname.replace(
          /^(\/organizations\/[^/]+)?\/stories(?=\/|$)/,
          '$1/scraps'
        ),
        search: location.search,
        hash: location.hash,
      }}
    />
  );
}
