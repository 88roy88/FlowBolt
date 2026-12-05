import { describe, it, expect, vi, beforeEach } from 'vitest';
import { useChatStore } from '../chat';
import { handleVersionMessage } from '../version';
import type { ChatAttachment, WSMessage } from '../../types';

vi.mock('../files', () => ({
  useFilesStore: {
    getState: () => ({ openFiles: new Map(), loadFileTree: vi.fn(), refreshOpenFiles: vi.fn(), saveVersion: 0 }),
  },
}));

vi.mock('../session', () => ({
  useSessionStore: {
    getState: () => ({ projectId: 'proj-1', currentProject: { id: 'proj-1' } }),
  },
}));

vi.mock('../agentAlivePoll', () => ({
  startAgentAlivePolling: vi.fn(),
  stopAgentAlivePolling: vi.fn(),
}));

vi.mock('../../utils/notifications', () => ({ requestPermissionIfNeeded: vi.fn() }));

vi.mock('i18next', () => ({
  default: { t: (key: string, options?: object) => `${key} ${JSON.stringify(options ?? {})}` },
}));

const uploadAttachment = vi.fn();
vi.mock('../../services/api', () => ({
  fetchModels: vi.fn(),
  fetchDefaultModel: vi.fn(),
  fetchAgentEvents: vi.fn(),
  updateProjectModel: vi.fn(() => Promise.resolve()),
  uploadAttachment: (...args: unknown[]) => uploadAttachment(...args),
}));

const socketSend = vi.fn();
vi.mock('../../services/websocket', () => ({
  getChatSocket: () => ({ send: socketSend, onMessage: vi.fn(), offMessage: vi.fn() }),
}));

const LIMITS = { upload_max_attachment_bytes: 20_000_000, upload_max_image_bytes: 3_000_000, max_attachments_per_message: 10, max_attachment_text_chars: 5,
  attachment_image_types: ['image/png'], attachment_text_extensions: ['csv', 'ts'], attachment_document_extensions: ['pdf'] };
