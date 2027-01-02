import { useEffect } from 'react';
import { useSessionStore } from '../stores/session';
import { useChatStore } from '../stores/chat';
import { isAwaitingUserInput } from '../stores/chatAgentState';
import { workspaceLocked } from '../stores/workspaceLock';
import { WRITE_ROLES } from '../types';
import { parseSelectedElement } from '../utils/selectedElement';
import { handleDataSourceMessage, useDataSourceActivityStore } from '../stores/dataSourceActivity';

/** Matches backend `static/preview_toolbar.js`. */
export const TOOLBAR_SOURCE = 'buildapp-toolbar';
const BUILDER_SOURCE = 'buildapp-builder';

export function usePreviewToolbarBridge() {
  const projectId = useSessionStore((s) => s.projectId);

  useEffect(() => {
    useDataSourceActivityStore.getState().reset();
    if (!projectId) return;

    function onMessage(event: MessageEvent) {
      const data = event.data;
      if (event.origin !== window.location.origin) return;
      if (!data || data.source !== TOOLBAR_SOURCE || data.projectId !== projectId) return;
      if (handleDataSourceMessage(data)) return;
      const reply = event.source as Window | null;
      if (!reply) return;
      const send = (msg: Record<string, unknown>) =>
        reply.postMessage({ source: BUILDER_SOURCE, ...msg }, window.location.origin);

      const role = useSessionStore.getState().currentProject?.role;
      const chat = useChatStore.getState();
      const hasWriteRole = !role || WRITE_ROLES.has(role);
      const unbuilt = hasWriteRole && !chat.buildCompleted;
      const canWrite = hasWriteRole && !unbuilt;

      if (data.type === 'hello') {
        send({ type: 'ready', canWrite, unbuilt, count: chat.selectedElements.length });
      } else if (data.type === 'element-picked' && canWrite) {
        const element = parseSelectedElement(data.element);
        if (!element) return;
        const added = chat.addSelectedElement({ ...element, id: crypto.randomUUID() });
        send({ type: 'count', count: useChatStore.getState().selectedElements.length, added });
      } else if (data.type === 'clear-elements' && canWrite) {
        chat.clearSelectedElements();
      } else if (data.type === 'send-prompt') {
        const content = typeof data.content === 'string' ? data.content.trim() : '';
        const count = chat.selectedElements.length;
        if (unbuilt) {
          send({ type: 'prompt-result', ok: false, reason: 'unbuilt', count });
        } else if (!canWrite) {
          send({ type: 'prompt-result', ok: false, reason: 'readonly', count });
        } else if (!content) {
          send({ type: 'prompt-result', ok: false, reason: 'empty', count });
        } else if (
          // Same gate as the chat input.
          workspaceLocked() !== null ||
          isAwaitingUserInput(chat) ||
          useSessionStore.getState().isCreating
        ) {
          send({ type: 'prompt-result', ok: false, reason: 'busy', count });
        } else {
          chat.sendMessage(content, { keepDraft: true });
          send({ type: 'prompt-result', ok: true, count: useChatStore.getState().selectedElements.length });
        }
      }
    }

    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [projectId]);
}
