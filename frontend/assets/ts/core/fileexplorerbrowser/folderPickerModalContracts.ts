/* SoAI - Shared file explorer browser folder picker modal contracts [frontend/assets/ts/core/fileexplorerbrowser/folderPickerModalContracts.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import { createActionIdSet } from '@core/dom/actions/actionIdGuard.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { FileBrowserSource } from '@core/fileexplorerbrowser/types.ts';

type FolderPickerResult = { resultType: 'selected'; virtualPath: string; absolutePath: string | null; workspacePathResolved: string | null } | { resultType: 'reset' };

interface FolderPickerModalOptions {
    readonly owner: PresentationOwner;
    source: FileBrowserSource;
    title: string;
    message: string;
    resetLabel?: string;
    initialVirtualPath?: string;
    initialAbsolutePathToBrowse?: string;
    browseOnly?: boolean;
    signal?: AbortSignal | undefined;
}

const FOLDER_PICKER_ACTION_NAVIGATE_PREVIOUS = 'folderPicker.navigatePrevious';
const FOLDER_PICKER_ACTION_NAVIGATE_NEXT = 'folderPicker.navigateNext';
const FOLDER_PICKER_ACTION_NAVIGATE_UP = 'folderPicker.navigateUp';
const FOLDER_PICKER_ACTION_NAVIGATE_HOME = 'folderPicker.navigateHome';
const FOLDER_PICKER_ACTION_NAVIGATE_PATH = 'folderPicker.navigatePath';
const FOLDER_PICKER_ACTION_REFRESH = 'folderPicker.refresh';
const FOLDER_PICKER_ACTION_PATH_EDIT_START = 'folderPicker.pathEditStart';
const FOLDER_PICKER_ACTION_PATH_EDIT_SAVE = 'folderPicker.pathEditSave';
const FOLDER_PICKER_ACTION_ROW_OPEN = 'folderPicker.rowOpen';
const FOLDER_PICKER_ACTION_SORT = 'folderPicker.sort';
const FOLDER_PICKER_ACTION_TOGGLE_VIEW_MODE = 'folderPicker.toggleViewMode';

const { guard: isFolderPickerAction } = createActionIdSet(FOLDER_PICKER_ACTION_NAVIGATE_PREVIOUS, FOLDER_PICKER_ACTION_NAVIGATE_NEXT, FOLDER_PICKER_ACTION_NAVIGATE_UP, FOLDER_PICKER_ACTION_NAVIGATE_HOME, FOLDER_PICKER_ACTION_NAVIGATE_PATH, FOLDER_PICKER_ACTION_REFRESH, FOLDER_PICKER_ACTION_PATH_EDIT_START, FOLDER_PICKER_ACTION_PATH_EDIT_SAVE, FOLDER_PICKER_ACTION_ROW_OPEN, FOLDER_PICKER_ACTION_SORT, FOLDER_PICKER_ACTION_TOGGLE_VIEW_MODE);

export { FOLDER_PICKER_ACTION_NAVIGATE_HOME, FOLDER_PICKER_ACTION_NAVIGATE_NEXT, FOLDER_PICKER_ACTION_NAVIGATE_PATH, FOLDER_PICKER_ACTION_NAVIGATE_PREVIOUS, FOLDER_PICKER_ACTION_NAVIGATE_UP, FOLDER_PICKER_ACTION_PATH_EDIT_SAVE, FOLDER_PICKER_ACTION_PATH_EDIT_START, FOLDER_PICKER_ACTION_REFRESH, FOLDER_PICKER_ACTION_ROW_OPEN, FOLDER_PICKER_ACTION_SORT, FOLDER_PICKER_ACTION_TOGGLE_VIEW_MODE, isFolderPickerAction };
export type { FolderPickerModalOptions, FolderPickerResult };
