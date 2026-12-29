/* SoAI - Chat tool preview omission markers [frontend/assets/ts/core/chat/toolPreviewOmission.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isNonNegativeInteger, isString } from '@core/typeGuards.ts';
import { isJsonObject, type JsonValue } from '@core/types/jsonValues.ts';

type ToolPreviewRecord = Readonly<Record<string, JsonValue | null | undefined>>;

interface ToolPreviewSequencePartition {
    readonly items: ReadonlyArray<JsonValue | null>;
    readonly omittedCount: number;
}

const TOOL_PREVIEW_LIMIT_RECORD_FIELD_COUNT = 3;
const TOOL_PREVIEW_SEQUENCE_OMISSION_REASONS: ReadonlySet<string> = new Set<string>(['max_sequence_items_exceeded', 'max_depth_exceeded']);
const TOOL_PREVIEW_SUMMARY_OMISSION_REASON = 'serialized_preview_too_large';

const readToolPreviewSequenceOmissionCount = (value: JsonValue | null | undefined): number | null => {
    if (!isJsonObject(value) || Object.keys(value).length !== TOOL_PREVIEW_LIMIT_RECORD_FIELD_COUNT || value['preview_omitted'] !== true) {
        return null;
    }
    const reason = value['preview_omission_reason'];
    const omittedCount = value['preview_total_count'];
    if (!isString(reason) || !TOOL_PREVIEW_SEQUENCE_OMISSION_REASONS.has(reason) || !isNonNegativeInteger(omittedCount)) {
        return null;
    }
    return omittedCount;
};

const partitionToolPreviewSequence = (values: ReadonlyArray<JsonValue | null>): ToolPreviewSequencePartition => {
    const omittedCount = readToolPreviewSequenceOmissionCount(values[values.length - 1]);
    if (omittedCount === null) {
        return { items: values, omittedCount: 0 };
    }
    return { items: values.slice(0, -1), omittedCount };
};

const isToolPreviewOmissionSummary = (record: ToolPreviewRecord): boolean => {
    return record['preview_omitted'] === true && record['preview_omission_reason'] === TOOL_PREVIEW_SUMMARY_OMISSION_REASON && isNonNegativeInteger(record['preview_total_chars']);
};

const readToolPreviewStringTotalLength = (record: ToolPreviewRecord, fieldName: string): number | null => {
    if (record[`${fieldName}_is_truncated`] !== true) {
        return null;
    }
    const totalLength = record[`${fieldName}_total_chars`];
    return isNonNegativeInteger(totalLength) ? totalLength : null;
};

export { isToolPreviewOmissionSummary, partitionToolPreviewSequence, readToolPreviewStringTotalLength };
export type { ToolPreviewSequencePartition };
