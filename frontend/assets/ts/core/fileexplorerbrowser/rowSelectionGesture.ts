/* SoAI - Shared file browser row selection gesture [frontend/assets/ts/core/fileexplorerbrowser/rowSelectionGesture.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { bindHoldGesture } from '@core/dom/holdGestureBinding.ts';

const bindFileBrowserRowSelection = (options: { root: HTMLElement; signal: AbortSignal; rowAction: string; canSelect(row: HTMLTableRowElement): boolean; select(row: HTMLTableRowElement): void }): void => {
    bindHoldGesture({
        root: options.root,
        signal: options.signal,
        isAction: (value): value is string => value === options.rowAction,
        resolveAction: (_action, row) => {
            if (!(row instanceof HTMLTableRowElement) || row.dataset['parentRow'] === '1') return null;
            return {
                isEligible: () => !row.closest('[hidden], [inert]') && options.canSelect(row),
                activate: () => {
                    options.select(row);
                    return {};
                }
            };
        }
    });
};

export { bindFileBrowserRowSelection };
