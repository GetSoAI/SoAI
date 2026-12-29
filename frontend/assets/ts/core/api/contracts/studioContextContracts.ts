/* SoAI - Studio image context contracts [frontend/assets/ts/core/api/contracts/studioContextContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { decodeImageSourcePreparation, type ImageSourcePreparation } from '@core/api/contracts/imageModelContracts.ts';
import type { ApiResponsePayload } from '@core/api/types/payload.ts';
import type { JsonObject, JsonValue } from '@core/types/jsonValues.ts';
import { readNullableJsonObjectValue, requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readNullableFiniteNumberValue, readRequiredNonNegativeIntegerValue, readRequiredPositiveIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { readRequiredBooleanValue, readRequiredEnumValue, readRequiredNonEmptyStringValue, readRequiredTrimmedString } from '@core/types/payloadValueReaders.ts';
import { readRequiredTrimmedStringArrayValue } from '@core/types/payloadArrayReaders.ts';
import type { StudioOperation } from '@core/api/contracts/studioContracts.ts';

type StudioGeometry = { width: number; height: number };
type StudioSizeConstraint = { type: 'fixed_sizes'; sizes: StudioGeometry[] } | { type: 'dimension_grid'; minimum: StudioGeometry; maximum: StudioGeometry; alignment: StudioGeometry; maximumPixels: number };
type StudioReferenceConstraint = { minimumCount: number; maximumCount: number; contentTypes: string[]; maximumBytes: number; maximumPixels: number; maximumTotalBytes: number; maximumTotalPixels: number; alpha: string; preparation: ImageSourcePreparation };
type StudioTokenizerBudget = { tokenizer: string; positiveTokens: number | null; negativeTokens: number | null };
type StudioUpscaleConstraint = { scaleFactors: number[]; preserveAspectRatio: boolean; maximumSourcePixels: number; sourceAlignment: number };
type StudioOperationConstraints = {
    operation: StudioOperation;
    parameterProfileId: string;
    references: StudioReferenceConstraint;
    maskMode: 'forbidden' | 'optional' | 'required';
    promptSemantics: 'none' | 'instruction' | 'result_description';
    tokenizers: StudioTokenizerBudget[];
    size: StudioSizeConstraint;
    outputs: { minimumCount: number; maximumCount: number; maximumPixels: number; contentTypes: string[]; preservation: string };
    upscale: StudioUpscaleConstraint | null;
};
type StudioParameterDefinition = { name: string; role: string; type: string; minimum: number | null; maximum: number | null; hasDefault: boolean; defaultValue: JsonValue | null; requiresMask: boolean };
type StudioOperationMember = { model: string; constraints: StudioOperationConstraints; parameters: StudioParameterDefinition[]; defaults: JsonObject | null; defaultError: string | null };
type StudioCandidateExclusion = { model: string; reason: string };
type StudioOperationCandidates = { candidates: string[]; excluded: StudioCandidateExclusion[]; members: StudioOperationMember[] };
type StudioImageQuantization = { format: string; precision: string; label: string; source: string; components: string[]; gpuNames: string[]; minimumFreeBytes: number };
type StudioContextIdentity = { model: string; name: string; type: 'model' | 'pool'; builtIn: boolean; imageQuantization?: StudioImageQuantization };
type StudioContextModel = StudioContextIdentity & { operations: Partial<Record<StudioOperation, StudioOperationCandidates>>; unavailableOperations: Partial<Record<StudioOperation, StudioCandidateExclusion[]>> };
type StudioUnavailableModel = StudioContextIdentity & { operations: Partial<Record<StudioOperation, StudioCandidateExclusion[]>> };
type StudioContext = { runtimeId: string; maximumOutputPixels: number; models: StudioContextModel[]; unavailableModels: StudioUnavailableModel[] };

const STUDIO_OPERATIONS: readonly StudioOperation[] = ['image_generation', 'image_edit', 'image_upscale'];

const readArray = (value: JsonValue | undefined, label: string): JsonValue[] => {
    if (!Array.isArray(value)) throw new TypeError(`${label} is invalid.`);
    return value;
};

const decodeGeometry = (value: JsonValue | undefined, label: string): StudioGeometry => {
    const record = requireRecord(value, label);
    return { width: readRequiredPositiveIntegerValue(record['width'], `${label} width`), height: readRequiredPositiveIntegerValue(record['height'], `${label} height`) };
};

const decodeSize = (value: JsonValue | undefined): StudioSizeConstraint => {
    const record = requireRecord(value, 'Studio size constraint');
    if (record['type'] === 'fixed_sizes') {
        const sizes = readArray(record['sizes'], 'Studio fixed sizes').map((entry) => decodeGeometry(entry, 'Studio fixed size'));
        if (sizes.length === 0) throw new TypeError('Studio fixed sizes are empty.');
        return { type: 'fixed_sizes', sizes };
    }
    if (record['type'] !== 'dimension_grid') throw new TypeError('Studio size constraint type is invalid.');
    return { type: 'dimension_grid', minimum: decodeGeometry(record['minimum'], 'Studio minimum size'), maximum: decodeGeometry(record['maximum'], 'Studio maximum size'), alignment: decodeGeometry(record['alignment'], 'Studio size alignment'), maximumPixels: readRequiredPositiveIntegerValue(record['maximum_pixels'], 'Studio maximum pixels') };
};

const decodeReferences = (value: JsonValue | undefined): StudioReferenceConstraint => {
    const record = requireRecord(value, 'Studio reference constraint');
    const maximumPixels = readRequiredPositiveIntegerValue(record['maximum_pixels'], 'Studio reference pixels');
    return {
        minimumCount: readRequiredNonNegativeIntegerValue(record['minimum_count'], 'Studio minimum references'),
        maximumCount: readRequiredNonNegativeIntegerValue(record['maximum_count'], 'Studio maximum references'),
        contentTypes: readRequiredTrimmedStringArrayValue(record['content_types'], 'Studio reference types'),
        maximumBytes: readRequiredPositiveIntegerValue(record['maximum_bytes'], 'Studio reference bytes'),
        maximumPixels,
        maximumTotalBytes: readRequiredPositiveIntegerValue(record['maximum_total_bytes'], 'Studio reference total bytes'),
        maximumTotalPixels: readRequiredPositiveIntegerValue(record['maximum_total_pixels'], 'Studio reference total pixels'),
        alpha: readRequiredNonEmptyStringValue(record['alpha'], 'Studio reference alpha'),
        preparation: decodeImageSourcePreparation(record['preparation'], maximumPixels)
    };
};

const decodeTokenizers = (value: JsonValue | undefined): StudioTokenizerBudget[] =>
    readArray(value, 'Studio prompt tokenizers').map((entry) => {
        const record = requireRecord(entry, 'Studio prompt tokenizer');
        return { tokenizer: readRequiredTrimmedString(record, 'tokenizer', 'Studio tokenizer'), positiveTokens: readNullableFiniteNumberValue(record['positive_tokens'], 'Studio positive tokens'), negativeTokens: readNullableFiniteNumberValue(record['negative_tokens'], 'Studio negative tokens') };
    });

const decodeUpscale = (value: JsonValue | undefined): StudioUpscaleConstraint | null => {
    if (value === null || value === undefined) return null;
    const record = requireRecord(value, 'Studio upscale constraint');
    const scaleFactors = readArray(record['scale_factors'], 'Studio scale factors').map((factor) => readRequiredPositiveIntegerValue(factor, 'Studio scale factor'));
    if (scaleFactors.length === 0) throw new TypeError('Studio scale factors are empty.');
    return { scaleFactors, preserveAspectRatio: readRequiredBooleanValue(record['preserve_aspect_ratio'], 'Studio upscale aspect'), maximumSourcePixels: readRequiredPositiveIntegerValue(record['maximum_source_pixels'], 'Studio upscale source pixels'), sourceAlignment: readRequiredPositiveIntegerValue(record['source_alignment'], 'Studio upscale alignment') };
};

const decodeConstraints = (value: JsonValue | undefined): StudioOperationConstraints => {
    const record = requireRecord(value, 'Studio operation constraints');
    const prompt = requireRecord(record['prompt'], 'Studio prompt constraint');
    const outputs = requireRecord(record['outputs'], 'Studio output constraint');
    return {
        operation: readRequiredEnumValue(record['operation'], 'Studio constrained operation', STUDIO_OPERATIONS),
        parameterProfileId: readRequiredTrimmedString(record, 'parameter_profile_id', 'Studio parameter profile'),
        references: decodeReferences(record['references']),
        maskMode: readRequiredEnumValue(requireRecord(record['mask'], 'Studio mask constraint')['mode'], 'Studio mask mode', ['forbidden', 'optional', 'required']),
        promptSemantics: readRequiredEnumValue(prompt['semantics'], 'Studio prompt semantics', ['none', 'instruction', 'result_description']),
        tokenizers: decodeTokenizers(prompt['tokenizers']),
        size: decodeSize(record['size']),
        outputs: { minimumCount: readRequiredPositiveIntegerValue(outputs['minimum_count'], 'Studio minimum outputs'), maximumCount: readRequiredPositiveIntegerValue(outputs['maximum_count'], 'Studio maximum outputs'), maximumPixels: readRequiredPositiveIntegerValue(outputs['maximum_pixels'], 'Studio output pixels'), contentTypes: readRequiredTrimmedStringArrayValue(outputs['content_types'], 'Studio output types'), preservation: readRequiredNonEmptyStringValue(outputs['preservation'], 'Studio output preservation') },
        upscale: decodeUpscale(record['upscale'])
    };
};

const decodeParameters = (value: JsonValue | undefined): StudioParameterDefinition[] =>
    Object.entries(requireRecord(value, 'Studio parameter definitions')).map(([name, entry]) => {
        const record = requireRecord(entry, 'Studio parameter definition');
        const hasDefault = record['has_default'] === true && record['default'] !== undefined;
        return { name, role: readRequiredTrimmedString(record, 'semantic_role', 'Studio parameter role'), type: readRequiredTrimmedString(record, 'type', 'Studio parameter type'), minimum: readNullableFiniteNumberValue(record['minimum'] ?? null, 'Studio parameter minimum'), maximum: readNullableFiniteNumberValue(record['maximum'] ?? null, 'Studio parameter maximum'), hasDefault, defaultValue: hasDefault ? (record['default'] ?? null) : null, requiresMask: readRequiredBooleanValue(record['requires_mask'] ?? false, 'Studio parameter mask requirement') };
    });

const decodeMember = (value: JsonValue): StudioOperationMember => {
    const record = requireRecord(value, 'Studio operation member');
    return { model: readRequiredTrimmedString(record, 'model', 'Studio member model'), constraints: decodeConstraints(record['constraints']), parameters: decodeParameters(record['parameter_definitions']), defaults: readNullableJsonObjectValue(record['defaults'] ?? null, 'Studio member defaults'), defaultError: record['default_error'] === undefined ? null : readRequiredNonEmptyStringValue(record['default_error'], 'Studio member default error') };
};

const decodeExclusions = (value: JsonValue | undefined): StudioCandidateExclusion[] =>
    readArray(value, 'Studio candidate exclusions').map((entry) => {
        const exclusion = requireRecord(entry, 'Studio candidate exclusion');
        return { model: readRequiredTrimmedString(exclusion, 'model', 'Studio excluded model'), reason: readRequiredTrimmedString(exclusion, 'reason', 'Studio exclusion reason') };
    });

const decodeCandidates = (value: JsonValue | undefined): StudioOperationCandidates => {
    const record = requireRecord(value, 'Studio operation candidates');
    const candidates = readRequiredTrimmedStringArrayValue(record['candidates'], 'Studio operation candidates');
    if (candidates.length === 0) throw new TypeError('Studio operation candidates are invalid.');
    const members = record['members'] === undefined ? [] : readArray(record['members'], 'Studio operation members').map(decodeMember);
    if (members.some((member) => !candidates.includes(member.model))) throw new TypeError('Studio operation member is not a candidate.');
    return { candidates, excluded: decodeExclusions(record['excluded']), members };
};

const decodeOperationKeys = (value: JsonValue | undefined, label: string): JsonObject => {
    const record = value === undefined ? {} : requireRecord(value, label);
    if (Object.keys(record).some((operation) => !STUDIO_OPERATIONS.some((known) => known === operation))) throw new TypeError(`${label} has an unknown operation.`);
    return record;
};

const decodeUnavailableOperations = (value: JsonValue | undefined): Partial<Record<StudioOperation, StudioCandidateExclusion[]>> => {
    const record = decodeOperationKeys(value, 'Studio unavailable operations');
    const decoded: Partial<Record<StudioOperation, StudioCandidateExclusion[]>> = {};
    for (const operation of STUDIO_OPERATIONS) if (record[operation] !== undefined) decoded[operation] = decodeExclusions(requireRecord(record[operation], 'Studio unavailable operation')['excluded']);
    return decoded;
};

const decodeImageQuantization = (value: JsonValue): StudioImageQuantization => {
    const record = requireRecord(value, 'Studio image quantization');
    const components = readRequiredTrimmedStringArrayValue(record['components'], 'Studio quantized components');
    const gpuNames = readRequiredTrimmedStringArrayValue(record['gpu_names'], 'Studio qualified GPUs');
    if (!components.length || !gpuNames.length) throw new TypeError('Studio quantization requirements are incomplete.');
    return {
        format: readRequiredTrimmedString(record, 'format', 'Studio quantization format'),
        precision: readRequiredTrimmedString(record, 'precision', 'Studio quantization precision'),
        label: readRequiredTrimmedString(record, 'label', 'Studio quantization label'),
        source: readRequiredTrimmedString(record, 'source', 'Studio quantization source'),
        components,
        gpuNames,
        minimumFreeBytes: readRequiredPositiveIntegerValue(record['minimum_free_bytes'], 'Studio minimum free VRAM')
    };
};

const decodeIdentity = (record: JsonObject, label: string): StudioContextIdentity => ({
    model: readRequiredTrimmedString(record, 'model', label),
    name: readRequiredTrimmedString(record, 'name', `${label} name`),
    type: readRequiredEnumValue(record['type'], `${label} type`, ['model', 'pool']),
    builtIn: readRequiredBooleanValue(record['built_in'], `${label} built-in flag`),
    ...(record['image_quantization'] === undefined ? {} : { imageQuantization: decodeImageQuantization(record['image_quantization']) })
});

const decodeContextModel = (value: JsonValue): StudioContextModel => {
    const record = requireRecord(value, 'Studio context model');
    const operations = decodeOperationKeys(record['operations'], 'Studio context operations');
    const decoded: Partial<Record<StudioOperation, StudioOperationCandidates>> = {};
    for (const operation of STUDIO_OPERATIONS) if (operations[operation] !== undefined) decoded[operation] = decodeCandidates(operations[operation]);
    if (Object.keys(decoded).length === 0) throw new TypeError('Studio context model has no eligible operation.');
    return { ...decodeIdentity(record, 'Studio context model'), operations: decoded, unavailableOperations: decodeUnavailableOperations(record['unavailable_operations']) };
};

const decodeUnavailableModel = (value: JsonValue): StudioUnavailableModel => {
    const record = requireRecord(value, 'Studio unavailable model');
    return { ...decodeIdentity(record, 'Studio unavailable model'), operations: decodeUnavailableOperations(record['operations']) };
};

const decodeStudioContext = (payload: ApiResponsePayload): StudioContext => {
    const record = requireRecord(payload, 'Studio context');
    return { runtimeId: readRequiredTrimmedString(record, 'runtime_id', 'Studio runtime'), maximumOutputPixels: readRequiredPositiveIntegerValue(record['maximum_output_pixels'], 'Studio output pixel budget'), models: readArray(record['models'], 'Studio context models').map(decodeContextModel), unavailableModels: record['unavailable_models'] === undefined ? [] : readArray(record['unavailable_models'], 'Studio unavailable models').map(decodeUnavailableModel) };
};

export { decodeStudioContext, STUDIO_OPERATIONS };
export type { StudioCandidateExclusion, StudioContext, StudioContextModel, StudioGeometry, StudioImageQuantization, StudioOperationCandidates, StudioOperationConstraints, StudioOperationMember, StudioParameterDefinition, StudioReferenceConstraint, StudioSizeConstraint, StudioTokenizerBudget, StudioUnavailableModel, StudioUpscaleConstraint };
