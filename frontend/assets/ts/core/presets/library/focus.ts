/* SoAI - Preset library keyboard focus continuity [frontend/assets/ts/core/presets/library/focus.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { isPresenceExiting } from '@core/animations/presence/public.ts';
import { dom } from '@core/dom/dom.ts';
import { findDescendantById } from '@core/dom/domResolver.ts';
import type { PresetEditorDraft, PresetEditorMode, PresetLibraryActions } from '@core/presets/library/contracts.ts';

const PRESET_ROW_SELECTOR = '.preset-library-row';
const PRESET_EDITOR_NAME_SELECTOR = '[data-preset-editor-name="true"]';

type PresetLibraryFocusSnapshot = Readonly<{ type: 'input'; id: string; start: number | null; end: number | null }> | Readonly<{ type: 'action'; action: string; presetId: string | null; rowIndex: number }>;
type PresetEditorFocusTarget = Readonly<{ mode: PresetEditorMode; targetId: string | null }>;

const visibleRows = (root: Element): HTMLElement[] => dom.resolveAll(PRESET_ROW_SELECTOR, root).filter((element): element is HTMLElement => element instanceof HTMLElement && !isPresenceExiting(element));

const focusFirst = (root: Element, candidates: readonly (HTMLElement | null | undefined)[], actions: PresetLibraryActions): void => {
    const fallback = dom.resolve(`[data-action="${actions.newPreset}"]`, root);
    const target = candidates.find((candidate): candidate is HTMLElement => candidate instanceof HTMLElement) ?? (fallback instanceof HTMLElement ? fallback : null);
    const trigger = target?.closest('.round-action-menu')?.firstElementChild;
    (trigger instanceof HTMLElement ? trigger : target)?.focus({ preventScroll: true });
};

const capturePresetLibraryFocus = (root: Element): PresetLibraryFocusSnapshot | null => {
    const active = root.ownerDocument.activeElement;
    if (!(active instanceof HTMLElement) || !root.contains(active)) return null;
    if (active instanceof HTMLInputElement && active.id) return { type: 'input', id: active.id, start: active.selectionStart, end: active.selectionEnd };
    const action = active.dataset['action'];
    if (!action) return null;
    const row = active.closest<HTMLElement>(PRESET_ROW_SELECTOR);
    return { type: 'action', action, presetId: row?.dataset['presetId'] ?? null, rowIndex: row ? visibleRows(root).indexOf(row) : 0 };
};

const restorePresetLibraryFocus = (root: Element, snapshot: PresetLibraryFocusSnapshot | null, actions: PresetLibraryActions): void => {
    if (!snapshot) return;
    if (snapshot.type === 'input') {
        const element = findDescendantById(root, snapshot.id);
        if (!(element instanceof HTMLInputElement)) return;
        element.focus({ preventScroll: true });
        if (snapshot.start !== null && snapshot.end !== null) element.setSelectionRange(snapshot.start, snapshot.end);
        return;
    }
    const rows = visibleRows(root);
    const row = rows.find((candidate) => candidate.dataset['presetId'] === snapshot.presetId) ?? rows[Math.min(snapshot.rowIndex, Math.max(rows.length - 1, 0))];
    const action = row ? dom.resolveAll('[data-action]', row).find((candidate): candidate is HTMLElement => candidate instanceof HTMLElement && candidate.dataset['action'] === snapshot.action && !('disabled' in candidate && candidate.disabled)) : null;
    focusFirst(root, [action], actions);
};

const readPresetEditorFocusTarget = (editor: HTMLElement): PresetEditorFocusTarget | null => {
    const mode = editor.dataset['presetEditorMode'];
    if (mode !== 'create' && mode !== 'rename' && mode !== 'replace') return null;
    return { mode, targetId: editor.dataset['presetEditorTargetId'] ?? null };
};

const focusPresetEditorTransition = <SectionId extends string>(root: Element, previous: PresetEditorFocusTarget | null, current: PresetEditorDraft<SectionId> | null, actions: PresetLibraryActions): boolean => {
    if (!previous && current) {
        const input = dom.resolve(PRESET_EDITOR_NAME_SELECTOR, root);
        if (input instanceof HTMLInputElement) input.focus({ preventScroll: true });
        return true;
    }
    if (!previous || current) return false;
    const action = previous.mode === 'create' ? actions.newPreset : previous.mode === 'rename' ? actions.rename : actions.replace;
    const candidates = dom.resolveAll(`[data-action="${action}"]`, root).filter((element): element is HTMLElement => element instanceof HTMLElement && !isPresenceExiting(element));
    focusFirst(root, [candidates.find((element) => previous.targetId === null || element.dataset['presetId'] === previous.targetId), candidates[0]], actions);
    return true;
};

export { capturePresetLibraryFocus, focusPresetEditorTransition, PRESET_EDITOR_NAME_SELECTOR, PRESET_ROW_SELECTOR, readPresetEditorFocusTarget, restorePresetLibraryFocus };