const SHOT: ChatAttachment = { id: 'up-1', name: 'shot.png', content_type: 'image/png', width: 800, height: 600 };

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (err: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe('chat attachments', () => {
  beforeEach(() => {
    URL.createObjectURL = vi.fn(() => 'blob:preview');
    URL.revokeObjectURL = vi.fn();
    useChatStore.setState({
      messages: [],
      pendingAttachments: [],
      error: null,
      draft: '',
      models: [{ id: 'vision', name: 'Vision', provider: 'p', supports_vision: true }],
      selectedModel: 'vision',
    });
    uploadAttachment.mockReset();
    socketSend.mockClear();
  });

  it('uploads an image, then sends its id with the message and clears the chips', async () => {
    const upload = deferred<ChatAttachment>();
    uploadAttachment.mockReturnValue(upload.promise);

    useChatStore.getState().addAttachments([new File(['png'], 'shot.png', { type: 'image/png' })], LIMITS);
    await flush();
    expect(useChatStore.getState().pendingAttachments).toMatchObject([{ name: 'shot.png', status: 'uploading' }]);
    expect(uploadAttachment).toHaveBeenCalledWith(
      'proj-1', expect.any(File), expect.objectContaining({ name: 'shot.png' }),
    );

    upload.resolve(SHOT);
    await flush();
    expect(useChatStore.getState().pendingAttachments).toMatchObject([{ status: 'ready', upload: SHOT }]);

    useChatStore.getState().sendMessage('match this');
    expect(socketSend).toHaveBeenCalledWith(expect.objectContaining({ content: 'match this', attachmentIds: ['up-1'] }));
    expect(useChatStore.getState().messages[0].attachments).toEqual([SHOT]);
    expect(useChatStore.getState().pendingAttachments).toEqual([]);
  });

  it('gives the attachments back when the turn is refused', async () => {
    uploadAttachment.mockResolvedValue(SHOT);
    useChatStore.getState().addAttachments([new File(['png'], 'shot.png', { type: 'image/png' })], LIMITS);
    await flush();

    useChatStore.getState().sendMessage('match this');
    handleVersionMessage({ type: 'error', message: 'nope' } as unknown as WSMessage);

    expect(useChatStore.getState().messages).toEqual([]);
    expect(useChatStore.getState().pendingAttachments).toMatchObject([{ status: 'ready', upload: SHOT }]);
  });

  it('marks a failed upload and reports it', async () => {
    uploadAttachment.mockRejectedValue(new Error('boom'));

    useChatStore.getState().addAttachments([new File(['a,b'], 'data.csv', { type: 'text/csv' })], LIMITS);
    await flush();

    expect(useChatStore.getState().pendingAttachments).toMatchObject([{ name: 'data.csv', status: 'failed' }]);
    expect(useChatStore.getState().error).toContain('data.csv');
  });

  it('refuses unsupported files, and images when the model has no vision', () => {
    useChatStore.setState({ models: [{ id: 'text', name: 'Text', provider: 'p', supports_vision: false }], selectedModel: 'text' });

    useChatStore.getState().addAttachments([new File(['x'], 'page.html', { type: 'text/html' })], LIMITS);
    expect(useChatStore.getState().error).toContain('page.html');

    useChatStore.getState().addAttachments([new File(['png'], 'shot.png', { type: 'image/png' })], LIMITS);
    expect(useChatStore.getState().error).toContain('chat.attachment.noVision');

    expect(useChatStore.getState().pendingAttachments).toEqual([]);
    expect(uploadAttachment).not.toHaveBeenCalled();
  });

  it('flags a text file the server says was cut, and not a short one', async () => {
    uploadAttachment.mockImplementation((_projectId: string, _file: File, { name }: { name: string }) =>
      Promise.resolve({ ...SHOT, id: name, name, content_type: 'text/csv', text_truncated: name === 'long.csv' }));

    useChatStore.getState().addAttachments([
      new File(['a,b,c,d,e,f'], 'long.csv', { type: 'text/csv' }),
      new File(['a,b'], 'short.csv', { type: 'text/csv' }),
    ], LIMITS);
    await flush();

    const [long, short] = useChatStore.getState().pendingAttachments;
    expect(long).toMatchObject({ name: 'long.csv', status: 'ready', truncatedAt: 5 });
    expect(short).toMatchObject({ name: 'short.csv', status: 'ready' });
    expect(short.truncatedAt).toBeUndefined();
  });

  it('treats a PDF as a document and takes its truncation and no-text flags from the upload', async () => {
    uploadAttachment.mockResolvedValueOnce({ ...SHOT, id: 'up-4', name: 'long.pdf', content_type: 'application/pdf', text_truncated: true });
    uploadAttachment.mockResolvedValueOnce({ ...SHOT, id: 'up-5', name: 'scan.pdf', content_type: 'application/pdf', no_text: true });

    useChatStore.getState().addAttachments([
      new File(['%PDF'], 'long.pdf', { type: 'application/pdf' }),
      new File(['%PDF'], 'scan.pdf', { type: 'application/pdf' }),
    ], LIMITS);
    await flush();

    const [long, scan] = useChatStore.getState().pendingAttachments;
    expect(long).toMatchObject({ kind: 'text', isDocument: true, status: 'ready', truncatedAt: 5, noText: false });
    expect(scan).toMatchObject({ isDocument: true, status: 'ready', noText: true });
    expect(scan.truncatedAt).toBeUndefined();
  });

  it('does not treat plain text files as documents', async () => {
    uploadAttachment.mockResolvedValue({ ...SHOT, id: 'up-6', name: 'a.csv', content_type: 'text/csv' });

    useChatStore.getState().addAttachments([new File(['a,b'], 'a.csv', { type: 'text/csv' })], LIMITS);
    await flush();

    expect(useChatStore.getState().pendingAttachments[0].isDocument).toBe(false);
  });

  it('treats code files as text by their extension, whatever type the browser reports', async () => {
    uploadAttachment.mockResolvedValue({ ...SHOT, id: 'up-3', name: 'App.ts', content_type: 'text/plain' });

    useChatStore.getState().addAttachments([new File(['const a = 1'], 'App.ts', { type: 'video/mp2t' })], LIMITS);
    await flush();

    expect(useChatStore.getState().pendingAttachments).toMatchObject([{ name: 'App.ts', kind: 'text', status: 'ready' }]);
  });
});
