/* SoAI - Authentication handoff feedback outside retired page mounts [frontend/assets/ts/core/auth/sessionTransitionSurface.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { exitWithPresence, insertWithPresence, stopPresenceAnimation } from '@core/animations/presence/public.ts';
import { requireRootHTMLElement } from '@core/dom/typedElementResolver.ts';
import { dom } from '@core/dom/dom.ts';
import { getEventHub, requireDocument } from '@core/environment/public.ts';
import { getErrorReference } from '@core/errors/reference.ts';
import { i18n } from '@core/i18n/index.ts';
import { EVENT_CHANGE } from '@core/languageservice/constants.ts';
import { resolveErrorState } from '@core/pageoutlet/actions.ts';
import { uiHtml } from '@core/security/uiHtml.ts';
import { renderInlineLoadingStatus } from '@core/ui/loadingStatus.ts';
import { bindReloadFailure, renderReloadFailure } from '@core/ui/reloadFailure.ts';

type SessionTransitionStatus = 'opening' | 'signed-in' | 'signing-out';
const resolveSessionTransitionStatusText = (status: SessionTransitionStatus): string => {
    switch (status) {
        case 'opening':
            return i18n.t('login.openingSession');
        case 'signed-in':
            return i18n.t('login.signedInOpeningWorkspace');
        case 'signing-out':
            return i18n.t('login.signingOut');
    }
};

interface SessionTransitionReadiness {
    subscribe: (listener: () => void) => () => void;
    isReady: () => boolean;
}

class SessionTransitionSurface {
    #epoch: number | null = null;
    readonly #retiring = new Set<HTMLElement>();
    #root: HTMLElement | null = null;
    #releaseReadiness: (() => void) | null = null;
    #releaseRecovery: (() => void) | null = null;
    #releaseLanguage: (() => void) | null = null;
    #status: SessionTransitionStatus = 'opening';

    show(epoch: number, readiness?: SessionTransitionReadiness, state: SessionTransitionStatus = 'opening'): HTMLElement {
        this.dispose();
        this.#epoch = epoch;
        const doc = requireDocument();
        const root = doc.createElement('div');
        root.className = 'session-transition';
        root.dataset['presenceAtomic'] = 'true';
        root.setAttribute('role', 'status');
        root.setAttribute('aria-live', 'polite');
        this.#status = state;
        const status = doc.createElement('div');
        status.className = 'inline-loading-status';
        renderInlineLoadingStatus(status, { text: resolveSessionTransitionStatusText(state), loading: true });
        root.append(status);
        insertWithPresence(doc.body, root);
        this.#root = root;
        const eventHub = getEventHub();
        const refreshLanguage = (): void => this.updateStatus(epoch, this.#status);
        eventHub.addEventListener(EVENT_CHANGE, refreshLanguage);
        this.#releaseLanguage = () => eventHub.removeEventListener(EVENT_CHANGE, refreshLanguage);
        if (readiness) {
            const settle = (): void => {
                if (readiness.isReady()) this.complete(epoch);
            };
            const release = readiness.subscribe(settle);
            if (this.#root === root && this.#epoch === epoch) {
                this.#releaseReadiness = release;
                settle();
            } else release();
        }
        return root;
    }

    retainPagePresentation(epoch: number): void {
        if (this.#epoch !== epoch || !this.#root || this.#root.classList.contains('is-error')) return;
        const status = requireRootHTMLElement(this.#root, '.inline-loading-status', 'Session transition status');
        status.classList.add('visually-hidden');
        this.updateStatus(epoch, this.#status);
    }

    updateStatus(epoch: number, state: SessionTransitionStatus): void {
        if (this.#epoch !== epoch || !this.#root || this.#root.classList.contains('is-error')) return;
        this.#status = state;
        const status = requireRootHTMLElement(this.#root, '.inline-loading-status', 'Session transition status');
        renderInlineLoadingStatus(status, { text: resolveSessionTransitionStatusText(state), loading: !status.classList.contains('visually-hidden') });
    }

    complete(epoch: number): void {
        if (this.#epoch !== epoch) return;
        const root = this.#root;
        this.#root = null;
        this.dispose();
        this.#epoch = epoch;
        if (root) {
            this.#retiring.add(root);
            exitWithPresence(root, null, () => {
                root.remove();
                this.#retiring.delete(root);
            });
        }
    }

    fail(epoch: number, error: Error, message?: string): void {
        if (this.#epoch !== epoch) return;
        const root = this.#root ?? this.show(epoch);
        this.#releaseRecovery?.();
        const failure = resolveErrorState(error);
        const reference = i18n.t('app.errors.reference', { reference: getErrorReference(error) });
        dom.setHTML(root, uiHtml`${renderReloadFailure(message ?? failure.detail ?? failure.label)}<p>${reference}</p>`, { escape: false });
        root.classList.add('is-error');
        root.setAttribute('role', 'alert');
        root.tabIndex = -1;
        this.#releaseRecovery = bindReloadFailure(root);
        root.focus();
    }

    dispose(): void {
        this.#releaseLanguage?.();
        this.#releaseLanguage = null;
        this.#releaseReadiness?.();
        this.#releaseReadiness = null;
        this.#releaseRecovery?.();
        this.#releaseRecovery = null;
        for (const root of this.#retiring) {
            stopPresenceAnimation(root);
            root.remove();
        }
        this.#retiring.clear();
        this.#root?.remove();
        this.#root = null;
        this.#epoch = null;
    }
}

export { SessionTransitionSurface };

export type { SessionTransitionStatus };
