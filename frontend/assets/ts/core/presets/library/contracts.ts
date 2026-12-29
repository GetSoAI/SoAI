/* SoAI - Preset library definition, host, port and view-state contracts [frontend/assets/ts/core/presets/library/contracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresetRecord, PresetSections } from '@core/presets/contracts.ts';
import type { PresetEndpoints } from '@core/presets/endpoints.ts';
import type { PresetLibraryScope } from '@core/presets/scopes.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';

type PresetNotificationType = 'error' | 'info' | 'success' | 'warning';

interface PresetSectionDefinition<SectionId extends string> {
    readonly id: SectionId;
    label(): string;
    description(): string;
}

interface PresetLibraryActions {
    readonly newPreset: string;
    readonly apply: string;
    readonly replace: string;
    readonly rename: string;
    readonly remove: string;
    readonly submitEditor: string;
    readonly cancelEditor: string;
    readonly reviewEditor: string;
    readonly reset: string;
}

interface PresetLibraryMessages {
    resetMessage(): string;
    emptyDetail(): string;
    createDescription(): string;
    replaceDescription(): string;
    applyConfirmMessage(sections: string): string;
    appliedSummary(sections: string): string;
    appliedWithSkipped(sections: string, count: number): string;
    skippedOnly(count: number): string;
    noChanges(): string;
}

interface PresetLibraryDefinition<SectionId extends string> {
    readonly modalId: string;
    readonly diagnosticsModule: string;
    readonly operationPrefix: string;
    readonly scope: PresetLibraryScope<SectionId>;
    readonly sections: readonly PresetSectionDefinition<SectionId>[];
    readonly actions: PresetLibraryActions;
    readonly messages: PresetLibraryMessages;
}

type PresetEditorMode = 'create' | 'rename' | 'replace';

type PresetSectionChoice<SectionId extends string> = Readonly<{
    id: SectionId;
    eligible: boolean;
    hydrated: boolean;
    reason: string | null;
}>;

type PresetEditorDraft<SectionId extends string> = {
    mode: PresetEditorMode;
    targetId: string | null;
    expectedRevision: number | null;
    name: string;
    originalName: string;
    selectedSections: Set<SectionId>;
    targetUnavailable: boolean;
    reviewRequired: boolean;
    nameConflict: boolean;
};

type PresetLibraryViewState<SectionId extends string> = Readonly<{
    phase: 'idle' | 'loading' | 'ready' | 'error';
    records: readonly PresetRecord<SectionId>[];
    searchQuery: string;
    stale: boolean;
    lastSuccessAtMs: number | null;
    structurallyInvalidCount: number;
    editor: PresetEditorDraft<SectionId> | null;
    sectionChoices: readonly PresetSectionChoice<SectionId>[];
    operationPending: boolean;
}>;

type PresetSnapshotResult<SectionId extends string> = Readonly<{ status: 'ready'; sections: PresetSections<SectionId>; prunedValues: readonly string[] }> | Readonly<{ status: 'invalid'; message: string }>;

type PresetApplyResult<SectionId extends string> = Readonly<{
    changed: boolean;
    appliedSections: readonly SectionId[];
    skippedValues: readonly string[];
}>;

interface PresetConfigurationPort<SectionId extends string> {
    sectionChoices(): readonly PresetSectionChoice<SectionId>[];
    snapshot(selectedSections: ReadonlySet<SectionId>): PresetSnapshotResult<SectionId>;
    apply(record: PresetRecord<SectionId>, isSessionActive: () => boolean): Promise<PresetApplyResult<SectionId> | null>;
    dirtySections(record: PresetRecord<SectionId>): readonly SectionId[];
}

interface PresetLibraryHost<SectionId extends string> {
    readonly owner: PresentationOwner;
    readonly root: HTMLElement;
    readonly api: PresetEndpoints<SectionId>;
    readonly configuration: PresetConfigurationPort<SectionId>;
    acquireOperation(): (() => void) | null;
    isOperationPending(): boolean;
    subscribeOperation(listener: () => void): () => void;
    runTask<Result>(operationId: string, task: () => Promise<Result> | Result): Promise<Result | undefined>;
    show(message: string, type: PresetNotificationType): void;
}

const createPresetEditorDraft = <SectionId extends string>(mode: PresetEditorMode, record: PresetRecord<SectionId> | null, selectedSections: Set<SectionId>): PresetEditorDraft<SectionId> => ({
    mode,
    targetId: record?.id ?? null,
    expectedRevision: record?.revision ?? null,
    name: record?.name ?? '',
    originalName: record?.name ?? '',
    selectedSections,
    targetUnavailable: false,
    reviewRequired: false,
    nameConflict: false
});

const createPresetRecordEditorDraft = <SectionId extends string>(mode: Exclude<PresetEditorMode, 'create'>, record: PresetRecord<SectionId>, sectionChoices: readonly PresetSectionChoice<SectionId>[]): PresetEditorDraft<SectionId> => {
    const selectedSections = new Set<SectionId>(sectionChoices.filter((choice) => record.sections[choice.id] !== undefined).map((choice) => choice.id));
    return createPresetEditorDraft(mode, record, selectedSections);
};

const reconcilePresetEditorDraft = <SectionId extends string>(editor: PresetEditorDraft<SectionId> | null, records: readonly PresetRecord<SectionId>[]): PresetEditorDraft<SectionId> | null => {
    if (!editor || editor.mode === 'create' || !editor.targetId) return editor;
    const current = records.find((record) => record.id === editor.targetId);
    if (!current) return { ...editor, targetUnavailable: true };
    return { ...editor, targetUnavailable: false, reviewRequired: current.revision !== editor.expectedRevision };
};

const findPresetSectionDefinition = <SectionId extends string>(definition: PresetLibraryDefinition<SectionId>, value: string | undefined): PresetSectionDefinition<SectionId> | null => definition.sections.find((section) => section.id === value) ?? null;

export { createPresetEditorDraft, createPresetRecordEditorDraft, findPresetSectionDefinition, reconcilePresetEditorDraft };
export type { PresetApplyResult, PresetConfigurationPort, PresetEditorDraft, PresetEditorMode, PresetLibraryActions, PresetLibraryDefinition, PresetLibraryHost, PresetLibraryMessages, PresetLibraryViewState, PresetNotificationType, PresetSectionChoice, PresetSectionDefinition, PresetSnapshotResult };
