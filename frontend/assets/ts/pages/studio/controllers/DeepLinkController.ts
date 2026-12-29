/* SoAI - Studio task deep links with inline transient-failure retry [frontend/assets/ts/pages/studio/controllers/DeepLinkController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { insertWithPresence, removeWithPresence } from '@core/animations/presence/public.ts';
import { LatestRequestController } from '@core/concurrency/latestRequest.ts';
import { isAbortError, runWithAbortSignalScope } from '@core/errors/abort.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { i18n } from '@core/i18n/index.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { STUDIO_ACTIONS } from '@pages/studio/actions.ts';
import type { StudioPageController } from '@pages/studio/controllers/StudioPageController.ts';
import type { ViewerController } from '@pages/studio/controllers/ViewerController.ts';
import { optionalStudioChild } from '@pages/studio/dom.ts';
import { isStudioOutputAvailableForHandoff } from '@pages/studio/mappers/jobPresentationDomain.ts';
import { requireSingleRootElement } from '@core/dom/parseSingleRootElement.ts';
import { button } from '@pages/studio/rendering/studioMarkupDomain.ts';
import { isTransientStudioFailure } from '@pages/studio/services/recoveryPolicyDomain.ts';
import { beginStudioImageHandoff } from '@pages/studio/state/studioSession.ts';

type StudioOutputLink = Readonly<{ type: 'output'; task: string; output: string | undefined; intent: string | undefined }>;
type StudioDeepLink = StudioOutputLink | Readonly<{ type: 'image'; path: string }>;

const DEEP_LINK_NOTICE = 'deep-link';

class DeepLinkController {
    readonly #controller: StudioPageController;
    readonly #viewer: ViewerController;
    readonly #requests = new LatestRequestController();
    #failed: StudioDeepLink | null = null;

    constructor(controller: StudioPageController, viewer: ViewerController) {
        this.#controller = controller;
        this.#viewer = viewer;
    }

    open(link: StudioDeepLink): void {
        const { host } = this.#controller;
        const ownsHandoff = link.type === 'image' || link.intent === 'edit' || link.intent === 'upscale' ? beginStudioImageHandoff(host.state) : undefined;
        this.#failed = null;
        const notice = optionalStudioChild(host.ui.restoreHost, `:scope > [data-presence-key="${DEEP_LINK_NOTICE}"]:not([data-presence-state="exiting"])`, HTMLElement);
        if (notice !== null) removeWithPresence(notice);
        host.run(
            'StudioOpenLink',
            async (signal) =>
                void (await this.#requests.runLatest(async (run) => {
                    try {
                        await runWithAbortSignalScope([signal, run.signal], (active) => (link.type === 'image' ? this.#controller.handoff.editWorkspaceImage(link.path, active, ownsHandoff ?? beginStudioImageHandoff(host.state)) : this.#open(link, active, ownsHandoff)));
                    } catch (error) {
                        if (ownsHandoff?.() === false) return;
                        const runtimeError = ensureError(error);
                        if (isAbortError(runtimeError) || run.isStale() || !host.isCurrent() || !isTransientStudioFailure(runtimeError)) throw runtimeError;
                        this.#failed = link;
                        host.feedback.handle(runtimeError, 'StudioOpenLink', { severity: 'warn' });
                        insertWithPresence(host.ui.restoreHost, requireSingleRootElement({ documentRef: host.documentRef, html: uiHtml`<div class="form-disclaimer form-disclaimer-warning studio-job-notice" data-presence-key="${DEEP_LINK_NOTICE}" data-has-action="true" role="status"><span>${i18n.t('studio.link.openFailed')}</span>${button(i18n.t('common.retry'), { action: STUDIO_ACTIONS.retryLink, small: true, icon: 'refresh' })}</div>` }));
                    }
                }))
        );
    }

    retry(): void {
        if (this.#failed !== null) this.open(this.#failed);
    }

    async #open({ task: taskId, output, intent }: StudioOutputLink, signal: AbortSignal, ownsHandoff: (() => boolean) | undefined): Promise<void> {
        const { host, jobs, stage, handoff } = this.#controller;
        const outputNumber = output === undefined ? 1 : Number(output);
        if (taskId.trim() === '' || !Number.isSafeInteger(outputNumber) || outputNumber < 1 || (intent !== undefined && intent !== 'edit' && intent !== 'upscale')) {
            host.feedback.warning(i18n.t('studio.job.recordUnavailable'));
            return;
        }
        const detail = await host.api.studio.get(taskId, { signal });
        if (signal.aborted || !host.isCurrent() || ownsHandoff?.() === false) return;
        if (detail.taskId !== taskId) throw new TypeError('Studio returned a different job identity');
        const job = jobs.ensureForTask(detail);
        if (job === null) return;
        const index = outputNumber - 1;
        if (!detail.imageUnavailable && detail.outputProgress !== null) {
            if (!(await jobs.loadOutputPage(job, detail, index, signal))) return;
        } else jobs.apply(job, detail);
        if (signal.aborted || !host.isCurrent() || ownsHandoff?.() === false) return;
        if (intent !== undefined && !isStudioOutputAvailableForHandoff(job, index)) {
            host.feedback.warning(i18n.t('studio.viewer.loadFailed'));
            return;
        }
        stage.show(job, { scroll: true });
        if (intent === 'edit') handoff.editOutput(job, index, ownsHandoff);
        else if (intent === 'upscale') handoff.upscaleOutput(job, index, ownsHandoff);
        else if (output !== undefined) this.#viewer.open(job, index);
    }
}

export { DeepLinkController };
export type { StudioDeepLink };
