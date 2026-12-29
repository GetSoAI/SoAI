/* SoAI - File identity formatting for activity headers [frontend/assets/ts/features/chat/toolactivity/fileHeaderPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { basenameVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { isAbsoluteFilesystemPath } from '@core/filePathResolution.ts';
import { middleEllipsisText, sliceUnicodeCodePoints, unicodeCodePointLength } from '@core/primitives/text.ts';

const fileHeaderName = (path: string): string => middleEllipsisText(basenameVirtualPath(path.replace(/\\/g, '/')), 80);

const directoryHeaderPath = (path: string): string => {
    const length = unicodeCodePointLength(path);
    return length > 80 ? `…${sliceUnicodeCodePoints(path, length - 79)}` : path;
};

const distinguishFileHeaderName = (path: string, paths: readonly string[]): string => {
    const parts = path.replace(/\\/g, '/').split('/').filter(Boolean);
    const candidates = paths.filter((candidate) => candidate !== path).map((candidate) => candidate.replace(/\\/g, '/').split('/').filter(Boolean).join('/'));
    for (let count = 1; count <= parts.length; count += 1) {
        const suffix = parts.slice(-count).join('/');
        if (!candidates.some((candidate) => candidate === suffix || candidate.endsWith(`/${suffix}`))) {
            return middleEllipsisText(suffix, 80);
        }
    }
    return middleEllipsisText(isAbsoluteFilesystemPath(path) ? path : `./${path}`, 80);
};

export { directoryHeaderPath, distinguishFileHeaderName, fileHeaderName };
