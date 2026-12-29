/* SoAI - Shared header actions constants [frontend/assets/ts/core/headeractions/constants.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const LOGOUT_ICON = 'arrow-right';
const DEFAULT_ORDER = 100;
const DEFAULT_PRIORITY = 100;
const HEADER_ACTION_IDS = Object.freeze({
    scrollToTop: 'scroll-to-top',
    save: 'save',
    edit: 'edit',
    layoutPanes: 'layout-panes',
    licensing: 'licensing',
    lowDiskSpace: 'low-disk-space',
    restartReminder: 'restart-reminder',
    detach: 'detach',
    panes: 'page-panes'
});

export { DEFAULT_ORDER, DEFAULT_PRIORITY, HEADER_ACTION_IDS, LOGOUT_ICON };
