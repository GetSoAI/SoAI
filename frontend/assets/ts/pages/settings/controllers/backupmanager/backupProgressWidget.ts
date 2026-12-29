/* SoAI - Settings page backup progress widget [frontend/assets/ts/pages/settings/controllers/backupmanager/backupProgressWidget.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { reconcileElementChildrenFromTrustedHtml } from '@core/dom/childNodeReconciliation.ts';
import { AnimationFrameRenderQueue } from '@core/animations/renderQueue.ts';
import { formatDateTime } from '@core/primitives/dateTime.ts';
import { i18n } from '@core/i18n/index.ts';
import type { BackupOperationState } from '@core/settings/contracts.ts';
import { EMPTY_UI_HTML } from '@core/security/uiHtml.ts';
import { renderOperationProgress } from '@core/ui/operationProgress.ts';
import { applyProgressWidths } from '@core/ui/progressWidths.ts';
import { UI_IDS } from '@features/settings/public.ts';
import { optionalHTMLElement } from '@pages/settings/controllers/backupmanager/dom.ts';
import { resolveBackupProgressLabel } from '@pages/settings/controllers/backupmanager/backupOperationMessagesController.ts';
import type { PageDomOwnerHost } from '@core/routing/pages/basepagecore/PageDom.ts';

type BackupProgressWidgetHost = PageDomOwnerHost;

const PROGRESS_FILL_PROPERTIES: ReadonlySet<string> = new Set(['width', '--soai-progress-color']);
const PROGRESS_TRACKED_BACKUP_TYPES: ReadonlySet<BackupOperationState['type']> = new Set<BackupOperationState['type']>(['create', 'restore']);

class BackupProgressWidget {
    readonly #host: BackupProgressWidgetHost;
    readonly #isMounted: () => boolean;
    readonly #renderQueue: AnimationFrameRenderQueue<BackupOperationState | null>;
    constructor({ host, isMounted }: { host: BackupProgressWidgetHost; isMounted: () => boolean }) {
        this.#host = host;
        this.#isMounted = isMounted;
        this.#renderQueue = new AnimationFrameRenderQueue({
            label: 'BackupProgressWidget',
            render: (operation) => this.#applyOperation(operation),
            merge: (_previous, next) => next,
            isDisposed: () => !this.#isMounted()
        });
    }

    reset(): void {
        this.#renderQueue.cancel();
    }

    scheduleRender(operation: BackupOperationState | null): void {
        this.#renderQueue.schedule(operation);
    }

    #applyOperation(operation: BackupOperationState | null): void {
        const container = optionalHTMLElement(this.#host, UI_IDS.BACKUP_PROGRESS);
        if (!container) {
            return;
        }
        const staleTracking = operation?.tracking && operation.tracking.status !== 'current' ? operation.tracking : null;
        const trackedOperation = operation && (PROGRESS_TRACKED_BACKUP_TYPES.has(operation.type) || staleTracking) ? operation : null;
        const markup = trackedOperation
            ? renderOperationProgress({
                  label: resolveBackupProgressLabel(trackedOperation.type),
                  state: staleTracking ? 'pending' : 'running',
                  ...(staleTracking ? {} : { percent: trackedOperation.progress }),
                  detail: staleTracking ? i18n.t('settings.availability.stale', { age: formatDateTime(staleTracking.updatedAtMs) }) : trackedOperation.message,
                  statusText: staleTracking ? (staleTracking.status === 'recovering' ? i18n.t('statusCatalog.main.reconnecting') : i18n.t('statusCatalog.default.unknown')) : i18n.t('settings.operationProgress.running')
              })
            : EMPTY_UI_HTML;
        reconcileElementChildrenFromTrustedHtml({ target: container, html: markup, options: { preservedStyleProperties: PROGRESS_FILL_PROPERTIES } });
        applyProgressWidths(container, (element, property, value) => this.#host.pageDom.updateStyle(element, property, value));
        this.#host.pageDom.flush();
    }
}

export { BackupProgressWidget };
