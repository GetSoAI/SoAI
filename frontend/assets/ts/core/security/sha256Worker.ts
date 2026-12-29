/* SoAI - Portable file digest worker [frontend/assets/ts/core/security/sha256Worker.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { sha256Hex } from '@core/security/sha256.ts';

globalThis.onmessage = ({ data }: MessageEvent<{ type: 'digest'; bytes: ArrayBuffer }>): void => {
    if (data.type !== 'digest' || !(data.bytes instanceof ArrayBuffer)) throw new TypeError('Invalid SHA-256 worker request');
    globalThis.postMessage(sha256Hex(new Uint8Array(data.bytes)));
};
globalThis.postMessage('ready');
