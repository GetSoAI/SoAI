/* SoAI - Studio reference and upscale source inputs [frontend/assets/ts/pages/studio/controllers/ImageInputsController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isReducedAnimationScope } from '@core/animations/speed.ts';
import { APIError } from '@core/apiError.ts';
import { createAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { createBlobSha256 } from '@core/security/blobSha256.ts';
import { i18n } from '@core/i18n/index.ts';
import type { StudioImageIntake, StudioImageIntakeCapture, StudioWorkspaceImageSelection } from '@pages/studio/contracts/imageInputDomain.ts';
import type { StudioReferenceSpec } from '@pages/studio/contracts/catalogDomain.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioImageSource } from '@pages/studio/contracts/sessionDomain.ts';
import type { ComposerFieldsController } from '@pages/studio/controllers/ComposerFieldsController.ts';
import { formatDimensions } from '@pages/studio/mappers/geometryDomain.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import { openStudioMaskEditor } from '@pages/studio/modals/maskController.ts';
import { previewStudioSelection, releaseStudioImageSource, releaseStudioMask, studioDraftSource, studioDraftSources, studioIntakeWarning, uploadStudioInput } from '@pages/studio/services/draftMediaDomain.ts';
import { isStudioMutationUncertain } from '@pages/studio/services/recoveryPolicyDomain.ts';
import { reconcileEditAttachmentModel, reconcileUpscale } from '@pages/studio/state/reconcileState.ts';
import { editModelForAttachments, selectedModel, selectedOperation } from '@pages/studio/state/selectorsDomain.ts';

type StudioInputTarget = 'references' | 'source';

const DEFAULT_TYPES: readonly string[] = ['image/png', 'image/jpeg', 'image/webp'];
const DEFAULT_REFERENCE_LIMIT = 2;

interface ImageInputsHooks {
    readonly fields: ComposerFieldsController;
    renderBar(): void;
}

class ImageInputsController {
    readonly #host: StudioPageHost;
    readonly #hooks: ImageInputsHooks;
    readonly digest = createBlobSha256();
    #previewQueue = Promise.resolve();
    readonly #uploads = new WeakMap<StudioImageSource, AbortController>();
    #sequence = 0;
    #intakes = 0;

    constructor(host: StudioPageHost, hooks: ImageInputsHooks) {
        this.#host = host;
        this.#hooks = hooks;
    }

    get intaking(): boolean {
        return this.#intakes > 0;
    }

    nextId(prefix: string): string {
        this.#sequence += 1;
        return `${prefix}:${String(Date.now())}:${String(this.#sequence)}`;
    }

    setSource(source: StudioImageSource): void {
        const { state } = this.#host;
        this.releaseSource(state.draft.upscale.source);
        state.draft.upscale.source = source;
        reconcileUpscale(state);
        const reveal = (): void => this.reveal('[data-field="source"]', 'nearest');
        if (state.mode !== 'upscale') this.#hooks.fields.setMode('upscale', false, reveal);
        else {
            this.#hooks.fields.refreshModelDependentFields(true);
            reveal();
        }
        this.#host.announce(i18n.t('studio.announce.upscaleReady', { size: formatDimensions(source.width, source.height) }));
    }

    reveal(selector: string, block: ScrollLogicalPosition): void {
        this.#host.frame(() => {
            const target = optionalStudioChild(this.#host.ui.fields, selector, HTMLElement);
            target?.scrollIntoView({ block, behavior: isReducedAnimationScope(target) ? 'auto' : 'smooth' });
        });
    }

    #attachmentSpec(target: StudioInputTarget): StudioReferenceSpec | undefined {
        const { state } = this.#host;
        return (target === 'source' ? selectedModel(state)?.operations['image_upscale'] : editModelForAttachments(state)?.operations['image_edit'])?.references;
    }

    captureIntake(target: StudioInputTarget, signal = this.#host.signal(), reportWarning = this.#host.feedback.warning): StudioImageIntake {
        const { state } = this.#host;
        const { draft, mode } = state;
        const references = draft.references;
        const source = draft.upscale.source;
        const modelId = selectedModel(state)?.id;
        const capacityFor = (maximum: number | undefined): number => (target === 'source' ? 1 : Math.max(0, (maximum ?? DEFAULT_REFERENCE_LIMIT) - draft.references.length));
        const spec = this.#attachmentSpec(target);
        const types = spec?.contentTypes ?? DEFAULT_TYPES;
        const capacity = capacityFor(spec?.maximum);
        const beginSelection = (): (() => boolean) => {
            const selection = state.intakeSequence.next();
            return () => state.intakeSequence.isActive(selection);
        };
        const isCurrent = (): boolean => {
            if (signal.aborted || !this.#host.canMutate() || state.draft !== draft || state.mode !== mode || selectedModel(state)?.id !== modelId || draft.references !== references || draft.upscale.source !== source) return false;
            const current = this.#attachmentSpec(target);
            const allowed = current?.contentTypes ?? DEFAULT_TYPES;
            return capacityFor(current?.maximum) === capacity && allowed.length === types.length && allowed.every((type) => types.includes(type));
        };
        const attach = async (files: readonly File[], workspace?: StudioWorkspaceImageSelection, isSelectionCurrent?: () => boolean): Promise<boolean> => {
            if (!isCurrent() || isSelectionCurrent?.() === false) return false;
            const hasAccess = (): boolean => (workspace === undefined ? state.access.submit : state.access.readFiles);
            if (!hasAccess()) {
                reportWarning(i18n.t('studio.blocking.notAllowed'));
                return false;
            }
            const ownsToken = isSelectionCurrent ?? beginSelection();
            const accepted = files.filter((file) => types.includes(file.type));
            const taken = accepted.slice(0, capacity);
            const ownsSelection = (): boolean => ownsToken() && isCurrent() && hasAccess();
            const pending = this.#previewQueue.then(() => previewStudioSelection(taken, () => this.nextId('upload'), ownsSelection, workspace?.references));
            this.#previewQueue = pending.then(
                () => undefined,
                () => undefined
            );
            const previews = await pending;
            const sources = previews.flatMap((preview) => (preview?.type === 'ready' ? [preview.source] : []));
            if (!ownsSelection()) {
                for (const candidate of sources) releaseStudioImageSource(candidate);
                if (!signal.aborted && this.#host.isCurrent() && ownsToken()) this.#host.feedback.info(i18n.t('studio.references.changed'));
                return false;
            }
            for (const preview of previews) if (preview?.type === 'unreadable') this.#host.feedback.handle(preview.error, 'StudioPreviewImage', { severity: 'warn' });
            const [first] = sources;
            const warning = studioIntakeWarning(files.length - accepted.length, taken.length - sources.length, accepted.length - taken.length + (workspace?.overflow ?? 0), target, capacity);
            if (warning !== '') (first === undefined ? reportWarning : this.#host.feedback.warning)(warning);
            if (first === undefined) return false;
            state.draftSequence.invalidate();
            if (target === 'source') this.setSource(first);
            else {
                draft.references = [...references, ...sources];
                if (state.mode !== 'edit') this.#hooks.fields.setMode('edit');
                else {
                    reconcileEditAttachmentModel(state);
                    this.#hooks.fields.refreshModelDependentFields(true);
                }
            }
            if (workspace === undefined) for (const candidate of sources) this.#upload(candidate);
            return true;
        };
        const acquire: StudioImageIntake['acquire'] = async (files, workspace, isSelectionCurrent) => {
            this.#intakes += 1;
            this.#hooks.renderBar();
            try {
                return await attach(files, workspace, isSelectionCurrent);
            } finally {
                this.#intakes -= 1;
                if (this.#host.isCurrent()) this.#hooks.renderBar();
            }
        };
        return { types, capacity, isCurrent, acquire, beginSelection };
    }

    add(files: readonly File[], target: StudioInputTarget): void {
        const { acquire } = this.captureIntake(target);
        this.#host.run('StudioAddImages', async () => void (await acquire(files)));
    }

    #upload(source: StudioImageSource): void {
        const file = source.file;
        if (file === null || !this.#host.canMutate() || !this.#host.state.access.submit) return;
        const controller = new AbortController();
        this.#uploads.set(source, controller);
        source.upload = 'uploading';
        const retained = (): boolean => studioDraftSource(this.#host.state.draft, source.id) === source && this.#uploads.get(source) === controller;
        const mountSignal = this.#host.signal();
        let uploadStarted = false;
        const abandon = (): void => {
            if (retained()) source.upload = uploadStarted ? 'unconfirmed' : 'failed';
        };
        mountSignal.addEventListener('abort', abandon, { once: true });
        this.#host.run(`StudioUpload:${source.id}`, async (signal) => {
            try {
                const sha256 = this.#host.state.draft.references.includes(source) ? await runWithAbortSignalScope([signal, controller.signal], (active) => this.digest(file, active)) : null;
                const beginUpload = (): void => {
                    if (!this.#host.isCurrent() || !retained()) throw createAbortError();
                    uploadStarted = true;
                };
                const path = await runWithAbortSignalScope([signal, controller.signal], (active) => uploadStudioInput(file, active, this.#host.api.fileExplorer, this.digest, beginUpload));
                if (this.#host.isCurrent() && retained() && !controller.signal.aborted) Object.assign(source, { path, sha256, upload: 'ready' });
            } catch (error) {
                if (!this.#host.isCurrent() || !retained() || controller.signal.aborted) return;
                const failure = ensureError(error);
                source.upload = uploadStarted && (isStudioMutationUncertain(failure) || (failure instanceof APIError && (failure.code === 'file_publication_uncertain' || failure.code === 'file_cleanup_incomplete'))) ? 'unconfirmed' : 'failed';
                this.#host.feedback.handle(failure, 'StudioUpload');
            } finally {
                mountSignal.removeEventListener('abort', abandon);
                if (this.#uploads.get(source) === controller) this.#uploads.delete(source);
            }
            if (this.#host.isCurrent() && studioDraftSource(this.#host.state.draft, source.id) === source) this.#hooks.fields.refreshModelDependentFields(true);
        });
    }

    readonly releaseSource = (source: StudioImageSource | null): void => {
        if (source !== null) this.#uploads.get(source)?.abort();
        releaseStudioImageSource(source);
    };

    retry(id: string): void {
        const source = studioDraftSource(this.#host.state.draft, id);
        if (source?.upload !== 'failed') return;
        this.#upload(source);
        this.#hooks.fields.refreshModelDependentFields(true);
    }

    remove(id: string): void {
        const draft = this.#host.state.draft;
        if (draft.upscale.source?.id === id) {
            this.#host.state.draftSequence.invalidate();
            this.releaseSource(draft.upscale.source);
            draft.upscale.source = null;
            reconcileUpscale(this.#host.state);
            this.#hooks.fields.refreshModelDependentFields(true);
            return;
        }
        const index = draft.references.findIndex((source) => source.id === id);
        if (index < 0) return;
        this.#host.state.draftSequence.invalidate();
        this.releaseSource(draft.references[index] ?? null);
        draft.references = draft.references.filter((source) => source.id !== id);
        if (index === 0) draft.editSizing.output = { mode: 'original' };
        if (index === 0 && (draft.mask !== null || draft.maskNeedsReplacement)) this.removeMask();
        else this.#hooks.fields.refreshModelDependentFields(true);
    }

    removeOutputs(taskId: string, index?: number): void {
        for (const { id, sourceOutput } of [...studioDraftSources(this.#host.state.draft)]) if (sourceOutput?.taskId === taskId && (index === undefined || sourceOutput.index === index)) this.remove(id);
    }

    move(id: string, delta: -1 | 1): void {
        const draft = this.#host.state.draft;
        const index = draft.references.findIndex((source) => source.id === id);
        this.#host.run('StudioMoveReference', async () => {
            if (!(await this.reorder(index, index + delta)) || !this.#host.isCurrent()) return;
            optionalStudioChild(this.#host.ui.fields, `[data-reference="${CSS.escape(id)}"] .studio-output-actions button`, HTMLElement)?.focus({ preventScroll: true });
        });
    }

    async reorder(from: number, to: number, confirmMask = true): Promise<boolean> {
        const { draft } = this.#host.state;
        const original = draft.references;
        if (from < 0 || to < 0 || from >= original.length || to >= original.length || from === to) return false;
        const sequence = this.#host.state.draftSequence.next();
        if (from === 0 || to === 0) {
            const { mask } = draft;
            if (mask !== null) {
                if (!confirmMask || !(await this.#host.confirm({ title: i18n.t('studio.references.maskTitle'), message: i18n.t('studio.references.maskMessage'), confirmText: i18n.t('studio.references.removeMask'), variant: 'delete', confirmVariant: 'ui-variant-warning' }))) return false;
                if (!this.#host.canMutate() || !this.#host.state.draftSequence.isActive(sequence) || draft !== this.#host.state.draft || draft.references !== original || draft.mask !== mask) return false;
                releaseStudioMask(mask);
            }
            draft.mask = null;
            draft.maskNeedsReplacement = false;
        }
        const references = [...draft.references];
        const [moved] = references.splice(from, 1);
        if (moved === undefined) return false;
        references.splice(to, 0, moved);
        draft.references = references;
        this.#hooks.fields.refreshModelDependentFields(true);
        return true;
    }

    paintMask(openAttachment: (capture: StudioImageIntakeCapture) => void): void {
        const { state } = this.#host;
        const { draft } = state;
        const reference = draft.references[0];
        const operation = selectedOperation(state);
        if (!this.#host.canMutate() || !state.access.submit || state.mode !== 'edit' || operation === null || operation.maskMode === 'forbidden' || reference?.upload !== 'ready') return;
        const { mask, maskNeedsReplacement, modelId } = draft;
        openStudioMaskEditor(this.#host, {
            reference,
            mask,
            openAttachment,
            isCurrent: () => this.#host.canMutate() && state.access.submit && state.mode === 'edit' && state.draft === draft && draft.references[0] === reference && draft.mask === mask && draft.maskNeedsReplacement === maskNeedsReplacement && draft.modelId === modelId && selectedOperation(state)?.maskMode === operation.maskMode,
            upload: (file, signal) => uploadStudioInput(file, signal, this.#host.api.fileExplorer, this.digest),
            apply: (next) => {
                state.draftSequence.invalidate();
                releaseStudioMask(mask);
                draft.mask = next;
                draft.maskNeedsReplacement = false;
                this.#hooks.fields.refreshModelDependentFields(true);
            }
        });
    }

    removeMask(): void {
        const draft = this.#host.state.draft;
        if (!draft.maskNeedsReplacement && draft.mask === null) return;
        this.#host.state.draftSequence.invalidate();
        releaseStudioMask(draft.mask);
        draft.mask = null;
        draft.maskNeedsReplacement = false;
        this.#hooks.fields.refreshModelDependentFields(true);
    }
}

export { ImageInputsController };
export type { StudioInputTarget };
