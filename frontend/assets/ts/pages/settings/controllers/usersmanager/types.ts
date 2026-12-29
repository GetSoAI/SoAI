/* SoAI - Settings page users manager contracts [frontend/assets/ts/pages/settings/controllers/usersmanager/types.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { UserSnapshot } from '@pages/settings/controllers/usersmanager/state.ts';
import type { DirectoryListingTransport } from '@core/api/contracts/fileExplorerListingContractTypes.ts';
import type { PresentationOwner } from '@core/routing/router/types.ts';
import type { DomEventHost, DomMutationHost, DomQueryHost, ExecutionHost, NotificationHost } from '@core/ui/controllerHosts.ts';
import type { OsOperationResponse } from '@core/api/contracts/osOperationContracts.ts';
import type { OsSystemUserInfo, OsUserMappingResponse, OsUserSyncStatus } from '@core/api/contracts/osSystemContracts.ts';
import type { FileExplorerListResponse, FileExplorerSearchResponse } from '@core/api/contracts/fileExplorerContractTypes.ts';
import type { FileBrowserTaskObserver, HostFileBrowserListOptions, HostFileBrowserSearchOptions } from '@core/fileexplorerbrowser/types.ts';
import type { HostFilesystemLocateResponse, HostFilesystemRootsResponse } from '@core/api/contracts/hostFilesystemBrowserContracts.ts';
import type { SignalOptions } from '@core/api/requestOptions.ts';
import type { WebuiSession } from '@core/api/contracts/webuiSessionContracts.ts';
import type { MessageResponse, WebuiUser } from '@core/api/contracts/webuiUserContracts.ts';
import type { IdentityMutationSuccess } from '@core/api/contracts/webuiIdentityMutationContracts.ts';
import type { SettingsCapabilityAvailability } from '@features/settings/public.ts';
import type { SettingsUsersContribution, SettingsUsersControllerHost } from '@core/edition/settingsContribution.ts';

interface UsersManagerDependencies {
    host: UsersManagerHost;
    productContribution: SettingsUsersContribution | null;
}

interface WorkspacePathPickerHost {
    listWorkspaceBrowserRoots: (options?: SignalOptions) => Promise<HostFilesystemRootsResponse>;
    locateWorkspaceBrowserPath: (path: string, options?: SignalOptions) => Promise<HostFilesystemLocateResponse>;
    listWorkspaceBrowser: (options: HostFileBrowserListOptions) => Promise<FileExplorerListResponse>;
    searchWorkspaceBrowser: (options: HostFileBrowserSearchOptions) => Promise<FileExplorerSearchResponse>;
    workspaceBrowserListings: (rootPath: string) => DirectoryListingTransport;
    awaitWorkspaceBrowserTask: FileBrowserTaskObserver;
}

interface UsersManagerApiHost {
    listUsers: (options: SignalOptions) => Promise<WebuiUser[]>;
    createUser: (username: string, password: string, isAdmin: boolean) => Promise<WebuiUser>;
    updateUser: (userId: number, isAdmin: boolean) => Promise<WebuiUser>;
    changeOwnPassword: (operationId: string, current: string, newPassword: string) => Promise<IdentityMutationSuccess>;
    changeUserPassword: (userId: number, operationId: string, current: string, newPassword: string, signal: AbortSignal) => Promise<IdentityMutationSuccess>;
    renameOwnUsername: (operationId: string, newUsername: string, currentPassword: string) => Promise<IdentityMutationSuccess>;
    renameUser: (userId: number, operationId: string, newUsername: string, currentPassword: string, signal: AbortSignal) => Promise<IdentityMutationSuccess>;
    updateUserWorkspacePath: (userId: number, workspacePath: string | null, expectedIdentityRevision: number) => Promise<WebuiUser>;
    deleteUser: (userId: number) => Promise<void>;
    logout: () => Promise<void>;
    getAuthEpoch: () => number;
    invalidateSession: () => Promise<void>;
    listSessions: (options?: SignalOptions) => Promise<WebuiSession[]>;
    revokeSession: (jti: string) => Promise<MessageResponse>;
    revokeAllSessions: () => Promise<MessageResponse>;
}

interface UsersManagerOsUsersApiHost {
    status: (options?: { signal?: AbortSignal }) => Promise<OsUserSyncStatus>;
    mapping: (options?: { signal?: AbortSignal }) => Promise<OsUserMappingResponse>;
    sync: (payload: { webuiUserId: number }, options?: { signal?: AbortSignal }) => Promise<OsSystemUserInfo | OsOperationResponse>;
    lock: (payload: { webuiUserId: number }, options?: { signal?: AbortSignal }) => Promise<OsOperationResponse>;
    sshKeys: (payload: { webuiUserId: number; publicKeys?: readonly string[] }, options?: { signal?: AbortSignal }) => Promise<OsOperationResponse>;
}

interface UsersManagerDomHost extends DomQueryHost, DomEventHost, DomMutationHost {}

interface UsersManagerExecutionHost extends ExecutionHost {
    runPageTask: <T>(name: string, functionValue: () => Promise<T>, options?: { displayName?: string }) => Promise<T | null>;
    withButtonDisabled: <T>(btn: Element, functionValue: () => Promise<T>, options?: { keepDisabled?: boolean }) => Promise<T>;
    confirmAndExecute: NonNullable<ExecutionHost['confirmAndExecute']>;
}

interface UsersManagerStateHost {
    getUsers: () => WebuiUser[];
    getSnapshot: () => UserSnapshot;
    setSnapshot: (snapshot: UserSnapshot) => void;
    getUsersAvailability: () => SettingsCapabilityAvailability;
    setUsersAvailability: (availability: SettingsCapabilityAvailability) => void;
    getCurrentUserId: () => string | null;
    canAdministerUsers: () => boolean;
}

interface UsersManagerViewHost extends UsersManagerDomHost {
    sanitizeHtml: (value: string) => string;
}

interface UsersManagerHost extends SettingsUsersControllerHost {
    readonly owner: PresentationOwner;
    api: UsersManagerApiHost;
    workspaceBrowser: WorkspacePathPickerHost;
    view: UsersManagerViewHost;
    execution: UsersManagerExecutionHost;
    notifications: NotificationHost;
    state: UsersManagerStateHost;
    filterSettings: () => void;
}

interface UsersManagerActionContext {
    host: UsersManagerHost;
    reloadUsers: () => Promise<void>;
}

interface UsersManagerInteractionContext extends UsersManagerActionContext {
    signal: AbortSignal;
    getUserById: (userId: string) => WebuiUser | null;
    shouldPreventAdminDemotion: (userId: string) => boolean;
    shouldPreventUserDeletion: (userId: string) => boolean;
    isCurrentUser: (user: WebuiUser) => boolean;
    applyUserResult: (user: WebuiUser) => void;
}

type UserRole = 'admin' | 'user';

export { type UsersManagerActionContext, type UsersManagerDependencies, type UsersManagerDomHost, type UsersManagerExecutionHost, type UsersManagerHost, type UsersManagerInteractionContext, type UserRole, type WorkspacePathPickerHost, type UsersManagerStateHost, type UsersManagerOsUsersApiHost };
