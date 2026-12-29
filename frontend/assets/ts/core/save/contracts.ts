/* SoAI - SaveScope contract types [frontend/assets/ts/core/save/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';

interface SaveUnitStopResult {
    type: 'stop';
}

interface SaveUnitContinueDegradedResult {
    type: 'continue-degraded';
}

type SaveUnitResult = void | SaveUnitStopResult | SaveUnitContinueDegradedResult;

interface PreparedSaveUnit {
    isValid?: () => boolean;
    save: () => SaveUnitResult | Promise<SaveUnitResult>;
}

interface SaveUnit {
    id: string;
    getProtectionRevision?: () => number | string;
    hasChanges: () => boolean;
    save: () => SaveUnitResult | Promise<SaveUnitResult>;
    isValid?: () => boolean;
    prepare?: () => PreparedSaveUnit;
}

type SaveRequestOutcome = 'saved' | 'degraded' | 'stopped' | 'noChanges' | 'invalid' | 'busy' | 'blocked' | 'disposed' | 'debounced';

interface SaveScope {
    registerUnit: (unit: SaveUnit) => () => void;
    hasChanges: () => boolean;
    canSave: () => boolean;
    requestSave: () => Promise<SaveRequestOutcome>;
    isSaving: () => boolean;
    isInvokingCallback: () => boolean;
    getProtectionRevision: () => number | string;
    notifyChanged: () => void;
    subscribe: (listener: () => void) => () => void;
    dispose: () => void;
}

interface SaveBinding {
    sync: () => void;
    dispose: () => void;
}

interface BindSaveScopeOptions {
    readonly owner: PresentationOwner;
    scope: SaveScope;
    requestSave: (context: string) => Promise<void>;
    isRequestInFlight?: (() => boolean) | undefined;
    canRequestSave?: (() => boolean) | undefined;
    headerContextId: string;
    headerPriority?: number | undefined;
    resolveSaveButtons: () => readonly HTMLButtonElement[];
    enableHeaderAction?: boolean | undefined;
    onBusyChange?: ((busy: boolean) => void) | undefined;
    busyRoots?: readonly Element[] | undefined;
    autoNotifyRoot?: Element | null;
    autoNotifyAdditionalRoots?: readonly Element[] | undefined;
    additionalDirtyEventNames?: readonly string[] | undefined;
    buttonDisabledClassName?: string | null | undefined;
    buttonDirtyClassName?: string | null | undefined;
    hideButtonWhenClean?: boolean | undefined;
}

export type { BindSaveScopeOptions, PreparedSaveUnit, SaveBinding, SaveRequestOutcome, SaveScope, SaveUnit, SaveUnitContinueDegradedResult, SaveUnitResult, SaveUnitStopResult };
