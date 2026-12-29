/* SoAI - File and directory tool activity header previews [frontend/assets/ts/features/chat/message/messageview/inlineToolFileHeaderPreview.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { optionalTrimmedString } from '@core/types/payloadValueReaders.ts';
import { isJsonArray } from '@core/types/jsonValues.ts';
import { middleEllipsisText } from '@core/primitives/text.ts';
import { directoryHeaderPath, distinguishFileHeaderName, fileHeaderName } from '@features/chat/toolactivity/fileHeaderPreview.ts';
import { resolvePayloadRecord, tryExtractRecord } from '@features/chat/toolactivity/payloadReaders.ts';
import { resolveApplyPatchHeaderPreview } from '@features/chat/message/messageview/applyPatchHeaderPreview.ts';
import type { InlineToolActivitySegment } from '@features/chat/message/messageview/types.ts';

const SINGLE_FILE_TOOLS: ReadonlySet<string> = new Set(['read_file', 'write_file', 'replace_in_file', 'read_image', 'read_audio', 'read_video', 'read_document', 'convert_file']);

const resolveInlineToolFileHeaderPreview = (segment: InlineToolActivitySegment, toolLeafName: string): string | null => {
    if (toolLeafName === 'apply_patch') return resolveApplyPatchHeaderPreview(segment);
    if (!SINGLE_FILE_TOOLS.has(toolLeafName) && !['list_dir', 'grep_files', 'glob_files', 'browser_upload_file', 'skill_read', 'skill_materialize'].includes(toolLeafName)) return null;
    const argumentsRecord = resolvePayloadRecord(segment.inputArguments);
    if (toolLeafName === 'list_dir') {
        const result = tryExtractRecord(segment.result);
        const path = optionalTrimmedString(result?.['path']) ?? optionalTrimmedString(argumentsRecord?.['path']);
        return path ? directoryHeaderPath(path) : '';
    }
    if (toolLeafName === 'skill_read' || toolLeafName === 'skill_materialize') {
        const result = tryExtractRecord(segment.result);
        const path = optionalTrimmedString(argumentsRecord?.['path']);
        const skillName = optionalTrimmedString(result?.['skill_name']);
        const parts: string[] = [];
        if (skillName) parts.push(middleEllipsisText(skillName, 80));
        if (path) parts.push(directoryHeaderPath(path));
        return parts.join(' - ');
    }
    if (argumentsRecord === null) return null;
    if (toolLeafName === 'grep_files' || toolLeafName === 'glob_files') {
        const pattern = optionalTrimmedString(argumentsRecord['pattern']);
        const scope = optionalTrimmedString(argumentsRecord['path']);
        if (!pattern) return null;
        return scope ? `${middleEllipsisText(pattern, 80)} · ${directoryHeaderPath(scope)}` : middleEllipsisText(pattern, 80);
    }
    if (toolLeafName === 'browser_upload_file') {
        const filenames = argumentsRecord['filenames'];
        if (!isJsonArray(filenames)) return null;
        const paths: string[] = [];
        for (const value of filenames) {
            const path = optionalTrimmedString(value);
            if (path === null) return null;
            paths.push(path);
        }
        const first = paths[0];
        if (!first) return null;
        const suffix = paths.length > 1 ? ` +${String(paths.length - 1)}` : '';
        return `${distinguishFileHeaderName(first, paths)}${suffix}`;
    }
    const path = optionalTrimmedString(argumentsRecord['file_path']);
    if (!path || path.includes('://') || optionalTrimmedString(argumentsRecord['url']) !== null) return null;
    if (toolLeafName === 'convert_file') {
        const result = segment.status === 'completed' ? tryExtractRecord(segment.result) : null;
        const destination = segment.status === 'completed' && result?.['status'] === 'completed' ? optionalTrimmedString(result['file_path']) : null;
        const target = optionalTrimmedString(argumentsRecord['target_format']);
        if (destination) return `${fileHeaderName(path)} → ${fileHeaderName(destination)}`;
        if (target) return `${fileHeaderName(path)} → ${middleEllipsisText(target.toUpperCase(), 80)}`;
    }
    return fileHeaderName(path);
};

export { resolveInlineToolFileHeaderPreview };
