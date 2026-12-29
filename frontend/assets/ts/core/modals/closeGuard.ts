/* SoAI - Standardized modal before-close confirmation guard [frontend/assets/ts/core/modals/closeGuard.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { terminateHandledPromise } from '@core/primitives/terminateHandledPromise.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { errorHandler } from '@core/errorHandler.ts';
import type { ModalPresenterApi } from '@core/modals/modalPresenter.ts';
import type { ModalOwnership } from '@core/modals/types.ts';
import { registerDirtyStateGuard } from '@core/navigationGuards.ts';
import { navigationResult, type NavigationResultType } from '@core/navigationMiddleware.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';

type OwnedModalGuard = { modal: HTMLElement; presenter: ModalPresenterApi; owner?: PresentationOwner };

const bindModalNavigationProtection = ({ modal, presenter, owner }: OwnedModalGuard, hasWork: () => boolean, confirmNavigation?: () => Promise<boolean>): (() => void) => {
    let ownership: ModalOwnership | null = null;
    let unregister: (() => void) | null = null;
    const release = (): void => {
        const cleanup = unregister;
        unregister = null;
        ownership = null;
        cleanup?.();
    };
    const synchronize = (event?: Event): void => {
        if (event && event.target !== modal) return;
        const current = presenter.getOwnership(modal.id);
        if (!current || (owner && current.owner !== owner) || !presenter.isOpen(modal.id)) return;
        if (ownership === current) return;
        release();
        ownership = current;
        const protectedWork = (): boolean => presenter.getOwnership(modal.id) === current && presenter.isOpen(modal.id) && hasWork();
        const guard = async (): Promise<NavigationResultType | true> => {
            if (!protectedWork()) return true;
            return (await confirmNavigation?.()) === true ? true : navigationResult.block('modal-work-active');
        };
        unregister = registerDirtyStateGuard(guard, { owner: current.owner, hasUnsavedChanges: protectedWork, getProtectionRevision: () => Number(protectedWork()), ...(confirmNavigation ? {} : { isDestructionBlocked: protectedWork }) });
    };
    modal.addEventListener('core.modal.open', synchronize);
    const onClose = (event: Event): void => {
        if (event.target === modal) release();
    };
    modal.addEventListener('core.modal.close', onClose);
    try {
        synchronize();
    } catch (error) {
        modal.removeEventListener('core.modal.open', synchronize);
        modal.removeEventListener('core.modal.close', onClose);
        release();
        throw error;
    }
    return () => {
        modal.removeEventListener('core.modal.open', synchronize);
        modal.removeEventListener('core.modal.close', onClose);
        release();
    };
};

type PendingConfirmation = { readonly ownership: ModalOwnership | null; confirmation: Promise<boolean> };

type BeforeCloseConfirmationGuardOptions = OwnedModalGuard & {
    modalId: string;
    shouldConfirmClose: () => boolean;
    confirmClose: () => Promise<boolean>;
    captureCloseValidity?: () => () => boolean;
};

const attachBeforeCloseConfirmationGuard = (options: BeforeCloseConfirmationGuardOptions): (() => void) => {
    let pending: PendingConfirmation | null = null;
    let attached = true;

    const settleConfirmation = async (current: PendingConfirmation): Promise<boolean> => {
        try {
            return await options.confirmClose();
        } catch (error) {
            errorHandler.error('ModalCloseGuard', 'Before-close confirmation failed', ensureError(error));
            return false;
        } finally {
            if (pending === current) pending = null;
        }
    };

    const confirmOnce = (ownership: ModalOwnership | null): Promise<boolean> => {
        if (pending !== null && pending.ownership === ownership) return pending.confirmation;
        const current: PendingConfirmation = { ownership, confirmation: Promise.resolve(false) };
        pending = current;
        current.confirmation = settleConfirmation(current);
        return current.confirmation;
    };

    const confirmNavigation = async (): Promise<boolean> => {
        const isStillValid = options.captureCloseValidity?.();
        const shouldLeave = await confirmOnce(options.presenter.getOwnership(options.modalId));
        return shouldLeave && attached && (isStillValid?.() ?? true);
    };

    const releaseProtection = bindModalNavigationProtection(options, options.shouldConfirmClose, confirmNavigation);

    const handleBeforeClose = (event: Event): void => {
        if (event.defaultPrevented || event.target !== options.modal || (options.owner && options.presenter.getOwnership(options.modalId)?.owner !== options.owner)) return;
        if (!options.shouldConfirmClose()) {
            return;
        }
        event.preventDefault();
        if (pending !== null) {
            return;
        }
        const isStillValid = options.captureCloseValidity?.();
        const ownership = options.presenter.getOwnership(options.modalId);
        terminateHandledPromise(
            (async (): Promise<void> => {
                const shouldClose = await confirmOnce(ownership);
                if (shouldClose && attached && ownership !== null && !ownership.signal.aborted && options.presenter.getOwnership(options.modalId) === ownership && (isStillValid?.() ?? true)) {
                    options.presenter.close(options.modalId, {
                        force: true,
                        reason: 'discard-confirmed'
                    });
                }
            })()
        );
    };

    options.modal.addEventListener('core.modal.beforeClose', handleBeforeClose);
    return (): void => {
        attached = false;
        options.modal.removeEventListener('core.modal.beforeClose', handleBeforeClose);
        releaseProtection();
    };
};

const attachPendingOperationCloseGuard = (options: OwnedModalGuard & { isPending: () => boolean; isNavigationPending?: () => boolean }): (() => void) => {
    const releaseProtection = bindModalNavigationProtection(options, options.isNavigationPending ?? options.isPending);
    const handleBeforeClose = (event: Event): void => {
        if (event.target !== options.modal || (options.owner && options.presenter.getOwnership(options.modal.id)?.owner !== options.owner)) return;
        if (options.isPending()) {
            event.preventDefault();
        }
    };
    options.modal.addEventListener('core.modal.beforeClose', handleBeforeClose);
    return (): void => {
        options.modal.removeEventListener('core.modal.beforeClose', handleBeforeClose);
        releaseProtection();
    };
};

export { attachBeforeCloseConfirmationGuard, attachPendingOperationCloseGuard };
