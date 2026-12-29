/* SoAI - Studio job details dialog [frontend/assets/ts/pages/studio/modals/jobDetailsDomain.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { deferUntilPresenceExitsSettle } from '@core/animations/presence/public.ts';
import { copyText } from '@core/clipboard.ts';
import { replaceChildrenFromTrustedHtml } from '@core/dom/html.ts';
import { i18n } from '@core/i18n/index.ts';
import { renderModalFooterActionButton, renderModalFooterCloseButton } from '@core/modals/footerButtons.ts';
import { MODAL_HEADER_CLOSE_SELECTOR } from '@core/modals/headerButtons.ts';
import { requireModalPresenter, type ModalDefinition } from '@core/modals/modalPresenter.ts';
import { runModalSession } from '@core/modals/modalSession.ts';
import { renderModalBody, renderSplitModalFooter, renderStandardModalHeader } from '@core/modals/scaffold.ts';
import { createModalElement } from '@core/modals/scaffoldDom.ts';
import { modalUiId, modalUiSelector } from '@core/modals/uiIds.ts';
import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { setControlDisabledState } from '@core/ui/controls/disabledState.ts';
import type { StudioPageHost } from '@pages/studio/contracts/hostDomain.ts';
import type { StudioJob } from '@pages/studio/contracts/sessionDomain.ts';
import type { JobsController } from '@pages/studio/controllers/JobsController.ts';
import { requireStudioChild } from '@pages/studio/dom.ts';
import { renderStudioJobDetails } from '@pages/studio/rendering/jobDetailsWidget.ts';

const MODAL_ID = 'studio-job-details-modal';
const WORKSPACE_REQUEST_FIELDS: ReadonlySet<string> = new Set(['references', 'mask', 'source', 'source_output']);

const studioJobDetailsDefinition: ModalDefinition = {
    id: MODAL_ID,
    layout: 'md',
    initialFocusSelector: MODAL_HEADER_CLOSE_SELECTOR,
    createElement: () => {
        const closeLabel = i18n.t('common.close');
        return createModalElement({
            id: MODAL_ID,
            className: 'modal-metadata',
            rootAttributes: { 'data-page-scope': 'studio' },
            header: renderStandardModalHeader({ modalId: MODAL_ID, title: i18n.t('studio.jobMenu.details'), description: i18n.t('studio.jobDetails.description'), closeLabel }),
            body: renderModalBody('', { id: modalUiId(MODAL_ID, 'content'), className: 'modal-body--sectioned' }),
            footer: renderSplitModalFooter({
                left: renderModalFooterCloseButton({ modalId: MODAL_ID, text: closeLabel }),
                right: renderModalFooterActionButton({ id: modalUiId(MODAL_ID, 'copy'), text: i18n.t('common.copy'), variant: 'primary', disabled: true })
            })
        });
    }
};

const showStudioJobDetails = (host: StudioPageHost, controller: JobsController, jobs: readonly StudioJob[], trigger: HTMLElement, isLatest: () => boolean): void => {
    host.run('StudioJobDetails', async (signal) => {
        const entries = await Promise.all(jobs.map(async (job) => ({ job, detail: await controller.load(job) })));
        const loaded = entries.flatMap(({ job, detail }) => (detail === null ? [] : [{ job, detail }]));
        if (loaded.length === 0 || signal.aborted || !host.isCurrent() || !isLatest()) return;
        const requests = loaded.flatMap(({ detail }) => (detail.requested === null ? [] : [detail.requested]));
        await runModalSession<void>({
            owner: host.owner,
            presenter: requireModalPresenter(),
            modalId: MODAL_ID,
            signal,
            focusRestoreFallback: trigger,
            onAlreadyOpen: 'replace',
            initialResult: undefined,
            initialize: ({ modal, signal }) => {
                const body = requireStudioChild(modal, modalUiSelector(MODAL_ID, 'content'), HTMLElement);
                const copy = requireStudioChild(modal, modalUiSelector(MODAL_ID, 'copy'), HTMLButtonElement);
                const render = (): void => replaceChildrenFromTrustedHtml({ element: body, html: renderStudioJobDetails(loaded, host.state.catalog, host.state.access.readFiles) });
                render();
                modal.addEventListener('core.modal.localize', render, { signal });
                body.scrollTop = 0;
                setControlDisabledState(copy, requests.length === 0);
                if (requests.length > 0) {
                    copy.addEventListener(
                        'click',
                        () => {
                            const permitted = host.state.access.readFiles ? requests : requests.map((request) => Object.fromEntries(Object.entries(request).filter(([field]) => !WORKSPACE_REQUEST_FIELDS.has(field))));
                            const settings = JSON.stringify(permitted.length === 1 ? permitted[0] : permitted, null, 2);
                            terminateHandledPromise(
                                copyText(settings, {
                                    notify: (message, type) => {
                                        if (signal.aborted) return;
                                        if (type === 'copy') host.feedback.success(message);
                                        else host.feedback.error(message);
                                    }
                                })
                            );
                        },
                        { signal }
                    );
                }
                return {
                    dispose: () => {
                        const content = body.firstChild;
                        const clear = (): void => {
                            if (body.firstChild === content) body.replaceChildren();
                        };
                        if (!deferUntilPresenceExitsSettle(modal, clear)) clear();
                    }
                };
            }
        });
    });
};

export { showStudioJobDetails, studioJobDetailsDefinition };
