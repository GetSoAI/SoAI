/* SoAI - Shared UI dialogs constants [frontend/assets/ts/core/ui/modals/dialogs/constants.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { ModalHeroIconName } from '@core/ui/icons/heroIcons.ts';

const VARIANT_CLASS_MAP: Readonly<Record<string, string>> = Object.freeze({
    accent: 'ui-variant-accent',
    danger: 'ui-variant-danger',
    delete: 'ui-variant-danger',
    error: 'ui-variant-danger',
    info: 'ui-variant-neutral',
    neutral: 'ui-variant-neutral',
    primary: 'ui-variant-primary',
    warning: 'ui-variant-warning',
    success: 'ui-variant-success',
    violet: 'ui-variant-violet'
});

const resolveVariantIcon = (variant: string): ModalHeroIconName => {
    switch (variant) {
        case 'delete':
            return 'modal-delete';
        case 'danger':
        case 'error':
            return 'modal-danger';
        case 'warning':
            return 'modal-warning';
        case 'success':
        case 'accent':
            return 'modal-success';
        case 'info':
        default:
            return 'modal-info';
    }
};

export { resolveVariantIcon, VARIANT_CLASS_MAP };
