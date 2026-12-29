/* SoAI - Shared header editing controller [frontend/assets/ts/core/headeredit/controller.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createHeaderActionController, type HeaderActionController } from '@core/headerActionBus.ts';
import { HEADER_ACTION_IDS } from '@core/headeractions/constants.ts';
import { getHeaderActions } from '@core/headeractions/public.ts';
import { i18n } from '@core/i18n/index.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import { isFunction, isString } from '@core/typeGuards.ts';

interface HeaderEditControllerOptions {
    readonly owner: PresentationOwner;
    contextId: string;
    isAllowed: () => boolean;
    isEditing: () => boolean;
    setEditing: (editing: boolean) => void;
}

interface HeaderEditController {
    sync: () => void;
    dispose: () => void;
}

const HEADER_EDIT_PRIORITY_PAGE = 100;

const ensureHeaderEditOptions = (options: HeaderEditControllerOptions): void => {
    if (!isString(options.contextId) || !options.contextId.trim()) {
        throw new Error('Header edit controller requires a non-empty contextId');
    }
    const hasRequiredCallbacks = isFunction(options.isAllowed) && isFunction(options.isEditing) && isFunction(options.setEditing);
    if (!hasRequiredCallbacks) {
        throw new Error('Header edit controller requires state callbacks');
    }
};

const createHeaderEditController = (options: HeaderEditControllerOptions): HeaderEditController => {
    ensureHeaderEditOptions(options);
    const headerAction: HeaderActionController = createHeaderActionController({
        actionId: HEADER_ACTION_IDS.edit,
        owner: options.owner,
        contextId: options.contextId
    });
    let disposed = false;

    const handleClick = (): void => {
        if (disposed) {
            return;
        }
        options.setEditing(!options.isEditing());
        sync();
    };

    const sync = (): void => {
        if (disposed) {
            return;
        }
        const allowed = options.isAllowed();
        if (!allowed && options.isEditing()) {
            options.setEditing(false);
        }
        const editing = options.isEditing();
        getHeaderActions().setLayoutEditActive(options.contextId, headerAction.registration, editing);
        if (!allowed) {
            headerAction.hide();
            return;
        }
        const label = editing ? i18n.t('header.actions.done') : i18n.t('header.actions.edit');
        headerAction.show({
            priority: HEADER_EDIT_PRIORITY_PAGE,
            icon: editing ? 'save' : 'edit',
            label,
            tooltip: label,
            ariaLabel: label,
            className: editing ? 'header-action--edit ui-variant-accent is-active' : 'header-action--edit ui-variant-neutral',
            pressed: editing,
            onClick: handleClick
        });
    };

    return {
        sync,
        dispose(): void {
            if (disposed) {
                return;
            }
            disposed = true;
            getHeaderActions().setLayoutEditActive(options.contextId, headerAction.registration, false);
            headerAction.dispose();
        }
    };
};

export { createHeaderEditController };
export type { HeaderEditController };
