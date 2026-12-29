/* SoAI - Terminal page contracts [frontend/assets/ts/pages/terminal/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export interface TerminalUiRefs {
    root: HTMLElement;
    shell: HTMLElement;
}

export interface TerminalTextZoomStorage {
    getTerminalTextZoom?: (fallback: number) => number | null;
    setTerminalTextZoom?: (value: number) => void;
}
