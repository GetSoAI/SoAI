/* SoAI - Header log preview lifecycle contract [frontend/assets/ts/core/logging/protocols.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

interface HeaderLogPreview {
    initialize(): void;
    setMenuOpen(open: boolean): void;
    localize(): void;
    destroy(): void;
}

export type { HeaderLogPreview };
