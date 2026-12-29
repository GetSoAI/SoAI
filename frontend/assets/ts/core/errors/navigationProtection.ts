/* SoAI - Typed cancellation when destruction approval loses its protection revision [frontend/assets/ts/core/errors/navigationProtection.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

class NavigationProtectionChangedError extends Error {
    constructor() {
        super('Navigation protection changed during page preparation');
        this.name = 'AbortError';
    }
}

export { NavigationProtectionChangedError };
