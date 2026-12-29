/* SoAI - Studio composer validation and blocking reasons [frontend/assets/ts/pages/studio/state/validationDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { STUDIO_SEED_PATTERN } from '@core/api/contracts/studioContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import { sizingFor, type StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { containsSize, formatDimensions, formatMegapixels, isAspectLocked, validDimensions, type StudioDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { countIsValid, currentOperationSize, currentSize, modelsFor, modelTitle, operationFor, outputPlan, selectedOutputUpscaler, parameterSpec, parameterValue, seedLimit, seedTakesValue, selectedModel, STUDIO_MAX_TOTAL_IMAGES, tunableParameterSpec, unavailableModelsFor, unmaskableSize, upscaleReachFor, upscalers, upscaleTarget } from '@pages/studio/state/selectorsDomain.ts';

const STUDIO_DIGITS = /^\d+$/u;

const validateCustomSize = (state: StudioSessionState): string | null => {
    const size = currentOperationSize(state);
    if (sizingFor(state.draft, state.mode).sizeKey !== 'custom' || size?.type !== 'grid') return null;
    const { width, height } = sizingFor(state.draft, state.mode).custom;
    const { minimum, maximum, alignment, maximumPixels } = size;
    if (!Number.isInteger(width) || !Number.isInteger(height) || width < minimum.width || height < minimum.height || width > maximum.width || height > maximum.height) return i18n.t('studio.size.errorRange', { minimum: minimum.width, maximum: maximum.width });
    if (width % alignment.width !== 0 || height % alignment.height !== 0) return i18n.t('studio.size.errorAlignment', { step: alignment.width, example: formatDimensions(Math.max(alignment.width, Math.round(width / alignment.width) * alignment.width), Math.max(alignment.height, Math.round(height / alignment.height) * alignment.height)) });
    if (width * height > maximumPixels) return i18n.t('studio.size.errorPixels', { value: formatMegapixels(width * height), maximum: formatMegapixels(maximumPixels) });
    return null;
};

const dimensionsText = (size: StudioDimensions): string => formatDimensions(size.width, size.height);

const upscaleTargetError = (state: StudioSessionState): string | null => {
    const source = state.draft.upscale.source;
    const target = upscaleTarget(state);
    if (source === null || target === null) return null;
    if (!validDimensions(target)) return i18n.t('studio.output.errorInvalid');
    const reach = upscaleReachFor(state);
    if (reach === null) return i18n.t('studio.output.errorUnfittable', { model: modelTitle(state, state.draft.upscale.modelId) });
    if (!isAspectLocked(source, target)) return i18n.t('studio.output.errorAspect', { size: dimensionsText(source) });
    if (!containsSize(reach, target)) return i18n.t('studio.output.errorUpscaler', { model: modelTitle(state, state.draft.upscale.modelId), size: dimensionsText(reach) });
    return null;
};

const outputError = (state: StudioSessionState): string | null => {
    if (state.mode === 'upscale') return upscaleTargetError(state);
    const plan = outputPlan(state);
    if (plan === null) return null;
    if (!validDimensions(plan.output)) return i18n.t('studio.output.errorInvalid');
    if (state.mode !== 'edit' && !isAspectLocked(plan.reference, plan.output)) return i18n.t('studio.output.errorAspect', { size: dimensionsText(plan.reference) });
    const maximumPixels = state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER;
    const pixels = Math.max(plan.native.width * plan.native.height, plan.output.width * plan.output.height);
    if (pixels > maximumPixels) return i18n.t('studio.size.errorPixels', { value: formatMegapixels(pixels), maximum: formatMegapixels(maximumPixels) });
    if (!plan.canvasAvailable) return i18n.t('studio.output.errorUnfittable', { model: modelTitle(state, state.draft.modelId) });
    if (plan.kind === 'builtin' && !containsSize(plan.builtInMaximum, plan.output) && plan.chain === null) return i18n.t('studio.output.errorBuiltIn', { size: dimensionsText(plan.builtInMaximum) });
    if (plan.kind !== 'upscaler') return null;
    const option = selectedOutputUpscaler(state, plan);
    if (option?.reachable) return null;
    if (option === null) return i18n.t('studio.output.errorUpscalerUnavailable');
    if (option.reach === null) return i18n.t('studio.output.errorUnfittable', { model: option.model.display.title });
    return i18n.t('studio.output.errorUpscaler', { model: option.model.display.title, size: dimensionsText(option.reach) });
};

const countError = (state: StudioSessionState): string | null => (countIsValid(state.draft.count) ? null : i18n.t('studio.count.error', { maximum: i18n.formatNumber(STUDIO_MAX_TOTAL_IMAGES) }));

const validateSeed = (state: StudioSessionState): string | null => {
    if (parameterSpec(state, 'image_seed') === null || !seedTakesValue(state.draft.seedMode)) return null;
    const text = state.draft.seed.trim();
    if (!STUDIO_SEED_PATTERN.test(text)) return i18n.t('studio.seed.errorFormat');
    const span = state.mode !== 'upscale' && countIsValid(state.draft.count) ? state.draft.count - 1 : 0;
    if (BigInt(text) + BigInt(state.draft.seedMode === 'increment' ? span : 0) > seedLimit(state)) return i18n.t('studio.seed.errorRange');
    return null;
};

const parameterInvalid = (state: StudioSessionState, role: string, value: number | null): boolean => {
    const spec = tunableParameterSpec(state, role);
    if (spec === null) return false;
    if (value === null) return spec.hasDefault || state.draft.overrides[role] !== undefined;
    if (!Number.isFinite(value)) return true;
    if (spec.minimum !== null && value < spec.minimum) return true;
    if (spec.maximum !== null && value > spec.maximum) return true;
    return spec.type !== 'float' && !Number.isInteger(value);
};

const advancedBlockingReason = (state: StudioSessionState): string | null => {
    const seedError = validateSeed(state);
    if (seedError !== null) return seedError;
    const invalid = Object.entries(state.draft.overrides).some(([role, value]) => parameterInvalid(state, role, value));
    const strengthSpec = parameterSpec(state, 'strength');
    const strength = strengthSpec === null || (strengthSpec.requiresMask && state.draft.mask === null) ? null : parameterValue(state, 'strength');
    const steps = parameterValue(state, 'num_inference_steps');
    if (invalid) return i18n.t('studio.blocking.parameterRange');
    if (strength === null || steps === null) return null;
    const denoisingSteps = strengthSpec?.requiresMask === true ? steps - Math.trunc(Math.max(steps - steps * strength, 0)) : Math.trunc(steps * strength);
    return denoisingSteps < 1 ? i18n.t('studio.blocking.parameterRange') : null;
};

const upscaleBlockingReason = (state: StudioSessionState): string | null => {
    const model = selectedModel(state);
    const source = state.draft.upscale.source;
    if (upscalers(state).length === 0) return unavailableModelsFor(state, 'image_upscale').length > 0 ? i18n.t('studio.blocking.noModel') : i18n.t('studio.blocking.noUpscaler');
    if (model === null) return i18n.t('studio.blocking.chooseModel');
    if (source === null) return i18n.t('studio.blocking.addUpscaleSource');
    if (upscaleTarget(state) === null) return i18n.t('studio.blocking.chooseFactor');
    if (source.upload === 'failed') return i18n.t('studio.blocking.failedUpload');
    if (source.upload === 'unconfirmed') return i18n.t('fileExplorer.errors.publicationUncertain');
    const targetError = upscaleTargetError(state);
    return targetError === null ? null : targetError;
};

const unmaskableSizeError = (state: StudioSessionState): string | null => {
    const size = unmaskableSize(state);
    return size === null ? null : i18n.t('models.imageErrors.maskSizeUnsupported', { size: formatDimensions(size.width, size.height) });
};

const referenceBlockingReason = (state: StudioSessionState, maximum: number, maskMode: string): string | null => {
    const references = state.draft.references;
    if (state.mode === 'create' && references.length > 0) return i18n.t('studio.blocking.removeImagesOrEdit');
    if (state.mode !== 'edit') return null;
    if (references.length === 0) return i18n.t('studio.blocking.addEditImage');
    if (references.length > maximum) return i18n.plural('studio.blocking.removeImages', references.length - maximum);
    if (references.some((reference) => reference.upload === 'failed')) return i18n.t('studio.blocking.failedUpload');
    if (references.some((reference) => reference.upload === 'unconfirmed')) return i18n.t('fileExplorer.errors.publicationUncertain');
    if (state.draft.maskNeedsReplacement) return i18n.t('studio.blocking.maskReplacement');
    if (state.draft.mask !== null && maskMode === 'forbidden') return i18n.t('studio.blocking.maskUnsupported');
    if (state.draft.mask?.upload === 'failed') return i18n.t('studio.blocking.maskFailed');
    if (maskMode === 'required' && state.draft.mask === null) return i18n.t('studio.blocking.maskRequired');
    return unmaskableSizeError(state);
};

const waitingReason = (state: StudioSessionState, switching: boolean): string | null => {
    const { draft, mode } = state;
    if (switching) return i18n.t('studio.blocking.switching');
    if (state.catalogStatus === 'loading' || (mode !== 'upscale' && draft.translate && state.translationStatus === 'loading')) return i18n.t('studio.blocking.loading');
    if (mode === 'upscale') return draft.upscale.source?.upload === 'uploading' ? i18n.t('studio.blocking.waitUpload') : null;
    if (mode !== 'edit') return null;
    const uploads = draft.references.filter((reference) => reference.upload === 'uploading').length;
    if (uploads > 0) return i18n.plural('studio.blocking.waitUploads', uploads);
    return draft.mask?.upload === 'uploading' ? i18n.t('studio.blocking.maskUploading') : null;
};

const blockingReason = (state: StudioSessionState): string | null => {
    if (state.catalogStatus === 'loading') return null;
    if (state.catalogStatus === 'error') return i18n.t('studio.setup.errorTitle');
    if (!state.access.submit || (state.mode !== 'create' && !state.access.readFiles)) return i18n.t('studio.blocking.notAllowed');
    if (state.mode === 'upscale') return upscaleBlockingReason(state) ?? advancedBlockingReason(state);
    if (state.draft.translate && state.translationStatus === 'error') return i18n.t('studio.translate.failed');
    const operation = operationFor(state.mode);
    if (modelsFor(state, operation).length === 0) return state.mode === 'edit' && unavailableModelsFor(state, operation).length === 0 ? i18n.t('studio.blocking.noEditor') : i18n.t('studio.blocking.noModel');
    const model = selectedModel(state);
    if (model === null) return i18n.t('studio.blocking.chooseModel');
    const spec = model.operations[operation];
    if (spec === undefined) return state.mode === 'edit' ? i18n.t('studio.blocking.modelCannotEdit', { model: model.display.title }) : i18n.t('studio.blocking.modelCannotCreate', { model: model.display.title });
    const references = referenceBlockingReason(state, spec.references.maximum, spec.maskMode);
    if (references !== null) return references;
    if (state.draft.prompt.trim() === '' && spec.promptSemantics !== 'none') return state.mode === 'edit' ? i18n.t('studio.blocking.describeChange') : i18n.t('studio.blocking.addPrompt');
    if (currentSize(state) === null) return i18n.t('studio.blocking.chooseSize');
    const sizeError = validateCustomSize(state);
    if (sizeError !== null) return sizeError;
    const resolutionError = outputError(state);
    if (resolutionError !== null) return resolutionError;
    const imagesError = countError(state);
    if (imagesError !== null) return imagesError;
    return advancedBlockingReason(state);
};

const describeUnavailableSize = (state: StudioSessionState): string => (sizingFor(state.draft, state.mode).sizeKey === 'custom' ? formatDimensions(sizingFor(state.draft, state.mode).custom.width, sizingFor(state.draft, state.mode).custom.height) : (sizingFor(state.draft, state.mode).sizeKey?.replace('x', ' × ') ?? ''));

export { blockingReason, countError, describeUnavailableSize, outputError, parameterInvalid, STUDIO_DIGITS, unmaskableSizeError, validateCustomSize, validateSeed, waitingReason };
