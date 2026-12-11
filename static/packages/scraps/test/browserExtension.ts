/**
 * Appends a node to the body, as password managers do for their prompts, and
 * waits for MutationObservers to see it. The caller removes the node.
 */
export async function addBrowserExtensionNode() {
  const node = document.createElement('password-manager-prompt');
  document.body.append(node);
  // MutationObserver callbacks run after the current task.
  await new Promise(resolve => setTimeout(resolve, 0));
  return node;
}
