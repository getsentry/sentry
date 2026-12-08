import {useEffect} from 'react';

import {replaceRouterParams} from 'sentry/utils/replaceRouterParams';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useParams} from 'sentry/utils/useParams';

type Props = {
  to: string;
  /**
   * History state for the target entry.
   */
  state?: unknown;
};

/**
 * Like react-router v4+'s <Redirect to="path/" />, this component allows
 * redirects to be declarative.
 */
export function Redirect({to, state}: Props) {
  const navigate = useNavigate();
  const params = useParams();
  const resolvedTo = replaceRouterParams(to, params);

  // Redirect on mount.
  useEffect(() => {
    navigate(resolvedTo, {replace: true, state});
  }, [navigate, resolvedTo, state]);

  return null;
}
