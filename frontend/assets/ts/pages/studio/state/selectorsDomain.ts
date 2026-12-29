/* SoAI - Studio draft selectors over the session and catalog [frontend/assets/ts/pages/studio/state/selectorsDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { STUDIO_DEFAULT_NOISE_PERCENT } from '@core/studio/noise.ts';
import { STUDIO_DEFAULT_SEED_MODE, STUDIO_SEED_MODES, type StudioSeedMode } from '@core/studio/seedModes.ts';
import { isStudioSeedText, STUDIO_SEED_MAX, type StudioOperation } from '@core/api/contracts/studioContracts.ts';
import { fitsSize } from '@pages/studio/mappers/catalogDomain.ts';
import type { StudioCatalogModel, StudioUnavailableEntry, StudioOperationSpec, StudioParameterSpec, StudioSizeSpec } from '@pages/studio/contracts/catalogDomain.ts';
import { sizingFor, type StudioMode, type StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { automaticEditSize, aspectLockedSize, builtInUpscaleBound, canUpscaleTo, containsSize, editCanvasContent, fitReference, followUpIntermediate, isAspectLocked, maximumAspectLocked, sameSize, sizeChoices, sizeKey, upscaleReach, validDimensions, type StudioDimensions, type StudioSizeChoice } from '@pages/studio/mappers/geometryDomain.ts';

const STUDIO_MAX_TOTAL_IMAGES = 99_999;
const CHARACTERS_PER_TOKEN = 4;

const operationFor = (mode: StudioMode): StudioOperation => (mode === 'edit' ? 'image_edit' : mode === 'upscale' ? 'image_upscale' : 'image_generation');
const modeFor = (operation: StudioOperation): StudioMode => (operation === 'image_edit' ? 'edit' : operation === 'image_upscale' ? 'upscale' : 'create');

const catalogModels = (state: StudioSessionState): StudioCatalogModel[] => state.catalog?.models ?? [];
const modelById = (state: StudioSessionState, id: string | null): StudioCatalogModel | null => (id === null ? null : (catalogModels(state).find((model) => model.id === id) ?? null));
const modelsFor = (state: StudioSessionState, operation: StudioOperation): StudioCatalogModel[] => catalogModels(state).filter((model) => model.operations[operation] !== undefined);
const unavailableModelsFor = (state: StudioSessionState, operation: StudioOperation): StudioUnavailableEntry[] => (state.catalog?.unavailable ?? []).filter((model) => model.operations[operation]?.some((exclusion) => exclusion.reason !== 'image_operation_unsupported'));
const draftModelId = (state: StudioSessionState): string | null => (state.mode === 'upscale' ? state.draft.upscale.modelId : state.draft.modelId);
const selectedModel = (state: StudioSessionState): StudioCatalogModel | null => modelById(state, draftModelId(state));
const selectedOperation = (state: StudioSessionState): StudioOperationSpec | null => selectedModel(state)?.operations[operationFor(state.mode)] ?? null;
const editModelForAttachments = (state: StudioSessionState): StudioCatalogModel | null => {
    const current = modelById(state, state.draft.modelId);
    if (current?.operations['image_edit'] !== undefined) return current;
    const editors = modelsFor(state, 'image_edit');
    return editors.find((model) => model.type === 'model') ?? editors[0] ?? null;
};
const upscalers = (state: StudioSessionState): StudioCatalogModel[] => modelsFor(state, 'image_upscale');
const modelTitle = (state: StudioSessionState, id: string | null): string => modelById(state, id)?.display.title ?? id ?? '';

const draftIsEmpty = (state: StudioSessionState): boolean => state.draft.prompt.trim() === '' && state.draft.references.length === 0;

const UPSCALE_OPERATION: StudioOperation = 'image_upscale';

const upscaleSpecOf = (model: StudioCatalogModel | null | undefined): StudioOperationSpec | undefined => model?.operations[UPSCALE_OPERATION];

const pixelsOf = (size: StudioDimensions): number => size.width * size.height;

const budgetedMaximum = (state: StudioSessionState, reference: StudioDimensions, bound: StudioDimensions): StudioDimensions => {
    const budget = state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER;
    const maximum = maximumAspectLocked(reference, bound);
    if (pixelsOf(maximum) <= budget) return maximum;
    const widthDrives = reference.width >= reference.height;
    let lower = 1;
    let upper = widthDrives ? maximum.width : maximum.height;
    while (lower < upper) {
        const side = Math.ceil((lower + upper) / 2);
        const candidate = aspectLockedSize(reference, widthDrives ? { width: side } : { height: side });
        if (pixelsOf(candidate) <= budget && containsSize(bound, candidate)) lower = side;
        else upper = side - 1;
    }
    return aspectLockedSize(reference, widthDrives ? { width: lower } : { height: lower });
};

const upscaleReachFor = (state: StudioSessionState, model: StudioCatalogModel | null = selectedModel(state)): StudioDimensions | null => {
    const source = state.draft.upscale.source;
    const spec = upscaleSpecOf(model);
    const reach = source === null || spec === undefined ? null : upscaleReach(source, spec.reach);
    return source === null || reach === null ? null : budgetedMaximum(state, source, reach);
};

const factorTarget = (state: StudioSessionState, factor: number): StudioDimensions | null => {
    const source = state.draft.upscale.source;
    const reach = upscaleReachFor(state);
    if (source === null || reach === null) return null;
    return maximumAspectLocked(source, { width: Math.min(source.width * factor, reach.width), height: Math.min(source.height * factor, reach.height) });
};

const RESIZE_PRESETS: readonly number[] = [2, 3, 4];

const upscalePresets = (model: StudioCatalogModel | null): readonly number[] => {
    const factors = upscaleSpecOf(model)?.upscale?.scaleFactors ?? [];
    return factors.some((factor) => factor > 1) ? factors : factors.length > 0 ? RESIZE_PRESETS : [];
};

const upscaleTarget = (state: StudioSessionState): StudioDimensions | null => {
    const { target, factor } = state.draft.upscale;
    return target ?? (factor === null ? null : factorTarget(state, factor));
};

const currentOperationSize = (state: StudioSessionState): StudioSizeSpec | null => selectedOperation(state)?.size ?? null;

const configuredOperationSize = (operation: StudioOperationSpec): StudioDimensions | null => {
    const width = operation.parameters.get('width')?.defaultValue;
    const height = operation.parameters.get('height')?.defaultValue;
    return typeof width === 'number' && typeof height === 'number' ? { width, height } : null;
};

const pixelLimit = (state: StudioSessionState, operation: StudioOperationSpec): number => operation.members.reduce((limit, { constraints }) => Math.min(limit, constraints.outputs.maximumPixels), state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER);

const maskedEditSize = (state: StudioSessionState, operation: StudioOperationSpec, reference: StudioDimensions): StudioDimensions | null => {
    const eligible = operation.members.filter(({ constraints }) => constraints.maskMode !== 'forbidden');
    const budget = Math.floor((state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER) / 2);
    const prepared = eligible.map(({ constraints }) =>
        fitReference(reference, constraints.references.preparation, {
            side: reference,
            pixels: Math.min(budget, constraints.references.maximumPixels, constraints.references.maximumTotalPixels)
        })
    );
    const first = prepared[0];
    return first == null || operation.size === null || !fitsSize(first.width, first.height, operation.size) || pixelsOf(first) > pixelLimit(state, operation) || !prepared.every((candidate) => candidate !== null && sameSize(candidate, first)) ? null : first;
};

const unmaskableSize = (state: StudioSessionState): StudioDimensions | null => {
    const operation = selectedOperation(state);
    const reference = originalSize(state);
    if (state.draft.mask === null || operation === null || operation.maskMode === 'forbidden' || reference === null) return null;
    return maskedEditSize(state, operation, reference) === null ? reference : null;
};

const currentSize = (state: StudioSessionState): StudioSizeChoice | null => {
    const size = currentOperationSize(state);
    if (size === null) return null;
    const { sizeKey: selectedKey, custom } = sizingFor(state.draft, state.mode);
    if (state.mode === 'edit' && selectedKey === null) {
        const operation = selectedOperation(state);
        if (operation === null) return null;
        const configured = configuredOperationSize(operation);
        const reference = originalSize(state);
        if (state.draft.mask !== null && reference !== null) {
            const kept = maskedEditSize(state, operation, reference);
            return kept === null ? null : { ...kept, key: sizeKey(kept.width, kept.height), label: '' };
        }
        return automaticEditSize(size, pixelLimit(state, operation), configured, reference);
    }
    if (selectedKey === 'custom' && size.type === 'grid') return { key: 'custom', label: '', ...custom };
    return sizeChoices(size).find((choice) => choice.key === selectedKey) ?? null;
};

const parameterSpec = (state: StudioSessionState, role: string): StudioParameterSpec | null => selectedOperation(state)?.parameters.get(role) ?? null;

const tunableParameterSpec = (state: StudioSessionState, role: string): StudioParameterSpec | null => {
    const spec = parameterSpec(state, role);
    return spec === null || spec.fixed || spec.divergent || (spec.requiresMask && state.draft.mask === null) ? null : spec;
};

const parameterValue = (state: StudioSessionState, role: string): number | null => {
    const spec = parameterSpec(state, role);
    if (spec === null) return null;
    const override = state.draft.overrides[role];
    if (override !== undefined) return override;
    return typeof spec.defaultValue === 'number' ? spec.defaultValue : null;
};

const isOverrideChanged = (spec: StudioParameterSpec | null, value: number | undefined): boolean => spec !== null && !spec.fixed && !spec.divergent && value !== undefined && value !== spec.defaultValue;

const seedTakesValue = (mode: StudioSeedMode): boolean => mode === 'fixed' || mode === 'increment';

const seedModes = (state: StudioSessionState): StudioSeedMode[] => {
    const spec = parameterSpec(state, 'image_seed');
    if (spec === null) return [];
    return STUDIO_SEED_MODES.filter((mode) => spec.hasDefault || mode !== 'default');
};

const isMaskMissing = ({ mode, draft }: StudioSessionState): boolean => mode === 'edit' && draft.references.length > 0 && draft.maskNeedsReplacement;

const isNoiseLocked = (state: StudioSessionState): boolean => isMaskMissing(state) || (state.mode === 'edit' && state.draft.mask !== null);

const changedSettings = (state: StudioSessionState): ReadonlySet<string> => {
    const { overrides, negative, seedMode, noisePercent } = state.draft;
    const changed = new Set<string>();
    if (selectedOperation(state) === null) return changed;
    for (const [role, value] of Object.entries(overrides)) if (isOverrideChanged(tunableParameterSpec(state, role), value)) changed.add(role);
    if (negative.trim() !== '' && parameterSpec(state, 'negative_prompt') !== null) changed.add('negative_prompt');
    if (seedMode !== STUDIO_DEFAULT_SEED_MODE && seedModes(state).includes(seedMode)) changed.add('image_seed');
    if (noisePercent !== STUDIO_DEFAULT_NOISE_PERCENT && !isNoiseLocked(state)) changed.add('noise_percent');
    return changed;
};

const seedLimit = (state: StudioSessionState): bigint => {
    const maximum = parameterSpec(state, 'image_seed')?.maximum ?? null;
    return maximum !== null && maximum < Number.MAX_SAFE_INTEGER ? BigInt(Math.floor(maximum)) : STUDIO_SEED_MAX;
};

const seedReusable = (seed: string | null): seed is string => seed !== null && isStudioSeedText(seed);

const countIsValid = (count: number): boolean => Number.isInteger(count) && count >= 1 && count <= STUDIO_MAX_TOTAL_IMAGES;

const estimateTokens = (text: string): number => Math.ceil(text.trim().length / CHARACTERS_PER_TOKEN);

type StudioOutputKind = 'native' | 'downscale' | 'builtin' | 'upscaler';

interface StudioOutputPlan {
    readonly native: StudioDimensions;
    readonly output: StudioDimensions;
    readonly reference: StudioDimensions;
    readonly editReference: StudioDimensions;
    readonly kind: StudioOutputKind;
    readonly interim: StudioDimensions;
    readonly canvasAvailable: boolean;
    readonly builtInMaximum: StudioDimensions;
    readonly maximum: StudioDimensions;
    readonly chain: StudioCatalogModel | null;
}

interface StudioUpscalerOption {
    readonly model: StudioCatalogModel;
    readonly reach: StudioDimensions | null;
    readonly reachable: boolean;
}

const originalSize = (state: StudioSessionState): StudioDimensions | null => {
    const first = state.mode === 'edit' ? state.draft.references[0] : undefined;
    return first !== undefined && first.width > 0 && first.height > 0 ? { width: first.width, height: first.height } : null;
};

const nativeSize = (state: StudioSessionState): StudioDimensions | null => {
    const size = currentSize(state);
    return size !== null && Number.isInteger(size.width) && Number.isInteger(size.height) && size.width > 0 && size.height > 0 ? { width: size.width, height: size.height } : null;
};

const canRequestFollowUp = (state: StudioSessionState): boolean => {
    const parameters = selectedOperation(state)?.parameters;
    return parameters?.has('width') === true && parameters.has('height');
};

const upscalerOptionsFor = (state: StudioSessionState, interim: StudioDimensions, output: StudioDimensions | null): StudioUpscalerOption[] => {
    const followUp = canRequestFollowUp(state);
    return upscalers(state).flatMap((model) => {
        const spec = followUpSpec(model);
        if (spec === undefined) return [];
        const reach = followUp ? upscaleReach(interim, spec.reach) : null;
        return [{ model, reach, reachable: reach !== null && (output === null || canUpscaleTo(interim, output, spec.reach)) }];
    });
};

const BUILT_IN_CHAIN_PREFIX = 'builtinsharp-';

const followUpSpec = (model: StudioCatalogModel | null | undefined): StudioOperationSpec | undefined => {
    const spec = upscaleSpecOf(model);
    return model?.builtIn && !spec?.upscale?.scaleFactors.some((factor) => factor > 1) ? undefined : spec;
};

const builtInChain = (state: StudioSessionState, interim: StudioDimensions, output: StudioDimensions): StudioCatalogModel | null => {
    const model = upscalers(state).find((candidate) => candidate.builtIn && candidate.id.startsWith(BUILT_IN_CHAIN_PREFIX));
    const spec = followUpSpec(model);
    return model !== undefined && spec !== undefined && canRequestFollowUp(state) && canUpscaleTo(interim, output, spec.reach) ? model : null;
};

const editDeliveryContents = (state: StudioSessionState, native: StudioDimensions, output: StudioDimensions): StudioDimensions[] => {
    const count = state.draft.references.length;
    const members = selectedOperation(state)?.members ?? [];
    if (state.mode !== 'edit' || state.draft.mask !== null || count === 0 || isAspectLocked(native, output) || members.length === 0) return [native];
    const budget = state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER;
    return members.flatMap(({ constraints }) => {
        if (constraints.maskMode === 'required' || count < constraints.references.minimumCount || count > constraints.references.maximumCount) return [];
        if (constraints.outputs.preservation !== 'guided' || !constraints.references.contentTypes.includes('image/png')) return [native];
        const content = editCanvasContent(native, output, constraints.references, count, budget);
        return content === null ? [] : [content];
    });
};

const outputPlan = (state: StudioSessionState, proposed?: StudioDimensions): StudioOutputPlan | null => {
    if (state.mode === 'upscale') return null;
    const native = nativeSize(state);
    if (native === null) return null;
    const choice = sizingFor(state.draft, state.mode).output;
    const original = originalSize(state);
    if (choice.mode === 'original' && original === null) return null;
    const output = proposed ?? (choice.mode === 'custom' ? { width: choice.width, height: choice.height } : choice.mode === 'original' ? (original ?? native) : native);
    const editReference = original ?? native;
    const editCanvas = state.mode === 'edit' && validDimensions(output) ? output : null;
    const reference = editCanvas ?? editReference;
    const interim = editCanvas === null ? native : followUpIntermediate(native, editCanvas);
    const contents = editCanvas === null ? [native] : editDeliveryContents(state, native, editCanvas);
    const bounds = (contents.length === 0 ? [native] : contents).map(builtInUpscaleBound);
    const builtInMaximum =
        editCanvas === null
            ? budgetedMaximum(state, reference, builtInUpscaleBound(native))
            : bounds.reduce((best, bound) => {
                  if (containsSize(best, output)) return best;
                  if (containsSize(bound, output)) return bound;
                  return pixelsOf(maximumAspectLocked(reference, bound)) > pixelsOf(maximumAspectLocked(reference, best)) ? bound : best;
              });
    const reaches = (state.mode === 'edit' ? [] : upscalerOptionsFor(state, maximumAspectLocked(reference, native), null)).flatMap((option) => (option.reach === null ? [] : [budgetedMaximum(state, reference, option.reach)]));
    const maximum = reaches.reduce((best, reach) => (pixelsOf(reach) > pixelsOf(best) ? reach : best), builtInMaximum);
    const kind: StudioOutputKind = sameSize(output, native) ? 'native' : containsSize(native, output) && containsSize(builtInMaximum, output) ? 'downscale' : sizingFor(state.draft, state.mode).upscalerId === null ? 'builtin' : 'upscaler';
    const chain = kind === 'builtin' && !containsSize(builtInMaximum, output) && pixelsOf(output) <= (state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER) ? builtInChain(state, interim, output) : null;
    return { native, output, reference, editReference, kind, interim, canvasAvailable: contents.length > 0, builtInMaximum, maximum, chain };
};

const smallerOriginalTarget = (state: StudioSessionState, plan: StudioOutputPlan): StudioDimensions | null => {
    const sizing = sizingFor(state.draft, state.mode);
    if (state.mode !== 'edit' || sizing.output.mode !== 'original' || plan.chain !== null) return null;
    const limit = budgetedMaximum(state, plan.reference, sizing.upscalerId === null ? plan.builtInMaximum : plan.native);
    if (containsSize(limit, plan.output) || pixelsOf(plan.native) > (state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER)) return null;
    if (plan.kind === 'upscaler' && selectedOutputUpscaler(state, plan)?.reachable && pixelsOf(plan.output) <= (state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER)) return null;
    let candidate = limit;
    while (isAspectLocked(plan.reference, candidate)) {
        const proposed = outputPlan(state, candidate);
        if (proposed === null || !proposed.canvasAvailable) return null;
        if (containsSize(proposed.builtInMaximum, candidate) && proposed.kind !== 'upscaler') return candidate;

        const adjusted = budgetedMaximum(state, plan.reference, {
            width: Math.min(candidate.width, proposed.builtInMaximum.width),
            height: Math.min(candidate.height, proposed.builtInMaximum.height)
        });
        if (sameSize(adjusted, candidate)) return null;
        candidate = adjusted;
    }
    return null;
};

const selectedOutputUpscaler = (state: StudioSessionState, plan: StudioOutputPlan): StudioUpscalerOption | null => {
    const model = modelById(state, sizingFor(state.draft, state.mode).upscalerId);
    const spec = followUpSpec(model);
    if (model === null || spec === undefined || !canRequestFollowUp(state)) return null;
    return { model, reach: upscaleReach(plan.interim, spec.reach), reachable: canUpscaleTo(plan.interim, plan.output, spec.reach) };
};

const outputUpscalerOptions = (state: StudioSessionState): StudioUpscalerOption[] => {
    const plan = outputPlan(state);
    return plan === null ? [] : upscalerOptionsFor(state, plan.interim, plan.output);
};

export { smallerOriginalTarget, selectedOutputUpscaler, catalogModels, changedSettings, configuredOperationSize, countIsValid, currentOperationSize, currentSize, draftIsEmpty, draftModelId, editModelForAttachments, estimateTokens, isMaskMissing, isNoiseLocked, modeFor, modelById, modelsFor, unavailableModelsFor, modelTitle, operationFor, parameterSpec, parameterValue, seedLimit, seedModes, seedReusable, seedTakesValue, selectedModel, selectedOperation, STUDIO_MAX_TOTAL_IMAGES, originalSize, outputPlan, outputUpscalerOptions, factorTarget, upscalePresets, upscaleReachFor, upscaleSpecOf, upscalers, upscaleTarget, tunableParameterSpec, unmaskableSize };
export type { StudioOutputKind, StudioOutputPlan, StudioUpscalerOption };
