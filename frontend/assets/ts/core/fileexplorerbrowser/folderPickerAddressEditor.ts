/* SoAI - Shared folder picker address entry ownership [frontend/assets/ts/core/fileexplorerbrowser/folderPickerAddressEditor.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { getWindow } from '@core/environment/public.ts';
import { isAbsoluteFilesystemPath } from '@core/filePathResolution.ts';
import type { FolderPickerModalElements } from '@core/fileexplorerbrowser/folderPickerModalDom.ts';
import { isSameFilesystemLocation } from '@core/fileexplorerbrowser/paths.ts';
import { i18n } from '@core/i18n/index.ts';
import { InlineTextEditController } from '@core/ui/inlineedit/controller.ts';

interface FolderPickerAddressEditorOptions {
    elements: FolderPickerModalElements;
    signal: AbortSignal;
    readLocation: () => string;
    canResolveLocation: (location: string) => boolean;
    navigate: (location: string) => Promise<boolean>;
    setFeedback: (message: string | null) => void;
    onStateChange: () => void;
}

const createFolderPickerAddressEditor = (options: FolderPickerAddressEditorOptions): InlineTextEditController => {
    const { elements, signal } = options;
    let confirmPointerActive = false;
    const editor = new InlineTextEditController({
        elements: { trigger: elements.breadcrumb, input: elements.pathInput, saveButton: elements.pathSaveButton },
        readValue: options.readLocation,
        normalizeValue: (value) => value,
        save: async (value) => {
            const location = value.trim();
            options.setFeedback(null);
            if (!location || isSameFilesystemLocation(options.readLocation(), location)) return true;
            if (!isAbsoluteFilesystemPath(location)) {
                options.setFeedback(i18n.t('common.folderPicker.manualAbsolutePathRequired'));
                return false;
            }
            if (!options.canResolveLocation(location)) {
                options.setFeedback(i18n.t('common.folderPicker.forbidden'));
                return false;
            }
            return await options.navigate(location);
        },
        handleSaveError: () => options.setFeedback(i18n.t('common.folderPicker.validationFailed')),
        onStateChange: options.onStateChange,
        isBlurPreserved: (event) => confirmPointerActive || (elements.confirmButton !== null && event.relatedTarget === elements.confirmButton)
    });
    const clearFeedbackAfterCancel = (): void => {
        if (!editor.isEditing) options.setFeedback(null);
    };
    elements.pathInput.addEventListener(
        'input',
        () => {
            editor.handleInput();
            options.setFeedback(null);
            options.onStateChange();
        },
        { signal }
    );
    const handlePathKeydown = (event: KeyboardEvent): void => {
        editor.handleKeydown(event);
    };
    elements.pathInput.addEventListener('keydown', handlePathKeydown, { signal });
    elements.pathInput.addEventListener(
        'blur',
        (event) => {
            editor.handleBlur(event);
            clearFeedbackAfterCancel();
        },
        { signal }
    );
    elements.confirmButton?.addEventListener(
        'pointerdown',
        () => {
            confirmPointerActive = true;
        },
        { signal }
    );
    const hostWindow = getWindow();
    const releaseConfirmPointer = (): void => {
        confirmPointerActive = false;
    };
    hostWindow.addEventListener('pointerup', releaseConfirmPointer, { signal });
    hostWindow.addEventListener('pointercancel', releaseConfirmPointer, { signal });
    hostWindow.addEventListener(
        'keydown',
        (event) => {
            if (event.key !== 'Escape' || (!editor.isEditing && !editor.isPending)) return;
            event.preventDefault();
            event.stopImmediatePropagation();
            editor.cancel();
            clearFeedbackAfterCancel();
        },
        { capture: true, signal }
    );
    return editor;
};

export { createFolderPickerAddressEditor };
