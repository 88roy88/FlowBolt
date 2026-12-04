import type { ChatAttachment } from '../types';
import { uploadAttachment } from './api';
import type { AttachmentConfig, AttachmentKind } from '../utils/attachments';

export interface PendingAttachment {
  localId: string;
  name: string;
  kind: AttachmentKind;
  isDocument: boolean;
  previewUrl: string | null;
  status: 'uploading' | 'ready' | 'failed';
  progress: number;
  upload?: ChatAttachment;
  truncatedAt?: number;
  noText?: boolean;
}

export class AttachmentTooLarge extends Error {
  constructor(readonly fileName: string, readonly limitBytes: number) {
    super(`${fileName} is larger than ${limitBytes} bytes`);
  }
}

export function dropAttachments(attachments: PendingAttachment[]): [] {
  for (const a of attachments) if (a.previewUrl) URL.revokeObjectURL(a.previewUrl);
  return [];
}

export async function uploadPendingAttachment(
  projectId: string,
  file: File,
  pending: PendingAttachment,
  config: AttachmentConfig,
  update: (patch: Partial<PendingAttachment>) => void,
): Promise<void> {
  try {
    // Documents are cut after extraction, so the server says whether they were.
    if (pending.kind === 'text' && !pending.isDocument && (await file.text()).length > config.max_attachment_text_chars) {
      update({ truncatedAt: config.max_attachment_text_chars });
    }
    const limit = pending.kind === 'image' ? config.upload_max_image_bytes : config.upload_max_attachment_bytes;
    if (file.size > limit) {
      throw new AttachmentTooLarge(file.name, limit);
    }
    const upload = await uploadAttachment(projectId, file, {
      name: file.name,
      onProgress: (progress) => update({ progress }),
    });
    update({
      status: 'ready',
      progress: 1,
      upload,
      ...(upload.text_truncated ? { truncatedAt: config.max_attachment_text_chars } : {}),
      noText: upload.no_text === true,
    });
  } catch (err) {
    update({ status: 'failed' });
    throw err;
  }
}
