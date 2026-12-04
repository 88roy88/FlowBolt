import type { ClientConfig } from '../services/api';

export type AttachmentConfig = Pick<
  ClientConfig,
  | 'upload_max_attachment_bytes'
  | 'upload_max_image_bytes'
  | 'max_attachments_per_message'
  | 'max_attachment_text_chars'
  | 'attachment_image_types'
  | 'attachment_text_extensions'
  | 'attachment_document_extensions'
>;

export type AttachmentKind = 'image' | 'text';

export function attachmentAccept(config: AttachmentConfig): string {
  const extensions = [...config.attachment_text_extensions, ...config.attachment_document_extensions];
  return [...config.attachment_image_types, ...extensions.map((e) => `.${e}`)].join(',');
}

function extensionOf(name: string): string {
  return name.includes('.') ? name.split('.').pop()!.toLowerCase() : '';
}

/** PDFs, DOCX and PPTX: the model gets their extracted text, not their design. */
export function isDocument(name: string, config: Pick<AttachmentConfig, 'attachment_document_extensions'>): boolean {
  return config.attachment_document_extensions.includes(extensionOf(name));
}

export function attachmentKind(file: File, config: AttachmentConfig): AttachmentKind | null {
  if (config.attachment_image_types.includes(file.type)) return 'image';
  const extension = extensionOf(file.name);
  const isText = config.attachment_text_extensions.includes(extension) || isDocument(file.name, config);
  return isText ? 'text' : null;
}
