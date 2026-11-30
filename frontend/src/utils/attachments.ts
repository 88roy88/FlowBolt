// Mirrors the backend: UPLOAD_MAX_ATTACHMENT_BYTES, UPLOAD_MAX_IMAGE_BYTES and MAX_ATTACHMENTS_PER_MESSAGE.
export const MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024;
export const MAX_IMAGE_BYTES = 3 * 1024 * 1024;
export const MAX_ATTACHMENTS = 10;
// Models downscale anything larger, so sending more only costs upload time and tokens.
const MAX_IMAGE_EDGE = 1568;

export type AttachmentKind = 'image' | 'pdf' | 'text';

const IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp']);
const TEXT_TYPES = new Set(['text/plain', 'text/csv', 'text/markdown', 'text/tab-separated-values', 'application/json']);
// Browsers leave File.type empty for some of these (notably .md).
const TEXT_EXTENSIONS = new Set(['txt', 'csv', 'md', 'tsv', 'json']);

export const ATTACHMENT_ACCEPT = [...IMAGE_TYPES, 'application/pdf', ...TEXT_TYPES, ...[...TEXT_EXTENSIONS].map((e) => `.${e}`)].join(',');

export function attachmentKind(contentType: string, name: string): AttachmentKind | null {
  if (IMAGE_TYPES.has(contentType)) return 'image';
  if (contentType === 'application/pdf') return 'pdf';
  if (TEXT_TYPES.has(contentType)) return 'text';
  const extension = name.split('.').pop()?.toLowerCase() ?? '';
  return !contentType && TEXT_EXTENSIONS.has(extension) ? 'text' : null;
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

export async function prepareImage(file: File): Promise<PreparedImage> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, MAX_IMAGE_EDGE / Math.max(bitmap.width, bitmap.height));
  // Small images are fine as they are, and GIFs under the limit keep their animation.
  if ((scale === 1 || file.type === 'image/gif') && file.size <= MAX_IMAGE_BYTES) {
    bitmap.close();
    return { blob: file, width: bitmap.width, height: bitmap.height };
  }
  const width = Math.round(bitmap.width * scale);
  const height = Math.round(bitmap.height * scale);
  let blob = file.type === 'image/gif' ? null : await encode(bitmap, width, height, file.type, 0.9);
  // PNG ignores the quality setting, so a large photo can stay over the limit: JPEG brings it down.
  if (!blob || blob.size > MAX_IMAGE_BYTES) blob = await encode(bitmap, width, height, 'image/jpeg', 0.85);
  bitmap.close();
  return { blob: blob ?? file, width, height };
}
