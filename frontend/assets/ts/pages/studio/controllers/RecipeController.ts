/* SoAI - Restore Studio job settings in the composer [frontend/assets/ts/pages/studio/controllers/RecipeController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { StudioImageRequest, StudioInputReference } from '@core/api/contracts/studioContracts.ts';
import { i18n } from '@core/i18n/index.ts';
import { TUNABLE_ROLES } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import { sizingFor, type StudioDraft, type StudioImageSource, type StudioJob, type StudioMode } from '@pages/studio/contracts/sessionDomain.ts';
import type { ComposerFieldsController } from '@pages/studio/controllers/ComposerFieldsController.ts';
import type { ImageInputsController } from '@pages/studio/controllers/ImageInputsController.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { sizeKey } from '@pages/studio/mappers/geometryDomain.ts';
import { jobCount, jobPrompt, originalTranslatedPrompt } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { replayRequest } from '@pages/studio/mappers/requestReplayDomain.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import { releaseStudioImageSource, releaseUnusedDraftSources, studioDraftSources } from '@pages/studio/services/draftMediaDomain.ts';
import { canClearStudioComposer, reconcileSize, reconcileUpscale, resetStudioComposerDraft } from '@pages/studio/state/reconcileState.ts';
import { modeFor, seedReusable } from '@pages/studio/state/selectorsDomain.ts';
import { createStudioDraft } from '@pages/studio/state/studioSession.ts';

const applyRecipe = (draft: StudioDraft, request: StudioImageRequest, prompt: string | null, originalNegative: string | null, variation: boolean, outputSeed: string | null): void => {
    const { parameters } = request;
    draft.noisePercent = request.noisePercent ?? 0;
    for (const role of TUNABLE_ROLES) {
        const value = parameters[role] ?? request.overrides[role];
        if (typeof value === 'number' && Number.isFinite(value)) draft.overrides[role] = value;
    }
    const seedValue = outputSeed ?? parameters['image_seed'] ?? request.overrides['image_seed'];
    const seed = typeof seedValue === 'string' || (typeof seedValue === 'number' && Number.isSafeInteger(seedValue)) ? String(seedValue) : null;
    if (!variation && seedReusable(seed)) {
        draft.seedMode = 'fixed';
        draft.seed = seed;
    }
    if (request.operation === 'image_upscale') {
        draft.upscale.modelId = request.model;
        draft.upscale.chosen = true;
        draft.upscale.factor = typeof parameters['scale_factor'] === 'number' ? parameters['scale_factor'] : null;
        draft.upscale.target = { ...request.target };
        return;
    }
    draft.modelId = request.model;
    draft.prompt = prompt ?? request.prompt;
    draft.count = request.totalCount ?? 1;
    const negative = originalNegative ?? parameters['negative_prompt'] ?? request.overrides['negative_prompt'];
    if (typeof negative === 'string') draft.negative = negative;
    const sizing = sizingFor(draft, modeFor(request.operation));
    const width = parameters['width'];
    const height = parameters['height'];
    if (typeof width === 'number' && typeof height === 'number') {
        sizing.sizeKey = sizeKey(width, height);
        sizing.custom = { width, height };
    }
    const output = request.followUpUpscale?.outputSize ?? request.outputSize;
    sizing.output = output === undefined ? { mode: 'native' } : { mode: 'custom', ...output };
    sizing.upscalerId = request.followUpUpscale?.model ?? null;
};

class RecipeController {
    readonly #host: StudioPageHost;
    readonly #jobs: JobsController;
    readonly #fields: ComposerFieldsController;
    readonly #inputs: Pick<ImageInputsController, 'releaseSource'>;

    constructor(host: StudioPageHost, jobs: JobsController, fields: ComposerFieldsController, inputs: Pick<ImageInputsController, 'releaseSource'>) {
        this.#host = host;
        this.#jobs = jobs;
        this.#fields = fields;
        this.#inputs = inputs;
    }

    use(job: StudioJob, variation: boolean, outputSeed: string | null = null): void {
        const sequence = this.#host.state.draftSequence.next();
        this.#host.run('StudioReuseRecipe', async () => {
            const detail = await this.#jobs.load(job);
            if (!this.#host.isCurrent() || !this.#host.state.draftSequence.isActive(sequence)) return;
            const request = job.local?.request ?? (detail?.requested ? replayRequest(detail.requested, jobCount(job)) : null);
            if (request === null || (variation && request.operation === 'image_upscale')) {
                this.#host.feedback.warning(i18n.t('studio.job.retryUnavailable'));
                return;
            }
            const restored = request.operation === 'image_upscale' && detail?.resolvedParameters != null ? { ...request, parameters: { ...detail.resolvedParameters, ...request.overrides, ...request.parameters } } : request;
            this.#apply(job, restored, variation, outputSeed);
        });
    }

    #source(reference: StudioInputReference, candidates: readonly StudioImageSource[]): StudioImageSource | null {
        const source = candidates.find((candidate) => candidate.upload === 'ready' && candidate.path === reference.workspacePath && (reference.expectedSha256 === undefined || candidate.sha256 === reference.expectedSha256));
        if (source === undefined) return null;
        const bytes = source.file ?? source.preview;
        return bytes === undefined ? { ...source } : { ...source, src: URL.createObjectURL(bytes) };
    }

    #apply(job: StudioJob, request: StudioImageRequest, variation: boolean, outputSeed: string | null): void {
        const state = this.#host.state;
        const candidates = [...studioDraftSources(state.draft), ...(job.local?.draft == null ? [] : studioDraftSources(job.local.draft))];
        const draft = createStudioDraft();
        const negative = job.local?.request.operation !== 'image_upscale' && job.local?.request.translation !== undefined ? (job.local.draft?.negative ?? null) : null;
        applyRecipe(draft, request, jobPrompt(job), originalTranslatedPrompt(job, 'negative_item_id') ?? negative, variation, outputSeed);
        if (request.operation === 'image_edit') {
            const restored = request.references.map((reference, index) => {
                const source = this.#source(reference, candidates);
                return source === null ? null : { ...source, id: `recipe:${String(index)}:${source.id}` };
            });
            if (restored.every((source): source is StudioImageSource => source !== null)) draft.references = restored;
            else {
                for (const source of restored) releaseStudioImageSource(source);
            }
            draft.maskNeedsReplacement = request.mask !== null && request.mask !== undefined;
        }
        if (request.operation === 'image_upscale') draft.upscale.source = this.#source(request.source, candidates);
        this.#replace(draft, modeFor(request.operation));
    }

    clearComposer(): void {
        const { state } = this.#host;
        if (!state.preferences.showClearButton || !this.#host.canMutate() || this.#fields.switching) return;
        const draft = resetStudioComposerDraft(state);
        if (canClearStudioComposer(state, draft)) this.replaceDraft(draft, state.mode);
    }

    replaceDraft(draft: StudioDraft, mode: StudioMode): void {
        this.#host.state.draftSequence.invalidate();
        this.#replace(draft, mode);
    }

    #replace(draft: StudioDraft, mode: StudioMode): void {
        const state = this.#host.state;
        const previousDraft = state.draft;
        Object.assign(state, { draft, mode, advancedOpen: false });
        if (mode === 'upscale') reconcileUpscale(state);
        else reconcileSize(state);
        releaseUnusedDraftSources(previousDraft, draft, this.#inputs.releaseSource);
        this.#fields.syncModeSwitch();
        this.#fields.rerenderAll(() => {
            const { fields, section } = this.#host.ui;
            const target = optionalStudioChild(fields, '#studio-prompt', HTMLTextAreaElement) ?? optionalStudioChild(section, `#studio-mode-${this.#host.state.mode}`, HTMLElement);
            target?.focus({ preventScroll: true });
        });
    }
}

export { RecipeController };
