/* SoAI - Studio draft to admission request mapping [frontend/assets/ts/pages/studio/services/requestBuilderDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isStudioSeedText, STUDIO_SEED_MAX, type StudioImageRequest, type StudioInputReference } from '@core/api/contracts/studioContracts.ts';
import type { StudioDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import type { JsonObject } from '@core/types/jsonValues.ts';
import { TUNABLE_ROLES } from '@pages/studio/contracts/catalogDomain.ts';
import { sizingFor, type StudioImageSource, type StudioSubmissionInput, type StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { currentSize, outputPlan, selectedModel, selectedOperation, seedTakesValue, tunableParameterSpec, upscaleTarget } from '@pages/studio/state/selectorsDomain.ts';

interface StudioCapturedSubmission {
    readonly request: StudioImageRequest;
    readonly local: StudioSubmissionInput;
}

const inputReference = (source: StudioImageSource): StudioInputReference => ({ workspacePath: source.path ?? '', ...(source.sha256 === null ? {} : { expectedSha256: source.sha256 }) });

const roleParameters = (state: StudioSessionState, native: StudioDimensions | null): JsonObject => {
    const operation = selectedOperation(state);
    const parameters: JsonObject = {};
    if (operation === null) return parameters;
    if (native !== null && operation.parameters.has('width') && operation.parameters.has('height')) {
        parameters['width'] = native.width;
        parameters['height'] = native.height;
    }
    for (const role of TUNABLE_ROLES) {
        const spec = tunableParameterSpec(state, role);
        if (spec === null) continue;
        const value = state.draft.overrides[role];
        if (value !== undefined && value !== spec.defaultValue) parameters[role] = value;
    }
    const negative = state.draft.negative.trim();
    if (operation.parameters.has('negative_prompt') && negative !== '') parameters['negative_prompt'] = negative;
    if (operation.parameters.has('image_seed') && seedTakesValue(state.draft.seedMode)) parameters['image_seed'] = state.draft.seed.trim();
    return parameters;
};

const baseLocal = (state: StudioSessionState, request: StudioImageRequest): StudioSubmissionInput => ({
    prompt: request.operation === 'image_upscale' ? null : request.prompt,
    usedPrompt: null,
    translatedWith: null,
    count: 1,
    width: null,
    height: null,
    source: null,
    factor: null,
    masked: false,
    request,
    draft: structuredClone({ ...state.draft, mask: null }),
    mode: state.mode
});

const deliverySettings = (state: StudioSessionState): Pick<StudioImageRequest, 'noisePercent' | 'deliveryFormat' | 'deliveryQuality'> => {
    const encoding = state.preferences.outputEncoding;
    return { noisePercent: state.draft.noisePercent, deliveryFormat: encoding.format, ...('quality' in encoding ? { deliveryQuality: encoding.quality } : {}) };
};

const captureUpscale = (state: StudioSessionState, model: string): StudioCapturedSubmission | null => {
    const { source, factor } = state.draft.upscale;
    const target = upscaleTarget(state);
    if (source === null || factor === null || target === null) return null;
    const request: StudioImageRequest = { operation: 'image_upscale', model, ...deliverySettings(state), parameters: roleParameters(state, null), overrides: {}, source: inputReference(source), target, ...(source.sourceOutput === null ? {} : { sourceOutput: source.sourceOutput }) };
    return { request, local: { ...baseLocal(state, request), width: target.width, height: target.height, source: { src: source.src, label: source.name, width: source.width, height: source.height }, factor } };
};

const captureSubmission = (state: StudioSessionState): StudioCapturedSubmission | null => {
    const model = selectedModel(state);
    if (model === null) return null;
    if (state.mode === 'upscale') return captureUpscale(state, model.id);
    const prompt = state.draft.prompt.trim();
    const references = state.draft.references;
    const first = references[0] ?? null;
    const plan = outputPlan(state);
    const followUpModel = plan?.kind === 'upscaler' ? sizingFor(state.draft, state.mode).upscalerId : (plan?.chain?.id ?? null);
    const delivery = plan === null || plan.kind === 'native' ? {} : followUpModel !== null ? { followUpUpscale: { model: followUpModel, outputSize: { ...plan.output } } } : { outputSize: { ...plan.output } };
    const delivered = plan === null ? null : 'followUpUpscale' in delivery ? plan.interim : plan.output;
    const common = { model: model.id, ...deliverySettings(state), parameters: roleParameters(state, plan?.native ?? currentSize(state)), overrides: {}, prompt, totalCount: state.draft.count, ...delivery };
    const request: StudioImageRequest = state.mode === 'edit' ? { operation: 'image_edit', ...common, references: references.map(inputReference), mask: state.draft.mask?.path ? { workspacePath: state.draft.mask.path } : null, ...(first?.sourceOutput ? { sourceOutput: first.sourceOutput } : {}) } : { operation: 'image_generation', ...common };
    const local = baseLocal(state, request);
    return {
        request,
        local: { ...local, count: state.draft.count, width: delivered?.width ?? first?.width ?? null, height: delivered?.height ?? first?.height ?? null, source: state.mode === 'edit' && first !== null ? { src: first.src, label: first.name, width: first.width, height: first.height } : null, masked: state.mode === 'edit' && state.draft.mask !== null }
    };
};

const advancedSeed = (seed: string, count: number): string | null => {
    if (!isStudioSeedText(seed)) return null;
    const next = BigInt(seed) + BigInt(count);
    return String(next > STUDIO_SEED_MAX ? 0n : next);
};

export { advancedSeed, captureSubmission };
export type { StudioCapturedSubmission };
