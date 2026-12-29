/* SoAI - Studio draft reconciliation with the qualified catalog [frontend/assets/ts/pages/studio/state/reconcileState.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deepEqual } from '@core/primitives/equality.ts';
import { createStudioDraft } from '@pages/studio/state/studioSession.ts';
import { sizingFor, type StudioDraft, type StudioSessionState } from '@pages/studio/contracts/sessionDomain.ts';
import { fitsSize } from '@pages/studio/mappers/catalogDomain.ts';
import { aspectLockedSize, isAspectLocked, sizeChoices, sizeKey, validDimensions, type StudioDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { configuredOperationSize, currentSize, editModelForAttachments, modelById, modelsFor, operationFor, originalSize, selectedOperation, upscalePresets, upscalers } from '@pages/studio/state/selectorsDomain.ts';
import { outputError } from '@pages/studio/state/validationDomain.ts';

const reconcileOutput = (state: StudioSessionState): void => {
    const draft = sizingFor(state.draft, state.mode);
    if (draft.output.mode === 'original') draft.output = { mode: 'native' };
};

const reconcileEditOutput = (state: StudioSessionState): void => {
    const { editSizing, references } = state.draft;
    const { output } = editSizing;
    const isRecordedForCurrentImages = output.mode === 'custom' && output.aspect === undefined && references.length > 0;
    if (output.mode !== 'custom' || isRecordedForCurrentImages) return;
    const reference = originalSize(state);
    const longest = Math.max(output.width, output.height);
    const fitted = reference === null || !validDimensions(output) || isAspectLocked(reference, output) ? null : aspectLockedSize(reference, reference.width >= reference.height ? { width: longest } : { height: longest });
    editSizing.output = { ...output, ...fitted, aspect: 'original' };
};

const reconcileSize = (state: StudioSessionState, { chooseUsableSize = false }: { chooseUsableSize?: boolean } = {}): void => {
    if (state.mode === 'upscale') return;
    if (state.mode === 'edit') reconcileEditOutput(state);
    else reconcileOutput(state);
    const operation = selectedOperation(state);
    if (operation?.size == null) return;
    const { size } = operation;
    const choices = sizeChoices(size);
    const draft = sizingFor(state.draft, state.mode);
    const useConfiguredSize = draft.sizeKey === null;
    const budget = state.catalog?.maximumOutputPixels ?? Number.MAX_SAFE_INTEGER;
    const usable = (candidate: StudioDimensions): boolean => fitsSize(candidate.width, candidate.height, size) && candidate.width * candidate.height <= budget;
    const configured = configuredOperationSize(operation);
    if (draft.sizeKey === null && state.mode === 'edit') return;
    if (size.type === 'fixed' && draft.sizeKey === 'custom') {
        const key = sizeKey(draft.custom.width, draft.custom.height);
        if (choices.some((choice) => choice.key === key)) draft.sizeKey = key;
    } else if (size.type === 'grid' && draft.sizeKey !== null && draft.sizeKey !== 'custom' && !choices.some((choice) => choice.key === draft.sizeKey)) {
        const [width, height] = draft.sizeKey.split('x').map(Number);
        if (width !== undefined && height !== undefined && Number.isInteger(width) && Number.isInteger(height)) draft.custom = { width, height };
        draft.sizeKey = 'custom';
    }
    if (state.mode === 'edit' || (!chooseUsableSize && draft.sizeKey !== null)) return;
    const selected = currentSize(state);
    if (selected === null || !usable(selected)) {
        if (useConfiguredSize && configured !== null && usable(configured)) {
            const key = sizeKey(configured.width, configured.height);
            draft.sizeKey = choices.some((choice) => choice.key === key) ? key : 'custom';
            if (draft.sizeKey === 'custom') draft.custom = configured;
        } else {
            draft.sizeKey = choices.find(usable)?.key ?? null;
        }
        if (draft.sizeKey === null && size.type === 'grid') {
            const { minimum, alignment } = size;
            const alignedMinimum = { width: Math.ceil(minimum.width / alignment.width) * alignment.width, height: Math.ceil(minimum.height / alignment.height) * alignment.height };
            if (usable(alignedMinimum)) {
                draft.custom = alignedMinimum;
                draft.sizeKey = 'custom';
            }
        }
    }
    if (chooseUsableSize && draft.output.mode !== 'native' && outputError(state) !== null) draft.output = { mode: 'native' };
};

const reconcileUpscale = (state: StudioSessionState): void => {
    const upscale = state.draft.upscale;
    const options = upscalers(state);
    if (!options.some((model) => model.id === upscale.modelId)) {
        if (upscale.chosen && state.catalog?.unavailable.some((model) => model.id === upscale.modelId && model.operations[operationFor('upscale')]?.some((exclusion) => exclusion.reason === 'image_backend_unavailable'))) return;
        upscale.modelId = options[0]?.id ?? null;
        upscale.chosen = false;
        upscale.target = null;
    }
    const factors = upscalePresets(modelById(state, upscale.modelId));
    if (upscale.factor === null || !factors.includes(upscale.factor)) upscale.factor = factors.at(-1) ?? null;
};

const reconcileEditAttachmentModel = (state: StudioSessionState): void => {
    const editor = editModelForAttachments(state);
    if (editor !== null) state.draft.modelId = editor.id;
};

const reconcileModel = (state: StudioSessionState): void => {
    if (state.mode === 'upscale') {
        reconcileUpscale(state);
        return;
    }
    const draft = state.draft;
    if (state.mode === 'edit' && draft.references.length > 0) reconcileEditAttachmentModel(state);
    if (draft.modelId !== null && modelById(state, draft.modelId) === null) {
        draft.rememberedModelId ??= draft.modelId;
        draft.modelId = null;
    }
    const eligible = modelsFor(state, operationFor(state.mode));
    const remembered = modelById(state, draft.rememberedModelId);
    if (remembered !== null && eligible.includes(remembered)) {
        draft.modelId = remembered.id;
        draft.rememberedModelId = null;
    } else draft.modelId ??= (eligible[0] ?? remembered)?.id ?? null;
    reconcileSize(state);
};

const resetStudioComposerDraft = (state: StudioSessionState): StudioDraft => {
    const current = state.draft;
    const draft = createStudioDraft();
    const { modelId, rememberedModelId, translateModel, upscalerId } = current;
    Object.assign(draft, { modelId, rememberedModelId, translateModel, upscalerId });
    draft.editSizing.upscalerId = current.editSizing.upscalerId;
    Object.assign(draft.upscale, { modelId: current.upscale.modelId, chosen: current.upscale.chosen });
    if (state.mode === 'upscale' || current.upscale.factor !== null) draft.upscale.factor = upscalePresets(modelById(state, draft.upscale.modelId)).at(-1) ?? null;
    if (state.mode === 'create' || current.sizeKey !== null) reconcileSize({ ...state, mode: 'create', draft });
    return draft;
};

const canClearStudioComposer = (state: StudioSessionState, reset = resetStudioComposerDraft(state)): boolean => !deepEqual(state.draft, { ...reset, outputOpen: state.draft.outputOpen });

export { canClearStudioComposer, resetStudioComposerDraft, reconcileEditAttachmentModel, reconcileEditOutput, reconcileModel, reconcileSize, reconcileUpscale };
