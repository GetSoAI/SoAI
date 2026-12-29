/* SoAI - Tasks feature task manager store validation [frontend/assets/ts/features/tasks/taskmanagerstore/guards.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

const toUpperCaseValue = (value: string | null | undefined): string => String(value || '').toUpperCase();

export { toUpperCaseValue };
