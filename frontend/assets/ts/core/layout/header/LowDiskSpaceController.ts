/* SoAI - Shared layout low disk space shortcut controller [frontend/assets/ts/core/layout/header/LowDiskSpaceController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { loadWebuiPermissionsSnapshot } from '@core/access/webuiPermissions.ts';
import { getAuthManager, type AuthManager } from '@core/auth/public.ts';
import { LatestRequestController, type LatestRequestRun } from '@core/concurrency/latestRequest.ts';
import { errorHandler } from '@core/errorHandler.ts';
import { ensureError } from '@core/errors/coerce.ts';
import { createHeaderActionController, type HeaderActionController } from '@core/headerActionBus.ts';
import { HEADER_ACTION_IDS } from '@core/headeractions/constants.ts';
import { createGlobalPresentationOwner } from '@core/presentationOwner.ts';
import { getStreamSubscriptions } from '@core/realtime/streammanager/public.ts';
import { STATUS } from '@core/realtime/streammanager/resources/ids.ts';
import type { ResourceReconciliationSnapshot } from '@core/realtime/streammanager/resources/resourceReconciliationTypes.ts';
import { requireRouter } from '@core/routing/router/routerRuntime.ts';
import type { GlobalPresentationOwner } from '@core/routing/router/types.ts';
import { requireRecord } from '@core/types/payloadRecordReaders.ts';

class LowDiskSpaceController {
    readonly #presentationOwner = createGlobalPresentationOwner('LowDiskSpaceController');
    readonly #accessRequests = new LatestRequestController();
    #actionController: HeaderActionController<GlobalPresentationOwner> | null = null;
    #authManager: AuthManager | null = null;
    #unsubscribeLogin: (() => void) | null = null;
    #unsubscribeLogout: (() => void) | null = null;
    #unsubscribeStatus: (() => void) | null = null;
    #visible = false;

    readonly #navigate = (): void => {
        requireRouter().navigate('hardware');
    };

    readonly #applyStatus = (snapshot: ResourceReconciliationSnapshot): void => {
        if (snapshot.status !== 'ready') return;
        const status = requireRecord(snapshot.value, 'System status');
        this.#setVisible(requireRecord(status['storageSpace'], 'System status.storageSpace')['low'] === true);
    };

    readonly #synchronize = (): void => {
        this.#releaseStatus();
        if (!this.#authManager?.getCurrentUser()) {
            this.#setVisible(false);
            return;
        }
        void this.#accessRequests.runLatest(this.#observeStatus).catch((error) => {
            errorHandler.warn('LowDiskSpaceController', 'Low disk space state is unavailable', ensureError(error));
        });
    };

    readonly #observeStatus = async (request: LatestRequestRun): Promise<void> => {
        const { grantedActions } = await loadWebuiPermissionsSnapshot({ signal: request.signal });
        if (request.isStale()) return;
        if (!grantedActions.has('SYSTEM_STATUS_READ') || !grantedActions.has('HARDWARE_READ')) {
            this.#setVisible(false);
            return;
        }
        this.#unsubscribeStatus = getStreamSubscriptions().subscribeResourceState(STATUS, this.#applyStatus);
    };

    #setVisible(visible: boolean): void {
        if (visible === this.#visible) return;
        this.#visible = visible;
        if (visible) this.#actionController?.show({ onClick: this.#navigate });
        else this.#actionController?.hide();
    }

    #releaseStatus(): void {
        this.#accessRequests.invalidate();
        this.#unsubscribeStatus?.();
        this.#unsubscribeStatus = null;
    }

    initialize(): void {
        this.destroy();
        this.#authManager = getAuthManager();
        this.#actionController = createHeaderActionController({
            owner: this.#presentationOwner,
            actionId: HEADER_ACTION_IDS.lowDiskSpace,
            contextId: 'header-low-disk-space'
        });
        this.#unsubscribeLogin = this.#authManager.onLogin(this.#synchronize);
        this.#unsubscribeLogout = this.#authManager.onLogout(this.#synchronize);
        this.#synchronize();
    }

    destroy(): void {
        this.#unsubscribeLogin?.();
        this.#unsubscribeLogout?.();
        this.#releaseStatus();
        this.#unsubscribeLogin = null;
        this.#unsubscribeLogout = null;
        this.#actionController?.dispose();
        this.#actionController = null;
        this.#authManager = null;
        this.#visible = false;
    }
}

export { LowDiskSpaceController };
