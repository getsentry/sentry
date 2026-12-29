import {DiffCodeBlock} from './diffCodeBlock';

const GIT_DIFF = `diff --git a/src/session.ts b/src/session.ts
--- a/src/session.ts
+++ b/src/session.ts
@@ -10,5 +10,6 @@ export function isExpired(session: Session) {
   const now = Date.now();

-  return session.expiresAt < now;
+  // Clocks can drift by a few seconds between hosts.
+  return session.expiresAt + CLOCK_SKEW_MS < now;
 }
diff --git a/src/constants.ts b/src/constants.ts
new file mode 100644
--- /dev/null
+++ b/src/constants.ts
@@ -0,0 +1 @@
+export const CLOCK_SKEW_MS = 5_000;`;

const DIFF_WITHOUT_HEADERS = `+import {createPortal} from 'react-dom';
...
   triggerId?: string;

+  usePortal?: boolean;
-  inline?: boolean;
 }`;

describe('DiffCodeBlock', () => {
  it.snapshot('git diff', () => <DiffCodeBlock diff={GIT_DIFF} fallback={null} />);

  it.snapshot('diff without headers', () => (
    <DiffCodeBlock diff={DIFF_WITHOUT_HEADERS} fallback={null} />
  ));
});
