/* SoAI - Shared layout sidebar state [frontend/assets/ts/core/layout/sidebar/state.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

interface SidebarState {
    desktopCollapsed: boolean;
    peeking: boolean;
    mobile: boolean;
    mobileOpen: boolean;
    grantedActions: ReadonlySet<string>;
    permissionsUnavailable: boolean;
}

const createInitialSidebarState = (): SidebarState => ({
    desktopCollapsed: true,
    peeking: false,
    mobile: false,
    mobileOpen: false,
    grantedActions: new Set(),
    permissionsUnavailable: false
});

export { createInitialSidebarState };
export type { SidebarState };
