import type { ChatAttachment } from '../types';
import { uploadAttachment } from './api';
import { prepareImage, type AttachmentConfig, type AttachmentKind } from '../utils/attachments';

export interface PendingAttachment {
  localId: string;
  name: string;
  kind: AttachmentKind;
  previewUrl: string | null;
  status: 'uploading' | 'ready' | 'failed';
  progress: number;
  upload?: ChatAttachment;
  /** Set for a text file longer than this: only that many characters reach the model. */
  truncatedAt?: number;
}

export class AttachmentTooLarge extends Error {
  constructor(readonly fileName: string, readonly limitBytes: number) {
    super(`${fileName} is larger than ${limitBytes} bytes`);
  }
}

/** Frees the chips' image previews; returns the empty list to store. */
export function dropAttachments(attachments: PendingAttachment[]): [] {
  for (const a of attachments) if (a.previewUrl) URL.revokeObjectURL(a.previewUrl);
  return [];
}

export async function uploadPending(
  projectId: string,
  file: File,
  pending: PendingAttachment,
  config: AttachmentConfig,
  update: (patch: Partial<PendingAttachment>) => void,
): Promise<void> {
  try {
    if (pending.kind === 'text' && (await file.text()).length > config.max_attachment_text_chars) {
      update({ truncatedAt: config.max_attachment_text_chars });
    }
    const limit = pending.kind === 'image' ? config.upload_max_image_bytes : config.upload_max_attachment_bytes;
    const prepared = pending.kind === 'image'
      ? await prepareImage(file, limit, config.upload_image_max_pixels)
      : { blob: file, width: undefined, height: undefined };
    if (prepared.blob.size > limit) {
      throw new AttachmentTooLarge(file.name, limit);
    }
    const upload = await uploadAttachment(projectId, prepared.blob, {
      name: file.name,
      width: prepared.width,
      height: prepared.height,
      onProgress: (progress) => update({ progress }),
    });
    update({ status: 'ready', progress: 1, upload });
  } catch (err) {
    update({ status: 'failed' });
    throw err;
  }
}
