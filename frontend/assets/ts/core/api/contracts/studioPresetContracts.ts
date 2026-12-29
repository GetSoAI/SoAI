/* SoAI - Studio preset section wire validation and codec [frontend/assets/ts/core/api/contracts/studioPresetContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isStudioOutputEncoding } from '@core/studio/deliveryEncoding.ts';
import { isStudioNoisePercent } from '@core/studio/noise.ts';
import { isStudioSeedText, STUDIO_PROMPT_MAX_CHARS } from '@core/api/contracts/studioContracts.ts';
import { STUDIO_SEED_MODES } from '@core/studio/seedModes.ts';
import { createPresetContractCodec, type PresetSections } from '@core/presets/contracts.ts';
import { cloneJsonObject } from '@core/primitives/clone.ts';
import { isUnicodeScalarText, trimPythonWhitespace } from '@core/primitives/text.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';

type StudioPresetSectionId = 'generation' | 'prompt' | 'upscale' | 'display';
type StudioPresetSections = PresetSections<StudioPresetSectionId>;
type StudioImageBackdrop = 'blurred' | 'solid' | 'checkerboard';

const STUDIO_PRESET_SECTION_IDS: readonly StudioPresetSectionId[] = ['generation', 'prompt', 'upscale', 'display'];
const STUDIO_IMAGE_BACKDROPS: readonly StudioImageBackdrop[] = ['blurred', 'solid', 'checkerboard'];
const MODEL_ID_MAX_CODE_POINTS = 256;
const SIZE_KEY_PATTERN = /^(automatic|custom|[1-9][0-9]{0,15}x[1-9][0-9]{0,15})$/u;
const MODES = ['create', 'edit', 'upscale'];
const OUTPUT_ASPECTS = ['native', 'original'];
const OVERRIDE_FIELDS = ['num_inference_steps', 'guidance_scale', 'strength'];

const SECTION_FIELDS: Record<StudioPresetSectionId, readonly string[]> = {
    generation: ['mode', 'model_id', 'size_key', 'custom_width', 'custom_height', 'output', 'upscaler_id', 'count', 'count_custom', 'overrides', 'negative_prompt', 'noise_percent', 'seed_mode', 'seed'],
    prompt: ['prompt', 'translate', 'translate_model'],
    upscale: ['model_id', 'factor', 'target_width', 'target_height'],
    display: ['image_backdrop', 'show_upscale_originals', 'enter_generates', 'remember_mode', 'show_clear_button', 'output_encoding']
};

const isStudioPresetSectionId = (value: string): value is StudioPresetSectionId => STUDIO_PRESET_SECTION_IDS.some((sectionId) => sectionId === value);
const isStudioImageBackdrop = (value: JsonValue | undefined): value is StudioImageBackdrop => STUDIO_IMAGE_BACKDROPS.some((backdrop) => backdrop === value);

const fail = (label: string): never => {
    throw new TypeError(`Studio preset ${label} is invalid.`);
};

const requireEnum = (value: JsonValue | undefined, allowed: readonly string[], label: string): void => {
    if (typeof value !== 'string' || !allowed.includes(value)) fail(label);
};

const requireBoolean = (value: JsonValue | undefined, label: string): void => {
    if (typeof value !== 'boolean') fail(label);
};

const requireModelId = (value: JsonValue | undefined, label: string): void => {
    if (typeof value !== 'string' || value.length === 0 || trimPythonWhitespace(value) !== value || !isUnicodeScalarText(value) || Array.from(value).length > MODEL_ID_MAX_CODE_POINTS) fail(label);
};

const requirePromptText = (value: JsonValue | undefined, label: string): void => {
    if (typeof value !== 'string' || value.length > STUDIO_PROMPT_MAX_CHARS || !isUnicodeScalarText(value)) fail(label);
};

const requirePositiveInteger = (value: JsonValue | undefined, label: string): void => {
    if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 1) fail(label);
};

const requireFiniteNumber = (value: JsonValue | undefined, label: string, minimum: number, maximum: number): void => {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < minimum || value > maximum) fail(label);
};

const requireExactKeys = (record: JsonObject, required: readonly string[], optional: readonly string[], label: string): void => {
    const keys = Object.keys(record);
    if (!required.every((key) => keys.includes(key)) || !keys.every((key) => required.includes(key) || optional.includes(key))) fail(label);
};

const validateOutput = (value: JsonValue | undefined, label: string): void => {
    const output = isJsonObject(value) ? value : fail(label);
    requireEnum(output['mode'], ['native', 'original', 'custom'], `${label}.mode`);
    if (output['mode'] !== 'custom') {
        requireExactKeys(output, ['mode'], [], label);
        return;
    }
    requireExactKeys(output, ['mode', 'width', 'height'], ['aspect'], label);
    requirePositiveInteger(output['width'], `${label}.width`);
    requirePositiveInteger(output['height'], `${label}.height`);
    if ('aspect' in output) requireEnum(output['aspect'], OUTPUT_ASPECTS, `${label}.aspect`);
};

const validateOverrides = (value: JsonValue | undefined, label: string): void => {
    const overrides = isJsonObject(value) ? value : fail(label);
    requireExactKeys(overrides, [], OVERRIDE_FIELDS, label);
    Object.entries(overrides).forEach(([field, entry]) => requireFiniteNumber(entry, `${label}.${field}`, 0, field === 'strength' ? 1 : Number.MAX_SAFE_INTEGER));
};

const validateField = (section: StudioPresetSectionId, field: string, value: JsonValue): void => {
    const label = `${section}.${field}`;
    if (section === 'display') {
        if (field === 'image_backdrop') requireEnum(value, STUDIO_IMAGE_BACKDROPS, label);
        else if (field === 'output_encoding') {
            if (!isStudioOutputEncoding(value)) fail(label);
        } else requireBoolean(value, label);
        return;
    }
    if (section === 'prompt') {
        if (field === 'prompt') requirePromptText(value, label);
        else if (field === 'translate') requireBoolean(value, label);
        else requireModelId(value, label);
        return;
    }
    if (section === 'upscale') {
        if (field === 'model_id') requireModelId(value, label);
        else if (field === 'factor') requireFiniteNumber(value, label, Number.MIN_VALUE, Number.MAX_SAFE_INTEGER);
        else requirePositiveInteger(value, label);
        return;
    }
    if (field === 'mode') requireEnum(value, MODES, label);
    else if (field === 'model_id' || field === 'upscaler_id') requireModelId(value, label);
    else if (field === 'size_key') {
        if (typeof value !== 'string' || !SIZE_KEY_PATTERN.test(value)) fail(label);
    } else if (field === 'custom_width' || field === 'custom_height' || field === 'count') requirePositiveInteger(value, label);
    else if (field === 'count_custom') requireBoolean(value, label);
    else if (field === 'output') validateOutput(value, label);
    else if (field === 'overrides') validateOverrides(value, label);
    else if (field === 'negative_prompt') requirePromptText(value, label);
    else if (field === 'noise_percent') {
        if (!isStudioNoisePercent(value)) fail(label);
    } else if (field === 'seed_mode') requireEnum(value, STUDIO_SEED_MODES, label);
    else if (typeof value !== 'string' || (value !== '' && !isStudioSeedText(value))) fail(label);
};

const decodeSection = (section: StudioPresetSectionId, value: JsonValue): JsonObject => {
    const record = requireRecord(value, `Studio preset ${section} section`);
    if (Object.keys(record).length === 0) fail(`${section} section`);
    Object.entries(record).forEach(([field, fieldValue]) => {
        if (!SECTION_FIELDS[section].includes(field)) fail(`${section} section`);
        validateField(section, field, fieldValue);
    });
    return cloneJsonObject(record);
};

const decodeStudioPresetSections = (value: JsonValue | undefined): StudioPresetSections => {
    const record = requireRecord(value, 'Studio preset sections');
    const sections: StudioPresetSections = {};
    Object.entries(record).forEach(([section, sectionValue]) => {
        if (!isStudioPresetSectionId(section)) fail('sections');
        else sections[section] = decodeSection(section, sectionValue);
    });
    return sections;
};

const serializeStudioPresetSections = (sections: StudioPresetSections): JsonObject => {
    const record: JsonObject = {};
    for (const sectionId of STUDIO_PRESET_SECTION_IDS) {
        const section = sections[sectionId];
        if (section !== undefined) record[sectionId] = cloneJsonObject(section);
    }
    decodeStudioPresetSections(record);
    return record;
};

const STUDIO_PRESET_CONTRACTS = createPresetContractCodec<StudioPresetSectionId>({ label: 'Studio preset', decode: decodeStudioPresetSections, serialize: serializeStudioPresetSections });

export { isStudioImageBackdrop, isStudioPresetSectionId, STUDIO_IMAGE_BACKDROPS, STUDIO_PRESET_CONTRACTS, STUDIO_PRESET_SECTION_IDS };
export type { StudioImageBackdrop, StudioPresetSectionId, StudioPresetSections };
