/* SoAI - Shared primitives sort [frontend/assets/ts/core/primitives/sort.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

export const normalizeSortFilterValue = (value: string | null | undefined, allowed: string[], defaultValue: string): string => {
    if (value === null || value === undefined) return defaultValue;
    const normalized = String(value).toLowerCase().trim();
    return allowed.includes(normalized) ? normalized : defaultValue;
};
