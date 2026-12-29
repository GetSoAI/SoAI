/* SoAI - Plugins feature manage backend modal state [frontend/assets/ts/features/plugins/modals/backend/managebackendmodal/state.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ManageState } from '@features/plugins/modals/backend/managebackendmodal/types.ts';

const createManageInitialState = (): ManageState => {
    return { installPreparation: null, currentPlugin: null, updateInfo: null, backendVariants: null, backendVariantsReady: false, backendVariantsLoading: false, backendVariantSaving: false, operationActive: false };
};

const clearManageState = (state: ManageState): void => {
    state.installPreparation?.controller.abort();
    state.installPreparation = null;
    state.currentPlugin = null;
    state.updateInfo = null;
    state.backendVariants = null;
    state.backendVariantsReady = false;
    state.backendVariantsLoading = false;
    state.backendVariantSaving = false;
    state.operationActive = false;
};

export { clearManageState, createManageInitialState };
