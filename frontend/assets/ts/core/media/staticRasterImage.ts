/* SoAI - Static PNG, JPEG and WebP identification from encoded bytes [frontend/assets/ts/core/media/staticRasterImage.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { throwIfAborted } from '@core/errors/abort.ts';

type StaticRasterImage = Readonly<{ mimeType: 'image/png' | 'image/jpeg' | 'image/webp'; width: number; height: number }>;

const MAX_CHUNKS = 4096;
const JPEG_FRAME_MARKERS = new Set([0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf]);
const readTag = (view: DataView, offset: number): string => String.fromCharCode(view.getUint8(offset), view.getUint8(offset + 1), view.getUint8(offset + 2), view.getUint8(offset + 3));

const readHeader = async (blob: Blob, offset: number, length: number, signal?: AbortSignal): Promise<DataView> => {
    throwIfAborted(signal);
    const bytes = await blob.slice(offset, offset + length).arrayBuffer();
    throwIfAborted(signal);
    return new DataView(bytes);
};

const readPng = async (blob: Blob, header: DataView, signal?: AbortSignal): Promise<StaticRasterImage | null> => {
    if (header.byteLength < 33 || header.getUint32(8) !== 13 || readTag(header, 12) !== 'IHDR') return null;
    const width = header.getUint32(16);
    const height = header.getUint32(20);
    let offset = 33;
    let hasPixels = false;
    for (let count = 0; count < MAX_CHUNKS && offset + 12 <= blob.size; count += 1) {
        const chunk = await readHeader(blob, offset, 8, signal);
        const length = chunk.getUint32(0);
        const type = readTag(chunk, 4);
        offset += length + 12;
        if (offset > blob.size || type === 'acTL' || type === 'fcTL' || type === 'fdAT' || type === 'IHDR') return null;
        if (type === 'IDAT' && length > 0) hasPixels = true;
        if (type === 'IEND') return hasPixels && length === 0 && offset === blob.size && width > 0 && height > 0 ? { mimeType: 'image/png', width, height } : null;
    }
    return null;
};

const readJpeg = async (blob: Blob, signal?: AbortSignal): Promise<StaticRasterImage | null> => {
    const trailer = await readHeader(blob, blob.size - 2, 2, signal);
    if (trailer.getUint16(0) !== 0xffd9) return null;
    let frame: StaticRasterImage | null = null;
    let offset = 2;
    for (let count = 0; count < MAX_CHUNKS && offset + 4 <= blob.size - 2; count += 1) {
        const segment = await readHeader(blob, offset, 10, signal);
        if (segment.getUint8(0) !== 0xff) return null;
        const marker = segment.getUint8(1);
        if (marker === 0xff) {
            offset += 1;
            continue;
        }
        const length = segment.getUint16(2);
        if (length < 2 || offset + length + 2 > blob.size - 2) return null;
        if (marker === 0xe2 && length >= 6 && readTag(segment, 4) === 'MPF\0') return null;
        if (marker === 0xda) return frame;
        if (JPEG_FRAME_MARKERS.has(marker)) {
            if (frame || length < 8) return null;
            const height = segment.getUint16(5);
            const width = segment.getUint16(7);
            if (width === 0 || height === 0) return null;
            frame = { mimeType: 'image/jpeg', width, height };
        }
        offset += length + 2;
    }
    return null;
};

const readWebpFrame = (chunk: DataView, type: string, length: number): StaticRasterImage | null => {
    if (type === 'VP8 ' && length >= 10 && chunk.getUint8(11) === 0x9d && chunk.getUint8(12) === 0x01 && chunk.getUint8(13) === 0x2a) {
        return { mimeType: 'image/webp', width: chunk.getUint16(14, true) & 0x3fff, height: chunk.getUint16(16, true) & 0x3fff };
    }
    if (type !== 'VP8L' || length < 5 || chunk.getUint8(8) !== 0x2f) return null;
    const geometry = chunk.getUint32(9, true);
    return { mimeType: 'image/webp', width: (geometry & 0x3fff) + 1, height: ((geometry >>> 14) & 0x3fff) + 1 };
};

const readWebp = async (blob: Blob, header: DataView, signal?: AbortSignal): Promise<StaticRasterImage | null> => {
    if (header.getUint32(4, true) + 8 !== blob.size || readTag(header, 8) !== 'WEBP') return null;
    let frame: StaticRasterImage | null = null;
    let offset = 12;
    for (let count = 0; count < MAX_CHUNKS && offset + 8 <= blob.size; count += 1) {
        const chunk = await readHeader(blob, offset, 18, signal);
        const length = chunk.getUint32(4, true);
        const type = readTag(chunk, 0);
        offset += 8 + length + (length % 2);
        if (offset > blob.size || type === 'ANIM' || type === 'ANMF') return null;
        if (type === 'VP8X' && (length !== 10 || (chunk.getUint8(8) & 0x02) !== 0)) return null;
        if (type === 'VP8 ' || type === 'VP8L') {
            if (frame) return null;
            frame = readWebpFrame(chunk, type, length);
            if (!frame?.width || !frame.height) return null;
        }
        if (offset === blob.size) return frame;
    }
    return null;
};

const identifyStaticRasterImage = async (blob: Blob, signal?: AbortSignal): Promise<StaticRasterImage | null> => {
    const header = await readHeader(blob, 0, 33, signal);
    if (header.byteLength < 12) return null;
    if (header.getUint32(0) === 0x89504e47 && header.getUint32(4) === 0x0d0a1a0a) return await readPng(blob, header, signal);
    if (header.getUint16(0) === 0xffd8) return await readJpeg(blob, signal);
    if (readTag(header, 0) === 'RIFF') return await readWebp(blob, header, signal);
    return null;
};

export { identifyStaticRasterImage };
export type { StaticRasterImage };
