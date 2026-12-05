import type { ClientConfig } from '../services/api';

export type AttachmentConfig = Pick<
  ClientConfig,
  | 'upload_max_attachment_bytes'
  | 'upload_max_image_bytes'
  | 'max_attachments_per_message'
  | 'max_attachment_text_chars'
  | 'attachment_image_types'
  | 'attachment_text_extensions'
>;

export type AttachmentKind = 'image' | 'text';

export function attachmentAccept(config: AttachmentConfig): string {
  return [...config.attachment_image_types, ...config.attachment_text_extensions.map((e) => `.${e}`)].join(',');
}

export function attachmentKind(file: File, config: AttachmentConfig): AttachmentKind | null {
  if (config.attachment_image_types.includes(file.type)) return 'image';
  const extension = file.name.includes('.') ? file.name.split('.').pop()!.toLowerCase() : '';
  return config.attachment_text_extensions.includes(extension) ? 'text' : null;
}
