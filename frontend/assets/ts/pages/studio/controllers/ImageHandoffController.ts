/* SoAI - Studio results and workspace images handed to the composer [frontend/assets/ts/pages/studio/controllers/ImageHandoffController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { basenameVirtualPath } from '@core/fileexplorerbrowser/paths.ts';
import { i18n } from '@core/i18n/index.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioImageSource, StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import type { ComposerFieldsController } from '@pages/studio/controllers/ComposerFieldsController.ts';
import type { ImageInputsController } from '@pages/studio/controllers/ImageInputsController.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import { isStudioOutputAvailableForHandoff, jobCount, jobTitle, outputAt } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { releaseStudioImageSource, releaseStudioMask } from '@pages/studio/services/draftMediaDomain.ts';
import type { StudioOutputMedia } from '@pages/studio/services/outputMediaManager.ts';
import { loadWorkspaceImageSource } from '@pages/studio/services/workspaceImageIntakeDomain.ts';
import { reconcileEditAttachmentModel, reconcileSize } from '@pages/studio/state/reconcileState.ts';
import { draftIsEmpty } from '@pages/studio/state/selectorsDomain.ts';
import { beginStudioImageHandoff, changeStudioMode, createEditSizing } from '@pages/studio/state/studioSession.ts';

interface ImageHandoffDependencies {
    readonly inputs: ImageInputsController;
    readonly jobs: JobsController;
    readonly media: StudioOutputMedia;
    readonly fields: ComposerFieldsController;
}

class ImageHandoffController {
    readonly #host: StudioPageHost;
    readonly #dependencies: ImageHandoffDependencies;

    constructor(host: StudioPageHost, dependencies: ImageHandoffDependencies) {
        this.#host = host;
        this.#dependencies = dependencies;
    }

    async #outputSource(job: StudioJob, index: number, isCurrent: () => boolean): Promise<StudioImageSource | null> {
        const { inputs, jobs, media: outputMedia } = this.#dependencies;
        const taskId = job.taskId;
        if (taskId === null || !isCurrent()) return null;
        if (job.detail === null) await jobs.load(job);
        const output = outputAt(job, index);
        if (!isCurrent() || output?.type !== 'produced' || output.workspacePath === null || !isStudioOutputAvailableForHandoff(job, index)) return null;
        const media = await outputMedia.load(this.#host, taskId, index);
        const current = outputAt(job, index);
        if (!isCurrent() || current?.type !== 'produced' || current.workspacePath !== output.workspacePath || current.sha256 !== output.sha256) return null;
        if (media.type === 'ready' && outputMedia.owns(taskId, index, media.response)) {
            const title = jobTitle(job);
            const name = title === '' ? basenameVirtualPath(output.workspacePath) : jobCount(job) > 1 ? i18n.t('studio.references.outputName', { title, index: i18n.formatNumber(index + 1) }) : title;
            return { id: inputs.nextId('output'), name, src: '', width: output.width, height: output.height, path: output.workspacePath, sha256: output.sha256, sourceOutput: { taskId, index }, upload: 'ready', file: null, preview: media.response.body };
        }
        if (media.type === 'failed') this.#host.feedback.handle(media.error, 'StudioOutputHandoff', { severity: 'warn' });
        if (media.type === 'failed' || media.type === 'missing') this.#host.feedback.warning(i18n.t('studio.viewer.loadFailed'));
        return null;
    }

    async #edit(ownsHandoff: () => boolean, load: (isCurrent: () => boolean) => Promise<StudioImageSource | null>, isAvailable: () => boolean): Promise<void> {
        const { inputs, fields } = this.#dependencies;
        const { state } = this.#host;
        const { draft, mode } = state;
        const { prompt, references, mask } = draft;
        const isCurrent = (): boolean => ownsHandoff() && this.#host.canMutate() && state.mode === mode && state.draft === draft && draft.prompt === prompt && draft.references === references && draft.mask === mask;
        const source = await load(isCurrent);
        if (source === null) return;
        let attached = false;
        try {
            if (!isCurrent()) return;
            if (!draftIsEmpty(state) && !(await this.#host.confirm({ title: i18n.t('studio.handoff.replaceTitle'), message: i18n.t('studio.handoff.replaceMessage'), confirmText: i18n.t('studio.handoff.replaceConfirm'), variant: 'warning' }))) return;
            if (!isCurrent() || !isAvailable()) return;
            if (source.preview !== undefined) source.src = URL.createObjectURL(source.preview);
            for (const reference of references) inputs.releaseSource(reference);
            releaseStudioMask(mask);
            Object.assign(draft, { references: [source], mask: null, maskNeedsReplacement: false, prompt: '', editSizing: createEditSizing() });
            attached = true;
        } finally {
            if (!attached) releaseStudioImageSource(source);
        }
        changeStudioMode(state, 'edit');
        reconcileEditAttachmentModel(state);
        reconcileSize(state, { chooseUsableSize: true });
        fields.showDraft(() => {
            optionalStudioChild(this.#host.ui.fields, '#studio-prompt', HTMLTextAreaElement)?.focus({ preventScroll: true });
            inputs.reveal('[data-field="references"]', 'start');
        });
    }

    editOutput(job: StudioJob, index: number, ownsHandoff = beginStudioImageHandoff(this.#host.state)): void {
        if (!this.#host.canMutate()) return;
        this.#host.run('StudioOutputHandoff', async () => {
            await this.#edit(
                ownsHandoff,
                (isCurrent) => this.#outputSource(job, index, isCurrent),
                () => isStudioOutputAvailableForHandoff(job, index)
            );
        });
    }

    async editWorkspaceImage(path: string, signal: AbortSignal, ownsHandoff: () => boolean): Promise<void> {
        const { inputs } = this.#dependencies;
        const { api, feedback, state } = this.#host;
        if (!this.#host.canMutate() || !state.access.readFiles) {
            feedback.warning(i18n.t('studio.blocking.notAllowed'));
            return;
        }
        const { types } = inputs.captureIntake('references', signal);
        await this.#edit(
            ownsHandoff,
            (isCurrent) => loadWorkspaceImageSource(api.fileExplorer, path, types, inputs.digest, () => inputs.nextId('upload'), { signal, isCurrent }, feedback.warning),
            () => !signal.aborted && state.access.readFiles
        );
    }

    upscaleOutput(job: StudioJob, index: number, ownsHandoff = beginStudioImageHandoff(this.#host.state)): void {
        if (!this.#host.canMutate()) return;
        const { state } = this.#host;
        const { draft, mode } = state;
        const previous = draft.upscale.source;
        const isCurrent = (): boolean => ownsHandoff() && this.#host.canMutate() && state.draft === draft && state.mode === mode && draft.upscale.source === previous;
        this.#host.run('StudioOutputHandoff', async () => {
            const source = await this.#outputSource(job, index, isCurrent);
            if (source?.preview === undefined || !isCurrent() || !isStudioOutputAvailableForHandoff(job, index)) return;
            source.src = URL.createObjectURL(source.preview);
            this.#dependencies.inputs.setSource(source);
        });
    }
}

export { ImageHandoffController };
