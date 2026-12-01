import type { ClientConfig } from '../services/api';

export type AttachmentConfig = Pick<
  ClientConfig,
  | 'upload_max_attachment_bytes'
  | 'upload_max_image_bytes'
  | 'upload_image_max_pixels'
  | 'max_attachments_per_message'
  | 'max_attachment_text_chars'
  | 'attachment_image_types'
  | 'attachment_text_extensions'
>;

export type AttachmentKind = 'image' | 'text';

export function attachmentAccept(config: AttachmentConfig): string {
  return [...config.attachment_image_types, ...config.attachment_text_extensions.map((e) => `.${e}`)].join(',');
}

// Text files go by extension: browsers report code inconsistently (.ts as video/mp2t, .js as text/javascript).
export function attachmentKind(file: File, config: AttachmentConfig): AttachmentKind | null {
  if (config.attachment_image_types.includes(file.type)) return 'image';
  const extension = file.name.includes('.') ? file.name.split('.').pop()!.toLowerCase() : '';
  return config.attachment_text_extensions.includes(extension) ? 'text' : null;
}

export interface PreparedImage {
  blob: Blob;
  width: number;
  height: number;
}

function encode(bitmap: ImageBitmap, width: number, height: number, type: string, quality: number): Promise<Blob | null> {
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d')!;
  if (type === 'image/jpeg') {
    // JPEG has no transparency; without this, transparent areas turn black.
    context.fillStyle = '#fff';
    context.fillRect(0, 0, width, height);
  }
  context.drawImage(bitmap, 0, 0, width, height);
  return new Promise((resolve) => canvas.toBlob(resolve, type, quality));
}

// Models downscale anything larger than maxPixels, so sending more only costs upload time and tokens.
export async function prepareImage(file: File, maxBytes: number, maxPixels: number): Promise<PreparedImage> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, Math.sqrt(maxPixels / (bitmap.width * bitmap.height)));
  // Small images are fine as they are, and GIFs under the limit keep their animation.
  if ((scale === 1 || file.type === 'image/gif') && file.size <= maxBytes) {
    bitmap.close();
    return { blob: file, width: bitmap.width, height: bitmap.height };
  }
  const width = Math.round(bitmap.width * scale);
  const height = Math.round(bitmap.height * scale);
  let blob = file.type === 'image/gif' ? null : await encode(bitmap, width, height, file.type, 0.9);
  // PNG ignores the quality setting, so a large photo can stay over the limit: JPEG brings it down.
  if (!blob || blob.size > maxBytes) blob = await encode(bitmap, width, height, 'image/jpeg', 0.85);
  bitmap.close();
  return { blob: blob ?? file, width, height };
}
