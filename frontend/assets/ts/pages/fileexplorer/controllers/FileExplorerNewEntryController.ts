/* SoAI - File Explorer New menu execution [frontend/assets/ts/pages/fileexplorer/controllers/FileExplorerNewEntryController.ts] */
// SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

import type { PresentationOwner } from '@core/routing/router/types.ts';
import { joinVirtualPath, normalizeFileExplorerRenameLeaf, validateFileExplorerRenameLeaf } from '@core/fileexplorerbrowser/paths.ts';
import { i18n } from '@core/i18n/index.ts';
import { requireDialogsService } from '@core/ui/modals/dialogs/service.ts';
import { isFileExplorerNewEntryValue, type FileExplorerNewEntryValue } from '@pages/fileexplorer/contracts/contracts.ts';
import type { FileExplorerContentPreviewModalController } from '@pages/fileexplorer/controllers/FileExplorerContentPreviewModalController.ts';
import { resolveRenameLeafValidationMessage } from '@pages/fileexplorer/controllers/fileExplorerOperations.ts';
import type { FileExplorerOperationsController } from '@pages/fileexplorer/controllers/FileExplorerOperationsController.ts';

interface FileExplorerNewEntryControllerDependencies {
    readonly owner: PresentationOwner;
    contentPreviewModal: FileExplorerContentPreviewModalController;
    operations: FileExplorerOperationsController;
    getCurrentPath: () => string;
    isDisposed: () => boolean;
}

class FileExplorerNewEntryController {
    readonly #owner: PresentationOwner;
    readonly #contentPreviewModal: FileExplorerContentPreviewModalController;
    readonly #operations: FileExplorerOperationsController;
    readonly #getCurrentPath: () => string;
    readonly #isDisposed: () => boolean;

    constructor(dependencies: FileExplorerNewEntryControllerDependencies) {
        this.#owner = dependencies.owner;
        this.#contentPreviewModal = dependencies.contentPreviewModal;
        this.#operations = dependencies.operations;
        this.#getCurrentPath = dependencies.getCurrentPath;
        this.#isDisposed = dependencies.isDisposed;
    }

    async run(selectElement: HTMLSelectElement): Promise<void> {
        const requestedValue = selectElement.value;
        selectElement.selectedIndex = 0;
        if (requestedValue === '') {
            return;
        }
        if (!isFileExplorerNewEntryValue(requestedValue)) {
            throw new Error('File Explorer New menu received an invalid option');
        }
        await this.#execute(requestedValue);
    }

    async #execute(value: FileExplorerNewEntryValue): Promise<void> {
        if (value === 'uploadFiles' || value === 'uploadFolder') {
            this.#operations.openUploadPicker({ directory: value === 'uploadFolder' });
            return;
        }
        if (value === 'file') {
            this.#contentPreviewModal.showNewFile(this.#buildDestinationPath(i18n.t('fileExplorer.defaultNewFileName')));
            return;
        }
        await this.#createFolder();
    }

    async #createFolder(): Promise<void> {
        const name = await requireDialogsService().showPrompt({
            owner: this.#owner,
            title: i18n.t('fileExplorer.modals.createFolder.title'),
            message: i18n.t('fileExplorer.modals.createFolder.nameLabel'),
            placeholder: '',
            confirmText: i18n.t('fileExplorer.modals.createFolder.confirm'),
            validate: (candidate: string): string | null => {
                const error = validateFileExplorerRenameLeaf(candidate, '');
                if (error === null) return null;
                return error === 'required' ? i18n.t('fileExplorer.errors.createFolderNameRequired') : resolveRenameLeafValidationMessage(error);
            }
        });
        if (name === null || this.#isDisposed()) {
            return;
        }
        await this.#operations.createDirectory(this.#buildDestinationPath(normalizeFileExplorerRenameLeaf(name)));
    }

    #buildDestinationPath(name: string): string {
        return joinVirtualPath(this.#getCurrentPath(), name);
    }
}

export { FileExplorerNewEntryController };
