/* SoAI - Image model descriptor decoding [frontend/assets/ts/core/api/contracts/imageModelContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { readRequiredNonNegativeIntegerValue, readRequiredPositiveSafeIntegerValue } from '@core/types/payloadNumberReaders.ts';
import { assertExactRecordKeys, requireRecord } from '@core/types/payloadRecordReaders.ts';
import { readRequiredBooleanValue, readRequiredEnumValue, readRequiredTrimmedStringValue } from '@core/types/payloadValueReaders.ts';
import { isJsonObject, type JsonObject, type JsonValue } from '@core/types/jsonValues.ts';

type ImageOperation = 'image_generation' | 'image_edit' | 'image_upscale';
type ImageGeometry = Readonly<{
    readonly width: number;
    readonly height: number;
}>;
type ImageSizeConstraint = Readonly<{ type: 'fixed_sizes'; sizes: readonly ImageGeometry[] }> | Readonly<{ type: 'dimension_grid'; minimum: ImageGeometry; maximum: ImageGeometry; alignment: ImageGeometry; maximumPixels: number }>;
type ImageResourceConstraint = Readonly<{
    readonly minimumCount: number;
    readonly maximumCount: number;
    readonly contentTypes: readonly string[];
    readonly maximumBytes: number;
    readonly maximumPixels: number;
    readonly maximumTotalBytes: number;
    readonly maximumTotalPixels: number;
}>;
type ImageSourcePreparation = Readonly<{ policy: 'preserve' | 'fit'; maximumSourcePixels: number; alignment: number; aspectTolerancePermille: number; maximumAspectRatio?: number }>;
type ImageOperationDescriptor = Readonly<{
    readonly operation: ImageOperation;
    readonly parameterProfileId: string;
    readonly references: ImageResourceConstraint & Readonly<{ alpha: 'preserve' | 'reject'; preparation: ImageSourcePreparation }>;
    readonly mask: Readonly<{ mode: 'forbidden' | 'optional' | 'required' }>;
    readonly prompt: Readonly<{ semantics: 'result_description' | 'instruction' | 'none'; tokenizers: readonly Readonly<{ tokenizer: string; positiveTokens: number; negativeTokens: number | null }>[] }>;
    readonly size: ImageSizeConstraint;
    readonly outputs: ImageResourceConstraint & Readonly<{ preservation: 'not_applicable' | 'guided' | 'exact' }>;
    readonly upscale: Readonly<{ scaleFactors: readonly number[]; preserveAspectRatio: boolean; maximumSourcePixels: number; sourceAlignment: number }> | null;
}>;
type ImageModelDescriptor = Readonly<{
    readonly operations: readonly ImageOperationDescriptor[];
}>;

const readArray = (value: JsonValue | undefined, label: string): JsonValue[] => {
    if (!Array.isArray(value)) throw new TypeError(`${label} must be an array.`);
    return value;
};

const decodeGeometry = (value: JsonValue | undefined): ImageGeometry => {
    const record = requireRecord(value, 'Image dimensions');
    assertExactRecordKeys(record, ['width', 'height'], 'Image dimensions');
    return Object.freeze({ width: readRequiredPositiveSafeIntegerValue(record['width'], 'width'), height: readRequiredPositiveSafeIntegerValue(record['height'], 'height') });
};

const decodeSize = (value: JsonValue | undefined): ImageSizeConstraint => {
    const record = requireRecord(value, 'Image size');
    const type = readRequiredEnumValue(record['type'], 'Image size type', ['fixed_sizes', 'dimension_grid']);
    if (type === 'fixed_sizes') {
        assertExactRecordKeys(record, ['type', 'sizes'], 'Fixed image sizes');
        const sizes = readArray(record['sizes'], 'Fixed image sizes').map(decodeGeometry);
        if (sizes.length === 0 || new Set(sizes.map((size) => `${String(size.width)}x${String(size.height)}`)).size !== sizes.length) throw new TypeError('Fixed image sizes must be nonempty and unique.');
        return Object.freeze({ type, sizes: Object.freeze(sizes) });
    }
    assertExactRecordKeys(record, ['type', 'minimum', 'maximum', 'alignment', 'maximum_pixels'], 'Image dimension grid');
    const minimum = decodeGeometry(record['minimum']);
    const maximum = decodeGeometry(record['maximum']);
    const alignment = decodeGeometry(record['alignment']);
    const maximumPixels = readRequiredPositiveSafeIntegerValue(record['maximum_pixels'], 'maximum_pixels');
    const firstWidth = Math.ceil(minimum.width / alignment.width) * alignment.width;
    const firstHeight = Math.ceil(minimum.height / alignment.height) * alignment.height;
    if (minimum.width > maximum.width || minimum.height > maximum.height || firstWidth > maximum.width || firstHeight > maximum.height || firstWidth * firstHeight > maximumPixels) throw new TypeError('Image dimension grid has no permitted size.');
    return Object.freeze({ type, minimum, maximum, alignment, maximumPixels });
};

const RESOURCE_KEYS = ['minimum_count', 'maximum_count', 'content_types', 'maximum_bytes', 'maximum_pixels', 'maximum_total_bytes', 'maximum_total_pixels'];
const decodeResources = (record: JsonObject, minimum: number, maximum: number): ImageResourceConstraint => {
    const minimumCount = readRequiredNonNegativeIntegerValue(record['minimum_count'], 'minimum_count');
    const maximumCount = readRequiredNonNegativeIntegerValue(record['maximum_count'], 'maximum_count');
    const contentTypes = readArray(record['content_types'], 'Image content types').map((value) => readRequiredEnumValue(value, 'Image content type', ['image/png', 'image/jpeg', 'image/webp']));
    const maximumBytes = readRequiredPositiveSafeIntegerValue(record['maximum_bytes'], 'maximum_bytes');
    const maximumPixels = readRequiredPositiveSafeIntegerValue(record['maximum_pixels'], 'maximum_pixels');
    const maximumTotalBytes = readRequiredPositiveSafeIntegerValue(record['maximum_total_bytes'], 'maximum_total_bytes');
    const maximumTotalPixels = readRequiredPositiveSafeIntegerValue(record['maximum_total_pixels'], 'maximum_total_pixels');
    if (minimumCount < minimum || maximumCount < minimumCount || maximumCount > maximum || contentTypes.length === 0 || new Set(contentTypes).size !== contentTypes.length || maximumTotalBytes < maximumBytes || maximumTotalPixels < maximumPixels) throw new TypeError('Image resource constraints are invalid.');
    return Object.freeze({ minimumCount, maximumCount, contentTypes: Object.freeze(contentTypes), maximumBytes, maximumPixels, maximumTotalBytes, maximumTotalPixels });
};

const decodeImageSourcePreparation = (value: JsonValue | undefined, maximumPixels: number): ImageSourcePreparation => {
    const record = requireRecord(value, 'Image source preparation');
    const maximumAspectRatio = record['maximum_aspect_ratio'];
    assertExactRecordKeys(record, ['policy', 'maximum_source_pixels', 'alignment', 'aspect_tolerance_permille', ...(maximumAspectRatio === undefined ? [] : ['maximum_aspect_ratio'])], 'Image source preparation');
    const preparation = Object.freeze({ policy: readRequiredEnumValue(record['policy'], 'Image source preparation policy', ['preserve', 'fit']), maximumSourcePixels: readRequiredPositiveSafeIntegerValue(record['maximum_source_pixels'], 'maximum_source_pixels'), alignment: readRequiredPositiveSafeIntegerValue(record['alignment'], 'alignment'), aspectTolerancePermille: readRequiredNonNegativeIntegerValue(record['aspect_tolerance_permille'], 'aspect_tolerance_permille'), ...(maximumAspectRatio === undefined ? {} : { maximumAspectRatio: readRequiredPositiveSafeIntegerValue(maximumAspectRatio, 'maximum_aspect_ratio') }) });
    if (preparation.alignment > 4096 || preparation.aspectTolerancePermille > 1000) throw new TypeError('Image source preparation bounds are invalid.');
    if (preparation.policy === 'preserve' && (preparation.maximumSourcePixels !== maximumPixels || preparation.alignment !== 1 || preparation.aspectTolerancePermille !== 0 || preparation.maximumAspectRatio !== undefined)) throw new TypeError('Preserved image sources must use their execution limits unchanged.');
    if (preparation.policy === 'fit' && (preparation.maximumSourcePixels < maximumPixels || preparation.alignment * preparation.alignment > maximumPixels)) throw new TypeError('Fitted image sources contradict their execution limits.');
    return preparation;
};
const decodeOperation = (value: JsonValue): ImageOperationDescriptor => {
    const record = requireRecord(value, 'Image operation');
    assertExactRecordKeys(record, ['operation', 'parameter_profile_id', 'references', 'mask', 'prompt', 'size', 'outputs', 'upscale'], 'Image operation');
    const operation = readRequiredEnumValue(record['operation'], 'Image operation', ['image_generation', 'image_edit', 'image_upscale']);
    const referencesRecord = requireRecord(record['references'], 'Image references');
    assertExactRecordKeys(referencesRecord, [...RESOURCE_KEYS, 'alpha', 'preparation'], 'Image references');
    const referenceResources = decodeResources(referencesRecord, 0, 16);
    const references = Object.freeze({ ...referenceResources, alpha: readRequiredEnumValue(referencesRecord['alpha'], 'Image alpha policy', ['preserve', 'reject']), preparation: decodeImageSourcePreparation(referencesRecord['preparation'], referenceResources.maximumPixels) });
    const maskRecord = requireRecord(record['mask'], 'Image mask');
    assertExactRecordKeys(maskRecord, ['mode'], 'Image mask');
    const mask = Object.freeze({ mode: readRequiredEnumValue(maskRecord['mode'], 'Image mask mode', ['forbidden', 'optional', 'required']) });
    const promptRecord = requireRecord(record['prompt'], 'Image prompt');
    assertExactRecordKeys(promptRecord, ['semantics', 'tokenizers'], 'Image prompt');
    const semantics = readRequiredEnumValue(promptRecord['semantics'], 'Image prompt semantics', ['result_description', 'instruction', 'none']);
    const tokenizers = readArray(promptRecord['tokenizers'], 'Image tokenizers').map((entry) => {
        const budget = requireRecord(entry, 'Image tokenizer budget');
        assertExactRecordKeys(budget, ['tokenizer', 'positive_tokens', 'negative_tokens'], 'Image tokenizer budget');
        return Object.freeze({ tokenizer: readRequiredTrimmedStringValue(budget['tokenizer'], 'tokenizer'), positiveTokens: readRequiredPositiveSafeIntegerValue(budget['positive_tokens'], 'positive_tokens'), negativeTokens: budget['negative_tokens'] === null ? null : readRequiredPositiveSafeIntegerValue(budget['negative_tokens'], 'negative_tokens') });
    });
    if ((semantics === 'none') !== (tokenizers.length === 0) || new Set(tokenizers.map((budget) => budget.tokenizer)).size !== tokenizers.length) throw new TypeError('Image prompt semantics and tokenizer budgets disagree.');
    const outputsRecord = requireRecord(record['outputs'], 'Image outputs');
    assertExactRecordKeys(outputsRecord, [...RESOURCE_KEYS, 'preservation'], 'Image outputs');
    const outputs = Object.freeze({ ...decodeResources(outputsRecord, 1, 10), preservation: readRequiredEnumValue(outputsRecord['preservation'], 'Image preservation', ['not_applicable', 'guided', 'exact']) });
    let upscale: ImageOperationDescriptor['upscale'] = null;
    if (record['upscale'] !== null) {
        const upscaleRecord = requireRecord(record['upscale'], 'Image upscale');
        assertExactRecordKeys(upscaleRecord, ['scale_factors', 'preserve_aspect_ratio', 'maximum_source_pixels', 'source_alignment'], 'Image upscale');
        const scaleFactors = readArray(upscaleRecord['scale_factors'], 'Image scale factors').map((factor) => readRequiredPositiveSafeIntegerValue(factor, 'scale_factor'));
        if (scaleFactors.length === 0 || scaleFactors.some((factor) => factor < 1) || new Set(scaleFactors).size !== scaleFactors.length) throw new TypeError('Image upscale factors must be unique positive integers.');
        upscale = Object.freeze({ scaleFactors: Object.freeze(scaleFactors), preserveAspectRatio: readRequiredBooleanValue(upscaleRecord['preserve_aspect_ratio'], 'preserve_aspect_ratio'), maximumSourcePixels: readRequiredPositiveSafeIntegerValue(upscaleRecord['maximum_source_pixels'], 'maximum_source_pixels'), sourceAlignment: readRequiredPositiveSafeIntegerValue(upscaleRecord['source_alignment'], 'source_alignment') });
        if (upscale.sourceAlignment > 4096) throw new TypeError('Image upscale source alignment is invalid.');
    }
    if ((operation === 'image_upscale') !== (upscale !== null)) throw new TypeError('Image upscale constraints belong to a different operation.');
    if (operation === 'image_generation' && (references.minimumCount !== 0 || references.maximumCount !== 0 || mask.mode !== 'forbidden' || semantics !== 'result_description' || outputs.preservation !== 'not_applicable' || references.preparation.policy !== 'preserve')) throw new TypeError('Image generation constraints contradict its operation.');
    if (operation === 'image_edit' && (references.minimumCount < 1 || semantics === 'none' || outputs.preservation === 'not_applicable')) throw new TypeError('Image edit constraints contradict its operation.');
    if (operation === 'image_upscale') {
        const singleInputAndOutput = references.minimumCount === 1 && references.maximumCount === 1 && outputs.minimumCount === 1 && outputs.maximumCount === 1;
        const promptFreeUpscale = mask.mode === 'forbidden' && semantics === 'none' && outputs.preservation === 'guided' && references.preparation.policy === 'preserve';
        if (!singleInputAndOutput || !promptFreeUpscale) throw new TypeError('Image upscale constraints contradict its operation.');
    }
    return Object.freeze({ operation, parameterProfileId: readRequiredTrimmedStringValue(record['parameter_profile_id'], 'parameter_profile_id'), references, mask, prompt: Object.freeze({ semantics, tokenizers: Object.freeze(tokenizers) }), size: decodeSize(record['size']), outputs, upscale });
};

const decodeImageModelDescriptor = (value: JsonValue): ImageModelDescriptor => {
    const record = requireRecord(value, 'Image model descriptor');
    assertExactRecordKeys(record, ['operations'], 'Image model descriptor');
    const operations = readArray(record['operations'], 'Image operations').map(decodeOperation);
    if (operations.length === 0 || new Set(operations.map((operation) => operation.operation)).size !== operations.length) throw new TypeError('Image operations must be nonempty and unique.');
    return Object.freeze({ operations: Object.freeze(operations) });
};

const encodeImageModelDescriptor = (descriptor: ImageModelDescriptor): JsonObject => ({
    operations: descriptor.operations.map((operation) => {
        const resources = (constraint: ImageResourceConstraint): JsonObject => ({ 'minimum_count': constraint.minimumCount, 'maximum_count': constraint.maximumCount, 'content_types': [...constraint.contentTypes], 'maximum_bytes': constraint.maximumBytes, 'maximum_pixels': constraint.maximumPixels, 'maximum_total_bytes': constraint.maximumTotalBytes, 'maximum_total_pixels': constraint.maximumTotalPixels });
        const size: JsonObject = operation.size.type === 'fixed_sizes' ? { type: 'fixed_sizes', sizes: operation.size.sizes.map((geometry) => ({ ...geometry })) } : { type: 'dimension_grid', minimum: { ...operation.size.minimum }, maximum: { ...operation.size.maximum }, alignment: { ...operation.size.alignment }, 'maximum_pixels': operation.size.maximumPixels };
        return {
            operation: operation.operation,
            'parameter_profile_id': operation.parameterProfileId,
            references: { ...resources(operation.references), alpha: operation.references.alpha, preparation: { policy: operation.references.preparation.policy, 'maximum_source_pixels': operation.references.preparation.maximumSourcePixels, alignment: operation.references.preparation.alignment, 'aspect_tolerance_permille': operation.references.preparation.aspectTolerancePermille, ...(operation.references.preparation.maximumAspectRatio === undefined ? {} : { 'maximum_aspect_ratio': operation.references.preparation.maximumAspectRatio }) } },
            mask: { ...operation.mask },
            prompt: { semantics: operation.prompt.semantics, tokenizers: operation.prompt.tokenizers.map((budget) => ({ tokenizer: budget.tokenizer, 'positive_tokens': budget.positiveTokens, 'negative_tokens': budget.negativeTokens })) },
            size,
            outputs: { ...resources(operation.outputs), preservation: operation.outputs.preservation },
            upscale: operation.upscale === null ? null : { 'scale_factors': [...operation.upscale.scaleFactors], 'preserve_aspect_ratio': operation.upscale.preserveAspectRatio, 'maximum_source_pixels': operation.upscale.maximumSourcePixels, 'source_alignment': operation.upscale.sourceAlignment }
        };
    })
});

type ImageModelSupport = Readonly<{ type: 'declared'; descriptor: ImageModelDescriptor }> | Readonly<{ type: 'alternatives'; descriptors: readonly ImageModelDescriptor[] }> | Readonly<{ type: 'invalid'; error: JsonObject | null }>;

const hasImageOperation = (support: ImageModelSupport | undefined, operation: ImageOperation): boolean => {
    if (support?.type === 'declared') return support.descriptor.operations.some((entry) => entry.operation === operation);
    if (support?.type === 'alternatives') return support.descriptors.some((descriptor) => descriptor.operations.some((entry) => entry.operation === operation));
    return false;
};

const decodeImageModelSupport = (record: JsonObject): ImageModelSupport | undefined => {
    if (record['image_descriptor'] === undefined && record['image_descriptor_error'] === undefined) {
        if (record['image_descriptors'] === undefined) return undefined;
        try {
            const alternatives = readArray(record['image_descriptors'], 'Image descriptor alternatives');
            if (alternatives.length === 0) throw new TypeError('Image descriptor alternatives must be nonempty.');
            return Object.freeze({ type: 'alternatives', descriptors: Object.freeze(alternatives.map(decodeImageModelDescriptor)) });
        } catch {
            return Object.freeze({ type: 'invalid', error: null });
        }
    }
    const publicError = record['image_descriptor_error'];
    const error = isJsonObject(publicError) ? publicError : null;
    const declaration = record['image_descriptor'];
    if (declaration === undefined || declaration === null) return Object.freeze({ type: 'invalid', error });
    try {
        return Object.freeze({ type: 'declared', descriptor: decodeImageModelDescriptor(declaration) });
    } catch {
        return Object.freeze({ type: 'invalid', error });
    }
};

export { decodeImageSourcePreparation, decodeImageModelDescriptor, decodeImageModelSupport, encodeImageModelDescriptor, hasImageOperation };
export type { ImageSourcePreparation, ImageModelSupport, ImageModelDescriptor, ImageOperationDescriptor, ImageOperation, ImageGeometry, ImageSizeConstraint };
