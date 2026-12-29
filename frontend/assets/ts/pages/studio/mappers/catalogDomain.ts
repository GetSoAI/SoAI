/* SoAI - Studio context projection into composer choices [frontend/assets/ts/pages/studio/mappers/catalogDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { i18n } from '@core/i18n/index.ts';
import { STUDIO_OPERATIONS, type StudioContext, type StudioContextModel, type StudioImageQuantization, type StudioOperationCandidates, type StudioSizeConstraint } from '@core/api/contracts/studioContextContracts.ts';
import type { StudioOperation } from '@core/api/contracts/studioContracts.ts';
import { formatBytes } from '@core/primitives/byteSize.ts';
import type { JsonValue } from '@core/types/jsonValues.ts';
import { TUNABLE_ROLES, type StudioCatalog, type StudioCatalogModel, type StudioModelDisplay, type StudioOperationSpec, type StudioParameterSpec, type StudioSizeSpec } from '@pages/studio/contracts/catalogDomain.ts';

const MODEL_NAME_PATTERN = /^([^/]+)\/([^/]+)\/([^/@]+)(?:@[^/]+)?(?:\/.*)?$/;

const displayModel = (name: string, type: 'model' | 'pool'): StudioModelDisplay => {
    if (type === 'pool') return { title: name, subtitle: i18n.t('studio.model.pool'), repo: null };
    const match = MODEL_NAME_PATTERN.exec(name);
    const backend = match?.[1];
    const organization = match?.[2];
    const repository = match?.[3];
    if (backend === undefined || organization === undefined || repository === undefined) return { title: name, subtitle: '', repo: null };
    return { title: repository, subtitle: `${organization} · ${backend}`, repo: `${organization}/${repository}` };
};

const displayQuantizedModel = (display: StudioModelDisplay, quantization: StudioImageQuantization | undefined): StudioModelDisplay => {
    if (quantization === undefined) return display;
    return {
        ...display,
        title: `${display.title} · ${quantization.label}`,
        quantizationSource: quantization.source,
        subtitle: i18n.t('studio.model.quantizationRequirements', { components: quantization.components.join(', '), memory: formatBytes(quantization.minimumFreeBytes), devices: quantization.gpuNames.join(', ') })
    };
};

const decodeSize = (size: StudioSizeConstraint): StudioSizeSpec => (size.type === 'fixed_sizes' ? { type: 'fixed', sizes: size.sizes } : { type: 'grid', minimum: size.minimum, maximum: size.maximum, alignment: size.alignment, maximumPixels: size.maximumPixels });

const greatestCommonDivisor = (left: number, right: number): number => (right === 0 ? left : greatestCommonDivisor(right, left % right));
const leastCommonMultiple = (left: number, right: number): number => (left * right) / greatestCommonDivisor(left, right);

const fitsSize = (width: number, height: number, size: StudioSizeSpec): boolean => (size.type === 'fixed' ? size.sizes.some((entry) => entry.width === width && entry.height === height) : width >= size.minimum.width && height >= size.minimum.height && width <= size.maximum.width && height <= size.maximum.height && width % size.alignment.width === 0 && height % size.alignment.height === 0 && width * height <= size.maximumPixels);

const intersectSizes = (sizes: readonly StudioSizeSpec[]): StudioSizeSpec | null =>
    sizes.reduce<StudioSizeSpec | null>((accumulated, size) => {
        if (accumulated === null) return size;
        if (accumulated.type === 'fixed') return { type: 'fixed', sizes: accumulated.sizes.filter((entry) => fitsSize(entry.width, entry.height, size)) };
        if (size.type === 'fixed') return { type: 'fixed', sizes: size.sizes.filter((entry) => fitsSize(entry.width, entry.height, accumulated)) };
        return {
            type: 'grid',
            minimum: { width: Math.max(accumulated.minimum.width, size.minimum.width), height: Math.max(accumulated.minimum.height, size.minimum.height) },
            maximum: { width: Math.min(accumulated.maximum.width, size.maximum.width), height: Math.min(accumulated.maximum.height, size.maximum.height) },
            alignment: { width: leastCommonMultiple(accumulated.alignment.width, size.alignment.width), height: leastCommonMultiple(accumulated.alignment.height, size.alignment.height) },
            maximumPixels: Math.min(accumulated.maximumPixels, size.maximumPixels)
        };
    }, null);

const scalarDefault = (value: JsonValue | undefined): number | string | null => (typeof value === 'number' || typeof value === 'string' ? value : null);

const memberParameters = (member: StudioOperationCandidates['members'][number]): Map<string, StudioParameterSpec> => {
    const parameters = new Map<string, StudioParameterSpec>();
    for (const definition of member.parameters) {
        const saved = member.defaults?.[definition.name];
        const defaultValue = saved === undefined ? scalarDefault(definition.defaultValue) : scalarDefault(saved);
        const hasDefault = definition.hasDefault || saved !== undefined;
        parameters.set(definition.role, { role: definition.role, type: definition.type, minimum: definition.minimum, maximum: definition.maximum, hasDefault, defaultValue: hasDefault ? defaultValue : null, fixed: definition.minimum !== null && definition.minimum === definition.maximum, divergent: false, requiresMask: definition.requiresMask });
    }
    return parameters;
};

const intersectParameters = (lists: readonly Map<string, StudioParameterSpec>[]): Map<string, StudioParameterSpec> => {
    const first = lists[0];
    const intersection = new Map<string, StudioParameterSpec>();
    if (first === undefined) return intersection;
    for (const [role, spec] of first) {
        const entries = lists.map((list) => list.get(role));
        if (entries.some((entry) => entry === undefined)) continue;
        const present = entries.filter((entry): entry is StudioParameterSpec => entry !== undefined);
        if (present.length === 1) {
            intersection.set(role, spec);
            continue;
        }
        const minimum = Math.max(...present.map((entry) => entry.minimum ?? Number.NEGATIVE_INFINITY));
        const maximum = Math.min(...present.map((entry) => entry.maximum ?? Number.POSITIVE_INFINITY));
        const sameDefault = present.every((entry) => entry.hasDefault && entry.defaultValue === spec.defaultValue);
        const adjustableRange = TUNABLE_ROLES.includes(role) && minimum < maximum && present.every((entry) => entry.type === spec.type);
        intersection.set(role, { ...spec, minimum: Number.isFinite(minimum) ? minimum : null, maximum: Number.isFinite(maximum) ? maximum : null, fixed: Number.isFinite(minimum) && minimum === maximum, hasDefault: sameDefault, defaultValue: sameDefault ? spec.defaultValue : null, divergent: minimum > maximum || (!sameDefault && !adjustableRange), requiresMask: present.some((entry) => entry.requiresMask) });
    }
    return intersection;
};

const projectOperation = (operation: StudioOperation, candidates: StudioOperationCandidates, maximumOutputPixels: number): StudioOperationSpec | null => {
    const members = candidates.members;
    const constraints = members.map((member) => member.constraints);
    const first = constraints[0];
    if (first === undefined) return null;
    const tokens = constraints.map((entry) => entry.tokenizers[0]?.positiveTokens ?? null).filter((value): value is number => value !== null);
    return {
        operation,
        candidates: candidates.candidates,
        excluded: candidates.excluded,
        members,
        size: intersectSizes(constraints.map((entry) => decodeSize(entry.size))),
        parameters: intersectParameters(members.map(memberParameters)),
        maxCount: Math.min(...constraints.map((entry) => entry.outputs.maximumCount)),
        references: { minimum: Math.max(...constraints.map((entry) => entry.references.minimumCount)), maximum: Math.min(...constraints.map((entry) => entry.references.maximumCount)), maximumPixels: Math.min(...constraints.map((entry) => entry.references.maximumPixels)), contentTypes: first.references.contentTypes, preparationPolicy: first.references.preparation.policy },
        maskMode: constraints.every((entry) => entry.maskMode !== 'forbidden') ? first.maskMode : 'forbidden',
        promptSemantics: first.promptSemantics,
        positiveTokens: tokens.length ? Math.min(...tokens) : null,
        preservation: first.outputs.preservation,
        upscale: first.upscale,
        reach: constraints.flatMap((entry) => (entry.upscale === null ? [] : [{ size: decodeSize(entry.size), outputPixels: entry.outputs.maximumPixels, executionPixels: Math.min(entry.outputs.maximumPixels, maximumOutputPixels), sourcePixels: Math.min(entry.references.maximumPixels, entry.upscale.maximumSourcePixels), preparation: entry.references.preparation, allowUpscalePadding: entry.references.preparation.policy === 'fit' && entry.references.contentTypes.includes('image/png'), factors: entry.upscale.scaleFactors }])),
        defaultError: members.find((member) => member.defaultError !== null)?.defaultError ?? null
    };
};

const projectModel = (model: StudioContextModel, maximumOutputPixels: number): StudioCatalogModel => {
    const operations: Partial<Record<StudioOperation, StudioOperationSpec>> = {};
    for (const operation of STUDIO_OPERATIONS) {
        const candidates = model.operations[operation];
        const spec = candidates === undefined ? null : projectOperation(operation, candidates, maximumOutputPixels);
        if (spec !== null) operations[operation] = spec;
    }
    return { id: model.model, name: model.name, type: model.type, builtIn: model.builtIn, display: displayQuantizedModel(displayModel(model.name, model.type), model.imageQuantization), operations, unavailable: model.unavailableOperations };
};

const projectStudioCatalog = (context: StudioContext): StudioCatalog => ({
    runtimeId: context.runtimeId,
    maximumOutputPixels: context.maximumOutputPixels,
    models: context.models.map((model) => projectModel(model, context.maximumOutputPixels)).filter((model) => Object.keys(model.operations).length > 0),
    unavailable: context.unavailableModels.map((model) => ({ id: model.model, display: displayQuantizedModel(displayModel(model.name, model.type), model.imageQuantization), operations: model.operations }))
});

export { displayModel, fitsSize, greatestCommonDivisor, leastCommonMultiple, projectStudioCatalog };
