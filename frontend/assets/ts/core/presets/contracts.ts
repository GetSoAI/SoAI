/* SoAI - Scoped preset library record and envelope contracts [frontend/assets/ts/core/presets/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ApiQueryParameters } from '@core/api/types/request.ts';
import { isUnicodeScalarText, trimPythonWhitespace } from '@core/primitives/text.ts';
import { EPOCH_MS_MIN, isEpochMsNumber } from '@core/time/epochMs.ts';
import { assertExactRecordKeys, requireRecord } from '@core/types/payloadRecordReaders.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';

const PRESET_ID_PATTERN = /^preset_[0-9a-f]{32}$/u;
const PRESET_MAX_NAME_CODE_POINTS = 255;

type PresetSections<SectionId extends string> = Partial<Record<SectionId, JsonObject>>;

type PresetRecord<SectionId extends string> = {
    id: string;
    name: string;
    sections: PresetSections<SectionId>;
    revision: number;
    createdAtMs: number;
    modifiedAtMs: number;
    omittedSettingsCount: number;
    applicable: boolean;
};

type PresetListResponse<SectionId extends string> = {
    presets: PresetRecord<SectionId>[];
    structurallyInvalidCount: number;
};

type PresetCreateRequest<SectionId extends string> = {
    name: string;
    sections: PresetSections<SectionId>;
};

type PresetRenameRequest = {
    expectedRevision: number;
    name: string;
};

type PresetReplaceRequest<SectionId extends string> = PresetCreateRequest<SectionId> & { expectedRevision: number };

type PresetResetResponse = {
    deleted: number;
};

interface PresetSectionCodec<SectionId extends string> {
    readonly label: string;
    decode(value: JsonValue | undefined): PresetSections<SectionId>;
    serialize(sections: PresetSections<SectionId>): JsonObject;
}

interface PresetContractCodec<SectionId extends string> {
    readonly label: string;
    readonly sections: PresetSectionCodec<SectionId>;
    isNameValid(value: string): boolean;
    requireName(value: string): string;
    decodeRecord(value: JsonValue): PresetRecord<SectionId>;
    decodeList(value: JsonValue): PresetListResponse<SectionId>;
    decodeReset(value: JsonValue): PresetResetResponse;
    serializePathId(presetId: string): string;
    serializeDeleteQuery(expectedRevision: number): ApiQueryParameters;
    serializeCreate(request: PresetCreateRequest<SectionId>): JsonObject;
    serializeRename(request: PresetRenameRequest): JsonObject;
    serializeReplace(request: PresetReplaceRequest<SectionId>): JsonObject;
}

const normalizePresetName = (value: JsonValue | undefined): string | null => {
    const normalized = typeof value === 'string' ? trimPythonWhitespace(value) : '';
    return normalized.length > 0 && Array.from(normalized).length <= PRESET_MAX_NAME_CODE_POINTS && isUnicodeScalarText(normalized) ? normalized : null;
};

const createPresetContractCodec = <SectionId extends string>(sections: PresetSectionCodec<SectionId>): PresetContractCodec<SectionId> => {
    const { label } = sections;
    const requireSafeInteger = (value: JsonValue | undefined, field: string, minimum: number): number => {
        if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < minimum) throw new TypeError(`${label} ${field} must be a safe integer.`);
        return value;
    };
    const requireName = (value: JsonValue | undefined): string => {
        const normalized = normalizePresetName(value);
        if (normalized === null) throw new TypeError(`${label} name is invalid.`);
        return normalized;
    };
    const requireCanonicalName = (value: JsonValue | undefined): string => {
        if (typeof value !== 'string' || value.length === 0 || trimPythonWhitespace(value) !== value || Array.from(value).length > PRESET_MAX_NAME_CODE_POINTS || !isUnicodeScalarText(value)) throw new TypeError(`${label} name is invalid.`);
        return value;
    };
    const requireId = (value: JsonValue | undefined): string => {
        if (typeof value !== 'string' || !PRESET_ID_PATTERN.test(value)) throw new TypeError(`${label} id is invalid.`);
        return value;
    };
    const decodeRecord = (value: JsonValue): PresetRecord<SectionId> => {
        const record = requireRecord(value, label);
        assertExactRecordKeys(record, ['id', 'name', 'sections', 'revision', 'created_at_ms', 'modified_at_ms', 'omitted_settings_count', 'applicable'], label);
        const decodedSections = sections.decode(record['sections']);
        const createdAtMs = record['created_at_ms'];
        const modifiedAtMs = record['modified_at_ms'];
        if (typeof createdAtMs !== 'number' || !isEpochMsNumber(createdAtMs) || typeof modifiedAtMs !== 'number' || !isEpochMsNumber(modifiedAtMs) || modifiedAtMs < createdAtMs) throw new TypeError(`${label} timestamps must be bounded epoch values from ${String(EPOCH_MS_MIN)}.`);
        const applicable = record['applicable'];
        if (typeof applicable !== 'boolean' || applicable !== Object.keys(decodedSections).length > 0) throw new TypeError(`${label} applicability is invalid.`);
        return {
            id: requireId(record['id']),
            name: requireCanonicalName(record['name']),
            sections: decodedSections,
            revision: requireSafeInteger(record['revision'], 'revision', 1),
            createdAtMs,
            modifiedAtMs,
            omittedSettingsCount: requireSafeInteger(record['omitted_settings_count'], 'omitted settings count', 0),
            applicable
        };
    };
    const serializeCreateFields = (name: string, sectionsValue: PresetSections<SectionId>): JsonObject => {
        const serialized = sections.serialize(sectionsValue);
        if (Object.keys(serialized).length === 0) throw new TypeError(`${label} sections must be non-empty.`);
        return { name: requireName(name), sections: serialized };
    };
    return Object.freeze({
        label,
        sections,
        isNameValid: (value: string) => normalizePresetName(value) !== null,
        requireName,
        decodeRecord,
        decodeList: (value: JsonValue): PresetListResponse<SectionId> => {
            const record = requireRecord(value, `${label} list`);
            assertExactRecordKeys(record, ['presets', 'structurally_invalid_count'], `${label} list`);
            if (!Array.isArray(record['presets'])) throw new TypeError(`${label} list.presets must be an array.`);
            return { presets: record['presets'].map((preset) => decodeRecord(preset)), structurallyInvalidCount: requireSafeInteger(record['structurally_invalid_count'], 'structurally invalid count', 0) };
        },
        decodeReset: (value: JsonValue): PresetResetResponse => {
            const record = requireRecord(value, `${label} reset`);
            assertExactRecordKeys(record, ['deleted'], `${label} reset`);
            return { deleted: requireSafeInteger(record['deleted'], 'reset deleted count', 0) };
        },
        serializePathId: (presetId: string) => requireId(presetId),
        serializeDeleteQuery: (expectedRevision: number): ApiQueryParameters => ({ 'expected_revision': requireSafeInteger(expectedRevision, 'expected revision', 1) }),
        serializeCreate: (request: PresetCreateRequest<SectionId>) => serializeCreateFields(request.name, request.sections),
        serializeRename: (request: PresetRenameRequest): JsonObject => ({ 'expected_revision': requireSafeInteger(request.expectedRevision, 'expected revision', 1), name: requireName(request.name) }),
        serializeReplace: (request: PresetReplaceRequest<SectionId>): JsonObject => ({ 'expected_revision': requireSafeInteger(request.expectedRevision, 'expected revision', 1), ...serializeCreateFields(request.name, request.sections) })
    });
};

export { createPresetContractCodec };
export type { PresetContractCodec, PresetCreateRequest, PresetListResponse, PresetRecord, PresetRenameRequest, PresetReplaceRequest, PresetResetResponse, PresetSectionCodec, PresetSections };
