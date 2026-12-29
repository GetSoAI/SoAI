/* SoAI - Settings page workspace path picker modal [frontend/assets/ts/pages/settings/controllers/usersmanager/workspacePathPickerModal.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { showFolderPickerModal } from '@core/fileexplorerbrowser/folderPickerModal.ts';
import { isAbsoluteFilesystemPath } from '@core/filePathResolution.ts';
import type { HostFilesystemBrowserApi } from '@core/fileexplorerbrowser/types.ts';
import { i18n } from '@core/i18n/index.ts';
import type { WebuiUser } from '@core/api/contracts/webuiUserContracts.ts';
import type { WorkspacePathPickerHost } from '@pages/settings/controllers/usersmanager/types.ts';

const openUserWorkspacePathPicker = async (host: WorkspacePathPickerHost, user: WebuiUser, owner: PresentationOwner): Promise<string | null | undefined> => {
    const defaultFolder = user.defaultWorkspacePath;
    const fileBrowserApi: HostFilesystemBrowserApi = {
        roots: (options) => host.listWorkspaceBrowserRoots(options),
        locate: (path, options) => host.locateWorkspaceBrowserPath(path, options),
        list: (options) => host.listWorkspaceBrowser(options),
        search: (options) => host.searchWorkspaceBrowser(options),
        listings: (rootPath) => host.workspaceBrowserListings(rootPath)
    };
    const initialPath = user.workspacePathResolved.trim();
    const initialPathIsAbsolute = isAbsoluteFilesystemPath(initialPath);
    const baseOptions = {
        owner,
        source: { type: 'host', api: fileBrowserApi, awaitTask: host.awaitWorkspaceBrowserTask },
        title: i18n.t('settings.users.changeWorkspacePathModal.title'),
        message: i18n.t('settings.users.changeWorkspacePathModal.message', { username: user.username, defaultFolder }),
        resetLabel: i18n.t('settings.users.changeWorkspacePathModal.resetButton'),
        ...(initialPath && initialPathIsAbsolute ? { initialAbsolutePathToBrowse: initialPath } : {}),
        ...(initialPath && !initialPathIsAbsolute ? { initialVirtualPath: initialPath } : {})
    } satisfies Parameters<typeof showFolderPickerModal>[0];
    const pickerResult = await showFolderPickerModal(baseOptions);
    if (pickerResult === null) {
        return undefined;
    }
    if (pickerResult.resultType === 'reset') {
        return null;
    }
    if (pickerResult.resultType === 'selected') {
        return pickerResult.absolutePath ?? pickerResult.virtualPath;
    }
    return null;
};

export { openUserWorkspacePathPicker };
